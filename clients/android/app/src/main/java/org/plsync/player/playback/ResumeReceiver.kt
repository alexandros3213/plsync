package org.plsync.player.playback

import android.content.Context
import android.content.Intent
import android.view.KeyEvent
import androidx.annotation.OptIn
import androidx.core.content.IntentCompat
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaButtonReceiver
import org.plsync.player.graph

/**
 * A button on the headphones or in the car while the app isn't running: Android brings it here, and the music
 * goes on where it stopped, without the app being opened.
 *
 * Media3's receiver only accepts "play". "Next" and "previous" are turned into "play, but the song after (or
 * before) the last one": [SessionCallback] reads [EXTRA_SKIP].
 */
@OptIn(UnstableApi::class)
class ResumeReceiver : MediaButtonReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val key = intent?.let { IntentCompat.getParcelableExtra(it, Intent.EXTRA_KEY_EVENT, KeyEvent::class.java) }
        val skip = when (key?.keyCode) {
            KeyEvent.KEYCODE_MEDIA_NEXT -> 1
            KeyEvent.KEYCODE_MEDIA_PREVIOUS -> -1
            else -> return super.onReceive(context, intent)
        }
        val play = Intent(intent)
            .putExtra(Intent.EXTRA_KEY_EVENT, KeyEvent(key.action, KeyEvent.KEYCODE_MEDIA_PLAY))
            .putExtra(EXTRA_SKIP, skip)
        super.onReceive(context, play)
    }

    /** Android ends an app that promises to play and then doesn't, so only with something to play. */
    override fun shouldStartForegroundService(context: Context, intent: Intent): Boolean = context.graph.queue.hasQueue()

    companion object {
        const val EXTRA_SKIP = "org.plsync.player.SKIP"
    }
}
