package org.plsync.player.playback

import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import kotlin.time.Duration.Companion.seconds
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.plsync.player.data.Session

/**
 * Tells the server what you listen to: "now playing" when a song starts, and a play once half of it (or four
 * minutes) was heard, as Last.fm counts. Plays without a connection are kept by plsync-core and sent later.
 */
class PlayReporter(
    private val player: Player,
    private val session: Session,
    private val scope: CoroutineScope,
) : Player.Listener {
    private var counted = false
    private var heardMs = 0L
    private var ticking: Job? = null

    override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
        counted = false
        heardMs = 0
        if (player.isPlaying) announce()
    }

    override fun onIsPlayingChanged(isPlaying: Boolean) {
        ticking?.cancel()
        if (!isPlaying) return
        if (heardMs == 0L) announce()
        ticking = scope.launch {
            while (isActive) {
                delay(1.seconds)
                heardMs += 1000
                countIfHeard()
            }
        }
    }

    private fun announce() {
        val id = player.currentMediaItem?.mediaId ?: return
        scope.launch { session.callOrNull { it.nowPlaying(id) } }
    }

    private fun countIfHeard() {
        val song = player.currentMediaItem?.song ?: return
        val length = player.duration.takeIf { it > 0 } ?: (song.duration.toLong() * 1000)
        if (counted || length <= 0 || heardMs < minOf(length / 2, 240_000)) return
        counted = true
        val startedAt = System.currentTimeMillis() - player.currentPosition
        scope.launch {
            session.callOrNull {
                it.played(song.id, startedAt.toULong())
                it.flushScrobbles()
            }
        }
    }
}
