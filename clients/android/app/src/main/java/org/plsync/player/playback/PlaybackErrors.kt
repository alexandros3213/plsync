package org.plsync.player.playback

import android.util.Log
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.HttpDataSource
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.upstream.LoadErrorHandlingPolicy.LoadErrorInfo
import org.plsync.player.data.Messages
import org.plsync.player.data.TAG

/**
 * No connection for a while (a tunnel, a hole in the network): keeps trying for about two minutes instead of
 * giving up after three attempts. When the server says no, asking again doesn't help.
 */
@OptIn(UnstableApi::class)
class PatientLoading : DefaultLoadErrorHandlingPolicy(/* minimumLoadableRetryCount = */ 26) {
    override fun getRetryDelayMsFor(loadErrorInfo: LoadErrorInfo): Long {
        val status = (loadErrorInfo.exception as? HttpDataSource.InvalidResponseCodeException)?.responseCode
        return if (status != null && status in 400..499) C.TIME_UNSET else super.getRetryDelayMsFor(loadErrorInfo)
    }
}

/** A song that can't be played is skipped; three in a row, or no connection, and the player waits for you. */
@OptIn(UnstableApi::class)
class PlaybackErrors(private val player: Player, private val messages: Messages) : Player.Listener {
    private var inARow = 0

    override fun onPlayerError(error: PlaybackException) {
        Log.w(TAG, "playback: ${error.errorCodeName}", error)
        val title = player.currentMediaItem?.mediaMetadata?.title ?: "this song"
        val offline = error.errorCode == PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED ||
            error.errorCode == PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT
        when {
            offline -> messages.say("No connection to your server. Press play to try again.")
            ++inARow >= 3 || !player.hasNextMediaItem() -> messages.say("Can't play “$title”.")
            else -> {
                messages.say("Can't play “$title”. Going on with the next song.")
                player.seekToNextMediaItem()
                player.prepare()
                player.play()
            }
        }
    }

    override fun onIsPlayingChanged(isPlaying: Boolean) {
        if (isPlaying) inARow = 0
    }

    override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
        if (reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO) inARow = 0
    }
}
