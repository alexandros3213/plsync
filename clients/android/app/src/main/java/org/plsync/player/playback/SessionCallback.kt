package org.plsync.player.playback

import android.content.Intent
import android.os.Bundle
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.CommandButton
import androidx.media3.session.MediaLibraryService.MediaLibrarySession
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSession.ConnectionResult
import androidx.media3.session.MediaSession.ControllerInfo
import androidx.media3.session.MediaSession.MediaItemsWithStartPosition
import androidx.media3.session.SessionCommand
import androidx.media3.session.SessionError
import androidx.media3.session.SessionResult
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.guava.future
import org.plsync.player.AppGraph
import org.plsync.player.R

/** The two extra buttons in the notification. */
@OptIn(UnstableApi::class)
object SessionButtons {
    val SHUFFLE = SessionCommand("org.plsync.player.SHUFFLE", Bundle.EMPTY)
    val LOVE = SessionCommand("org.plsync.player.LOVE", Bundle.EMPTY)

    fun all(shuffle: Boolean, loved: Boolean): List<CommandButton> = listOf(
        CommandButton.Builder(if (shuffle) CommandButton.ICON_SHUFFLE_ON else CommandButton.ICON_SHUFFLE_OFF)
            // the stock icon for "off" is so pale that the button looks as if it couldn't be pressed
            .setCustomIconResId(if (shuffle) R.drawable.ic_shuffle_on else R.drawable.ic_shuffle)
            .setDisplayName(if (shuffle) "Turn shuffle off" else "Turn shuffle on")
            .setSessionCommand(SHUFFLE)
            .setSlots(CommandButton.SLOT_BACK_SECONDARY, CommandButton.SLOT_OVERFLOW)
            .build(),
        CommandButton.Builder(if (loved) CommandButton.ICON_HEART_FILLED else CommandButton.ICON_HEART_UNFILLED)
            .setDisplayName(if (loved) "Remove from loved songs" else "Add to loved songs")
            .setSessionCommand(LOVE)
            .setSlots(CommandButton.SLOT_FORWARD_SECONDARY, CommandButton.SLOT_OVERFLOW)
            .build(),
    )
}

/** What the notification, the headphones and the car ask for. */
@OptIn(UnstableApi::class)
class SessionCallback(private val graph: AppGraph) : MediaLibrarySession.Callback {
    /** "Next" woke the app up: go on with the song after the last one. See [ResumeReceiver]. */
    private var skip = 0

    override fun onConnect(session: MediaSession, controller: ControllerInfo): ConnectionResult {
        val commands = ConnectionResult.DEFAULT_SESSION_AND_LIBRARY_COMMANDS.buildUpon()
            .add(SessionButtons.SHUFFLE)
            .add(SessionButtons.LOVE)
            .build()
        return ConnectionResult.AcceptedResultBuilder(session).setAvailableSessionCommands(commands).build()
    }

    override fun onCustomCommand(
        session: MediaSession, controller: ControllerInfo, customCommand: SessionCommand, args: Bundle,
    ): ListenableFuture<SessionResult> {
        when (customCommand) {
            SessionButtons.SHUFFLE -> graph.player.setShuffle(!graph.player.shuffle.value)
            SessionButtons.LOVE -> graph.player.now.value?.let { graph.loved.toggle(it.song) }
            else -> return Futures.immediateFuture(SessionResult(SessionError.ERROR_NOT_SUPPORTED))
        }
        return Futures.immediateFuture(SessionResult(SessionResult.RESULT_SUCCESS))
    }

    override fun onMediaButtonEvent(session: MediaSession, controllerInfo: ControllerInfo, intent: Intent): Boolean {
        skip = intent.getIntExtra(ResumeReceiver.EXTRA_SKIP, 0)
        return super.onMediaButtonEvent(session, controllerInfo, intent)
    }

    /**
     * "Play" with an empty player: from the headphones, the car, or the card the system keeps in its quick
     * settings. After a restart of the phone the system also asks without wanting to play ([isForPlayback] is
     * false), just to draw that card.
     */
    override fun onPlaybackResumption(
        mediaSession: MediaSession, controller: ControllerInfo, isForPlayback: Boolean,
    ): ListenableFuture<MediaItemsWithStartPosition> = graph.scope.future {
        val queue = graph.player.lastQueue() ?: throw UnsupportedOperationException("nothing to go on with")
        if (!isForPlayback) return@future card(queue)
        val step = skip.also { skip = 0 }
        val start = if (step == 0) queue.index else queue.neighbour(step)
        graph.player.expect(queue)
        val position = if (start == queue.index && step == 0) queue.positionMs else 0
        MediaItemsWithStartPosition(queue.entries.map { it.toMediaItem() }, start, position)
    }

    private suspend fun card(queue: RestoredQueue): MediaItemsWithStartPosition {
        val item = queue.entries[queue.index].toMediaItem()
        val cover = queue.current.coverArt?.let { graph.coverBitmaps.jpeg(it) }
        val metadata = item.mediaMetadata.buildUpon()
            .setArtworkUri(null)
            .setArtworkData(cover, androidx.media3.common.MediaMetadata.PICTURE_TYPE_FRONT_COVER)
            .build()
        return MediaItemsWithStartPosition(listOf(item.buildUpon().setMediaMetadata(metadata).build()), 0, queue.positionMs)
    }

    private fun RestoredQueue.neighbour(step: Int): Int {
        val places = order ?: IntArray(entries.size) { it }
        return places[(places.indexOf(index) + step).coerceIn(places.indices)]
    }
}
