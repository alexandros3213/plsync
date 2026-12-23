package org.plsync.player.ui.player

import androidx.compose.animation.core.animate
import androidx.compose.animation.core.spring
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * How far the player is open. 0 is the mini player above the tabs, 1 the whole screen; in between it follows
 * the finger. The cover, the tabs and the colours all read [progress] while they are drawn, so opening the
 * player composes and measures nothing anew.
 */
@Stable
class PlayerSheetState(open: Boolean, private val scope: CoroutineScope) {
    var progress by mutableFloatStateOf(if (open) 1f else 0f)
        private set

    /** Open, or on its way there. */
    var isOpen by mutableStateOf(open)
        private set

    private var moving: Job? = null

    fun open() = settle(open = true, speed = 0f)

    fun close() = settle(open = false, speed = 0f)

    /** The finger moved by [part] of the whole way; up is positive. */
    fun drag(part: Float) {
        moving?.cancel()
        progress = (progress + part).coerceIn(0f, 1f)
    }

    /** The finger left: goes where it was heading, or to the nearer end. [speed] is in whole ways per second. */
    fun letGo(speed: Float) = settle(
        open = when {
            speed > FLING -> true
            speed < -FLING -> false
            else -> progress > if (isOpen) 0.7f else 0.3f
        },
        speed,
    )

    private fun settle(open: Boolean, speed: Float) {
        isOpen = open
        moving?.cancel()
        moving = scope.launch {
            animate(progress, if (open) 1f else 0f, speed, spring(dampingRatio = 1f, stiffness = 420f, visibilityThreshold = 0.0005f)) { value, _ ->
                progress = value.coerceIn(0f, 1f)
            }
        }
    }

    private companion object {
        const val FLING = 0.6f
    }
}

@Composable
fun rememberPlayerSheetState(): PlayerSheetState {
    val scope = rememberCoroutineScope()
    return rememberSaveable(saver = Saver({ it.isOpen }, { PlayerSheetState(it, scope) })) { PlayerSheetState(false, scope) }
}
