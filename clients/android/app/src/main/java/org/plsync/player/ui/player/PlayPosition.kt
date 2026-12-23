package org.plsync.player.ui.player

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import org.plsync.player.playback.PlayerConnection

/** Where the song is. While a finger is on the seek bar, where the finger is. */
@Stable
class PlayPosition(private val player: PlayerConnection) {
    var ms by mutableLongStateOf(player.position())
        private set
    var duration by mutableLongStateOf(player.duration())
        private set
    var held by mutableStateOf(false)
        private set

    val part: Float get() = if (duration > 0) (ms.toFloat() / duration).coerceIn(0f, 1f) else 0f

    internal fun refresh() {
        duration = player.duration()
        // while two songs flow into each other the clock may run a moment past the end
        if (!held) ms = player.position().let { if (duration > 0) it.coerceIn(0, duration) else it }
    }

    /** The finger moved by [change] parts of the whole song. */
    fun drag(change: Float) {
        held = true
        ms = (ms + (change * duration).toLong()).coerceIn(0, duration)
    }

    fun letGo() {
        player.seekTo(ms)
        held = false
    }

    fun jumpTo(part: Float) {
        ms = (part.coerceIn(0f, 1f) * duration).toLong()
        player.seekTo(ms)
    }

    fun jumpToMs(target: Long) {
        ms = target
        player.seekTo(target)
    }
}

/** Looks at the player's clock a few times a second, as long as the app is on screen. */
@Composable
fun rememberPlayPosition(player: PlayerConnection, everyMs: Long = 200): PlayPosition {
    val position = remember(player) { PlayPosition(player) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(position, lifecycle, everyMs) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                position.refresh()
                delay(everyMs)
            }
        }
    }
    return position
}
