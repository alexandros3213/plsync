package org.plsync.player.playback

import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.plsync.player.data.Session

/** Writes the queue to [QueueStore] when it changes, and the place in the song every few seconds. */
@OptIn(UnstableApi::class)
class QueueKeeper(
    private val player: ExoPlayer,
    private val store: QueueStore,
    private val session: Session,
    private val scope: CoroutineScope,
    private val from: () -> PlaySource?,
) : Player.Listener {
    private var saving: Job? = null
    private var ticking: Job? = null

    override fun onEvents(player: Player, events: Player.Events) {
        if (events.containsAny(Player.EVENT_TIMELINE_CHANGED, Player.EVENT_SHUFFLE_MODE_ENABLED_CHANGED)) saveSongsSoon()
        val placeChanged = events.containsAny(
            Player.EVENT_MEDIA_ITEM_TRANSITION,
            Player.EVENT_POSITION_DISCONTINUITY,
            Player.EVENT_IS_PLAYING_CHANGED,
            Player.EVENT_REPEAT_MODE_CHANGED,
        )
        if (placeChanged) savePlace()
    }

    override fun onIsPlayingChanged(isPlaying: Boolean) {
        ticking?.cancel()
        if (isPlaying) ticking = scope.launch {
            while (isActive) {
                delay(5.seconds)
                savePlace()
            }
        }
    }

    /** The service ends: whatever still waits is written now. */
    fun finish() {
        ticking?.cancel()
        if (saving?.isActive == true) saveSongs()
        saving?.cancel()
        savePlace()
    }

    /** Several changes at once (a new list, its order, its start) are written once. */
    private fun saveSongsSoon() {
        saving?.cancel()
        saving = scope.launch {
            delay(400.milliseconds)
            saveSongs()
        }
    }

    private fun saveSongs() {
        val entries = List(player.mediaItemCount) { player.getMediaItemAt(it).entry }.filterNotNull()
        if (entries.isEmpty() || entries.size != player.mediaItemCount) return
        val order = (player.shuffleOrder as? PlayOrder)?.takeIf { player.shuffleModeEnabled }?.toIntArray()
        store.saveSongs(session.libraryKey, entries, order, from())
    }

    private fun savePlace() {
        if (player.mediaItemCount == 0 || player.currentMediaItemIndex == C.INDEX_UNSET) return
        store.savePlace(player.currentMediaItemIndex, player.currentPosition, player.repeatMode)
    }
}
