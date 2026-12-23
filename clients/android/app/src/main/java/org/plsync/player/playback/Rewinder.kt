package org.plsync.player.playback

import androidx.media3.common.Player

/**
 * When the last song is over, the list goes back to its first one and waits there. So "play" starts it again, also
 * from the headphones and after a restart of the app. Left at its end it would have nothing more to play.
 */
class Rewinder(private val player: Player) : Player.Listener {
    override fun onPlaybackStateChanged(playbackState: Int) {
        if (playbackState != Player.STATE_ENDED || player.mediaItemCount == 0) return
        player.pause()
        player.seekTo(player.currentTimeline.getFirstWindowIndex(player.shuffleModeEnabled), 0)
    }
}
