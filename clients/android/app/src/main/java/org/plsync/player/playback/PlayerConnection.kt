package org.plsync.player.playback

import android.content.ComponentName
import android.content.Context
import android.util.Log
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import java.util.concurrent.ExecutionException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.guava.await
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.plsync.core.Track
import org.plsync.player.data.Messages
import org.plsync.player.data.Session
import org.plsync.player.data.Settings
import org.plsync.player.data.TAG

/** The song that plays, or will when "play" is pressed. */
data class NowPlaying(val entry: QueueEntry, val from: PlaySource?) {
    val song: Track get() = entry.song
}

/** A song that is still to come. [index] is its place in the player's own list. */
class Upcoming(val entry: QueueEntry, val index: Int) {
    val song: Track get() = entry.song
}

enum class Repeat { OFF, ALL, ONE }

/**
 * The screens' line to the player: what is going on as flows, and one function per button.
 *
 * The player itself lives in [PlaybackService]. That service runs in the same process, so this talks to it
 * directly, and a queue of thousands of songs never has to be packed up and sent. Call everything from the
 * main thread, as ExoPlayer wants it.
 */
@OptIn(UnstableApi::class)
class PlayerConnection(
    private val app: Context,
    private val session: Session,
    private val settings: Settings,
    private val store: QueueStore,
    private val messages: Messages,
    private val scope: CoroutineScope,
) {
    private val _now = MutableStateFlow<NowPlaying?>(null)
    private val _playing = MutableStateFlow(false)
    private val _waiting = MutableStateFlow(false)
    private val _shuffle = MutableStateFlow(false)
    private val _repeat = MutableStateFlow(Repeat.OFF)
    private val _upcoming = MutableStateFlow<List<Upcoming>>(emptyList())

    val now: StateFlow<NowPlaying?> = _now.asStateFlow()

    /** The button shows "pause". True also while the next bit of music is still loading, see [waiting]. */
    val playing: StateFlow<Boolean> = _playing.asStateFlow()
    val waiting: StateFlow<Boolean> = _waiting.asStateFlow()
    val shuffle: StateFlow<Boolean> = _shuffle.asStateFlow()
    val repeat: StateFlow<Repeat> = _repeat.asStateFlow()

    /** What comes after this song, in the order it will play. */
    val upcoming: StateFlow<List<Upcoming>> = _upcoming.asStateFlow()

    /** Where the queue came from. */
    var from: PlaySource? = null
        private set

    private var player: ExoPlayer? = null
    private var controller: MediaController? = null
    private val connecting = Mutex()
    private var plannedOrder: IntArray? = null
    private var restoredPosition = 0L

    // -- time ---------------------------------------------------------------------------------------

    /** Both change all the time, so there is no flow: ask when you draw. */
    fun position(): Long = player?.takeIf { it.mediaItemCount > 0 }?.currentPosition ?: restoredPosition

    fun duration(): Long =
        player?.duration?.takeIf { it != C.TIME_UNSET && it > 0 } ?: (_now.value?.song?.duration?.toLong() ?: 0) * 1000

    fun seekTo(positionMs: Long) = withPlayer { it.seekTo(positionMs) }

    // -- buttons ------------------------------------------------------------------------------------

    /** Plays a list in its own order, beginning at [start]. */
    fun play(songs: List<Track>, start: Int = 0, from: PlaySource?) = begin(songs, start, from, shuffled = false)

    /** Plays a list shuffled. The first song is a random one too. */
    fun playShuffled(songs: List<Track>, from: PlaySource?) = begin(songs, null, from, shuffled = true)

    /** A tap on a song in a list: plays it, and what follows is the list, shuffled if shuffle is on. */
    fun playFrom(songs: List<Track>, start: Int, from: PlaySource?) = begin(songs, start, from, shuffled = _shuffle.value)

    fun togglePlay() = withPlayer { Util.handlePlayPauseButtonAction(it) }

    fun pause() = withPlayer { it.pause() }

    fun next() = withPlayer {
        if (it.hasNextMediaItem()) it.seekToNextMediaItem()
        Util.handlePlayButtonAction(it)
    }

    /** Back to the start of the song, or to the one before when it only just began. */
    fun previous() = withPlayer { it.seekToPrevious() }

    /** Always the song before, also in the middle of this one. */
    fun previousSong() = withPlayer {
        if (it.hasPreviousMediaItem()) it.seekToPreviousMediaItem() else it.seekTo(0)
        Util.handlePlayButtonAction(it)
    }

    fun setShuffle(on: Boolean) = withPlayer { it.shuffleModeEnabled = on }

    fun nextRepeat() = withPlayer {
        it.repeatMode = when (it.repeatMode) {
            Player.REPEAT_MODE_OFF -> Player.REPEAT_MODE_ALL
            Player.REPEAT_MODE_ALL -> Player.REPEAT_MODE_ONE
            else -> Player.REPEAT_MODE_OFF
        }
    }

    // -- the queue ----------------------------------------------------------------------------------

    /** Right after this song, before everything else. */
    fun playNext(songs: List<Track>) = enqueue(songs, "Plays next") { it.currentMediaItemIndex }

    /** After this song and after what was added before, but before the rest of the list. */
    fun addToQueue(songs: List<Track>) = enqueue(songs, "Added to the queue") { p ->
        var last = p.currentMediaItemIndex
        for (song in upcoming.value) if (song.entry.queued) last = song.index else break
        last
    }

    fun jumpTo(song: Upcoming) = withPlayer {
        it.seekTo(song.index, 0)
        Util.handlePlayButtonAction(it)
    }

    fun remove(song: Upcoming) = withPlayer { p ->
        if (p.entryAt(song.index)?.key == song.entry.key) p.removeMediaItem(song.index)
    }

    /** Takes out everything that was added by hand. */
    fun clearAdded() = withPlayer { p ->
        upcoming.value.filter { it.entry.queued }.map { it.index }.sortedDescending().forEach(p::removeMediaItem)
    }

    /** Both numbers are places in [upcoming]. */
    fun move(fromPlace: Int, toPlace: Int) = withPlayer { p ->
        val list = upcoming.value
        val moving = list.getOrNull(fromPlace) ?: return@withPlayer
        val target = list.getOrNull(toPlace) ?: return@withPlayer
        if (p.shuffleModeEnabled) {
            val order = p.shuffleOrder as? PlayOrder ?: return@withPlayer
            val places = order.toIntArray()
            p.setShuffleOrder(order.moved(places.indexOf(moving.index), places.indexOf(target.index)))
        } else {
            p.moveMediaItem(moving.index, target.index)
        }
    }

    // -- connection ---------------------------------------------------------------------------------

    /** The app is on screen: starts the service if it isn't running, and shows the last queue, paused. */
    fun connect() {
        scope.launch { ready() }
    }

    /** The app left the screen. Music goes on; a silent service may end. */
    fun disconnect() {
        controller?.release()
        controller = null
    }

    /** Another library was opened: its songs can't be in the queue. */
    fun reset() {
        store.clear()
        from = null
        player?.run {
            stop()
            clearMediaItems()
        }
        _now.value = null
        _upcoming.value = emptyList()
    }

    /** [PlaybackService] has a player. */
    fun attach(player: ExoPlayer) {
        this.player = player
        player.setShuffleOrder(PlayOrder(IntArray(0), ::freshOrder))
        player.addListener(listener)
        sync(player)
    }

    /** [PlaybackService] ends. The song stays on screen, so that it can go on later. */
    fun detach(player: ExoPlayer) {
        restoredPosition = player.currentPosition
        player.removeListener(listener)
        if (this.player === player) this.player = null
        _playing.value = false
        _waiting.value = false
    }

    /** The last queue, for the service when "play" was pressed on the headphones or in the car. */
    suspend fun lastQueue(): RestoredQueue? {
        session.start()
        return store.load(session.libraryKey)
    }

    /** The session is about to give [queue] to the player: gets its order ready. */
    fun expect(queue: RestoredQueue) {
        plannedOrder = queue.order
        from = queue.from
        player?.run {
            shuffleModeEnabled = queue.order != null
            repeatMode = queue.repeat
        }
    }

    private suspend fun ready(): ExoPlayer? = connecting.withLock {
        val connected = controller?.isConnected == true
        if (!connected || player == null) {
            val token = SessionToken(app, ComponentName(app, PlaybackService::class.java))
            controller = try {
                MediaController.Builder(app, token).buildAsync().await()
            } catch (e: ExecutionException) {
                Log.e(TAG, "the player didn't start", e)
                messages.say("The player didn't start. Close the app and open it again.")
                return@withLock null
            }
        }
        player?.also { if (it.mediaItemCount == 0) restore(it) }
    }

    private suspend fun restore(player: ExoPlayer) {
        val queue = lastQueue() ?: return
        if (player.mediaItemCount > 0) return
        expect(queue)
        player.setMediaItems(queue.entries.map { it.toMediaItem() }, queue.index, queue.positionMs)
    }

    private fun withPlayer(action: (ExoPlayer) -> Unit) {
        scope.launch { ready()?.let(action) }
    }

    private fun begin(songs: List<Track>, start: Int?, from: PlaySource?, shuffled: Boolean) {
        if (songs.isEmpty()) return
        scope.launch {
            val player = connected() ?: return@launch
            val order = if (shuffled) SmartShuffle.order(songs, start, notFirst = repeatedStart(songs)) else null
            plannedOrder = order
            this@PlayerConnection.from = from
            player.shuffleModeEnabled = shuffled
            player.setMediaItems(songs.map { QueueEntry(it).toMediaItem() }, order?.first() ?: start ?: 0, 0)
            player.prepare()
            player.play()
            if (from?.kind == PlaySource.Kind.PLAYLIST || from?.kind == PlaySource.Kind.ALBUM) settings.markPlayed(from.id)
        }
    }

    /** Like [ready], without bringing the old queue back first: a new one is on its way. */
    private suspend fun connected(): ExoPlayer? = player?.takeIf { controller?.isConnected == true } ?: ready()

    /** Pressing shuffle again should not begin with the song that plays; otherwise not with the list's first one. */
    private fun repeatedStart(songs: List<Track>): Int {
        val current = _now.value?.song?.id ?: return 0
        return songs.indexOfFirst { it.id == current }.coerceAtLeast(0)
    }

    private fun enqueue(songs: List<Track>, message: String, behind: (ExoPlayer) -> Int) = withPlayer { p ->
        if (p.mediaItemCount == 0) {
            begin(songs, 0, null, shuffled = false)
            return@withPlayer
        }
        val after = behind(p)
        val order = p.shuffleOrder as? PlayOrder
        p.addMediaItems(after + 1, songs.map { QueueEntry(it, queued = true).toMediaItem() })
        if (order != null && p.shuffleModeEnabled) p.setShuffleOrder(order.withSongsAfter(after, songs.size))
        messages.say(if (songs.size == 1) "$message: ${songs[0].title}" else "$message: ${songs.size} songs")
    }

    private fun freshOrder(size: Int, start: Int): IntArray {
        val planned = plannedOrder?.takeIf { it.size == size }
        plannedOrder = null
        return planned ?: PlayOrder.startingWith(start, size)
    }

    // -- what the player reports --------------------------------------------------------------------

    private val listener = object : Player.Listener {
        /** Also from the notification or the car: the song that plays goes first, the rest is shuffled anew. */
        override fun onShuffleModeEnabledChanged(shuffleModeEnabled: Boolean) {
            val player = player ?: return
            if (!shuffleModeEnabled || plannedOrder != null || player.mediaItemCount == 0) return
            val songs = player.entries().map { it.song }
            player.setShuffleOrder(PlayOrder(SmartShuffle.order(songs, player.currentMediaItemIndex), ::freshOrder))
        }

        override fun onEvents(player: Player, events: Player.Events) = sync(player)
    }

    private fun sync(player: Player) {
        _playing.value = !Util.shouldShowPlayButton(player)
        _waiting.value = player.playWhenReady && player.playbackState == Player.STATE_BUFFERING
        _shuffle.value = player.shuffleModeEnabled
        _repeat.value = when (player.repeatMode) {
            Player.REPEAT_MODE_ALL -> Repeat.ALL
            Player.REPEAT_MODE_ONE -> Repeat.ONE
            else -> Repeat.OFF
        }
        val entry = player.currentMediaItem?.entry ?: return
        _now.value = NowPlaying(entry, from)
        _upcoming.value = upcomingOf(player)
    }

    private fun upcomingOf(player: Player): List<Upcoming> {
        val timeline = player.currentTimeline
        val list = ArrayList<Upcoming>(timeline.windowCount)
        var index = player.currentMediaItemIndex
        repeat(timeline.windowCount) {
            index = timeline.getNextWindowIndex(index, Player.REPEAT_MODE_OFF, player.shuffleModeEnabled)
            if (index == C.INDEX_UNSET) return list
            player.entryAt(index)?.let { list += Upcoming(it, index) }
        }
        return list
    }

    private fun Player.entryAt(index: Int): QueueEntry? =
        if (index in 0 until mediaItemCount) getMediaItemAt(index).entry else null

    private fun Player.entries(): List<QueueEntry> = (0 until mediaItemCount).mapNotNull { entryAt(it) }
}
