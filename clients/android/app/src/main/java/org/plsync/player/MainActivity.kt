package org.plsync.player

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.Lifecycle
import kotlinx.coroutines.flow.MutableStateFlow
import org.plsync.core.LeechInfo
import org.plsync.player.ui.AppShell

/** The only activity. Everything on screen is in ui/, beginning with AppShell. */
class MainActivity : ComponentActivity() {
    /** The notification was tapped: the shell opens the player and sets this back. */
    private val openPlayer = MutableStateFlow(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        // the app is always dark, so the clock and the battery must be light, whatever the phone's theme
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) read(intent)
        setContent { AppShell(graph, openPlayer) }
    }

    override fun onStart() {
        super.onStart()
        // After the first picture, which would otherwise wait until the playback service has started.
        window.decorView.post { if (lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) graph.player.connect() }
    }

    override fun onStop() {
        graph.player.disconnect()
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        read(intent)
    }

    private fun read(intent: Intent) {
        if (intent.action == ACTION_OPEN_PLAYER) openPlayer.value = true
        // `adb shell am start -n org.plsync.player/.MainActivity --ez show_leech true` shows C-90's strike
        if (BuildConfig.DEBUG && intent.getBooleanExtra("show_leech", false)) {
            graph.stats.strike.value = LeechInfo(
                text = "You've taken 812 songs and shared 3. Soulseek runs on sharing: open your share folder.",
                canSilence = true,
            )
        }
    }

    companion object {
        const val ACTION_OPEN_PLAYER = "org.plsync.player.OPEN_PLAYER"
    }
}
