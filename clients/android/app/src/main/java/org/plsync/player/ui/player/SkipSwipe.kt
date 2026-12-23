package org.plsync.player.ui.player

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import kotlin.math.abs
import kotlin.math.sign
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import org.plsync.player.playback.PlayerConnection

/**
 * Swiping the cover or the mini player: left for the next song, right for the one before. Whoever draws the
 * moving part reads [offset], from -1 (gone to the left) to 1 (gone to the right).
 */
@Stable
class SkipSwipe(private val player: PlayerConnection, private val scope: CoroutineScope) {
    private val place = Animatable(0f)
    val offset: Float get() = place.value

    /** Nothing comes after the last song, so there the cover only gives way a little. */
    private fun room(part: Float) = if (part < 0 && player.upcoming.value.isEmpty()) 0.25f else 1f

    internal fun drag(part: Float) {
        scope.launch { place.snapTo((place.value + part * room(place.value + part)).coerceIn(-1f, 1f)) }
    }

    internal fun letGo(speed: Float) {
        val way = if (abs(speed) > 1.2f) sign(speed) else if (abs(place.value) > 0.3f) sign(place.value) else 0f
        val goes = way != 0f && sign(place.value) != -way && (way > 0 || player.upcoming.value.isNotEmpty())
        scope.launch {
            if (goes) {
                place.animateTo(way, tween(140))
                if (way < 0) player.next() else player.previousSong()
                place.snapTo(-way * 0.6f)
            }
            place.animateTo(0f, spring(dampingRatio = 0.9f, stiffness = 500f))
        }
    }
}

@Composable
fun rememberSkipSwipe(player: PlayerConnection): SkipSwipe {
    val scope = rememberCoroutineScope()
    return remember(player) { SkipSwipe(player, scope) }
}

@Composable
fun Modifier.skipSwipe(swipe: SkipSwipe): Modifier {
    val width = remember { floatArrayOf(1f) }
    return onSizeChanged { width[0] = it.width.coerceAtLeast(1).toFloat() }.draggable(
        rememberDraggableState { swipe.drag(it / width[0]) },
        Orientation.Horizontal,
        onDragStopped = { swipe.letGo(it / width[0]) },
    )
}
