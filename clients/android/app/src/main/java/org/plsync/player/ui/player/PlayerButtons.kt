package org.plsync.player.ui.player

import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import org.plsync.player.playback.PlayerConnection
import org.plsync.player.playback.Repeat
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.clock
import org.plsync.player.ui.theme.LocalPalette

// The player lies on the colours of a cover, so everything here is white, whatever the palette.

/** Second lines on the colours of a cover: white, let through a little. */
val OnWash = Color.White.copy(alpha = 0.76f)

/** The time line. Tap it to jump there, or drag from anywhere on it. */
@Composable
fun SeekBar(position: PlayPosition, modifier: Modifier = Modifier, thick: Dp = 6.dp, dot: Dp = 14.dp) {
    var width by remember { mutableFloatStateOf(1f) }
    val haptic = LocalHapticFeedback.current
    val grown by animateFloatAsState(if (position.held) 1f else 0f, label = "held")
    // screen readers hear the time, once a second at most
    val spoken by remember(position) {
        derivedStateOf { "${clock(position.ms / 1000)} of ${clock(position.duration / 1000)}" }
    }
    Box(
        modifier
            .fillMaxWidth()
            .height(44.dp)
            .onSizeChanged { width = it.width.coerceAtLeast(1).toFloat() }
            .semantics {
                contentDescription = "Position in the song"
                stateDescription = spoken
                progressBarRangeInfo = ProgressBarRangeInfo(position.part, 0f..1f)
                setProgress {
                    position.jumpTo(it)
                    true
                }
            }
            .pointerInput(position) { detectTapGestures { position.jumpTo(it.x / size.width) } }
            .draggable(
                rememberDraggableState { position.drag(it / width) },
                Orientation.Horizontal,
                onDragStarted = { haptic.performHapticFeedback(HapticFeedbackType.GestureThresholdActivate) },
                onDragStopped = { position.letGo() },
            )
            .drawBehind {
                val high = thick.toPx() * (1f + 0.5f * grown)
                val top = (size.height - high) / 2
                val round = CornerRadius(high / 2)
                val played = size.width * position.part
                drawRoundRect(Color.White.copy(alpha = 0.26f), Offset(0f, top), Size(size.width, high), round)
                drawRoundRect(Color.White, Offset(0f, top), Size(played.coerceAtLeast(high), high), round)
                if (dot > 0.dp) {
                    val radius = dot.toPx() / 2 * (1f + 0.35f * grown)
                    drawCircle(Color.White, radius, Offset(played.coerceIn(radius, size.width - radius), size.height / 2))
                }
            },
    )
}

/** Shuffle, back, play, next, repeat: the row under the time line. */
@Composable
fun BigControls(player: PlayerConnection, modifier: Modifier = Modifier) {
    val shuffle by player.shuffle.collectAsStateWithLifecycle()
    val repeat by player.repeat.collectAsStateWithLifecycle()
    Row(modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
        SwitchIcon(AppIcons.Shuffle, "Shuffle", shuffle, if (shuffle) "On" else "Off", -Overhang) { player.setShuffle(!shuffle) }
        IconButton(AppIcons.Previous, "Previous song", player::previous, size = 42.dp, target = 64.dp, tint = Color.White)
        PlayButton(player, 72.dp, 40.dp)
        IconButton(AppIcons.Next, "Next song", player::next, size = 42.dp, target = 64.dp, tint = Color.White)
        SwitchIcon(
            if (repeat == Repeat.ONE) AppIcons.RepeatOne else AppIcons.Repeat, "Repeat", repeat != Repeat.OFF,
            when (repeat) {
                Repeat.OFF -> "Off"
                Repeat.ALL -> "The whole queue"
                Repeat.ONE -> "This song"
            },
            Overhang, player::nextRepeat,
        )
    }
}

/** The controls under the lyrics and the queue, with the way to the other one at the ends. */
@Composable
fun SmallControls(player: PlayerConnection, pane: Pane, onPane: (Pane) -> Unit, modifier: Modifier = Modifier) {
    Row(modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) {
        val lyrics = pane == Pane.LYRICS
        val queue = pane == Pane.QUEUE
        SwitchIcon(AppIcons.Lyrics, "Lyrics", lyrics, if (lyrics) "Shown" else "Hidden", -Overhang) { onPane(if (lyrics) Pane.COVER else Pane.LYRICS) }
        IconButton(AppIcons.Previous, "Previous song", player::previous, size = 38.dp, target = 60.dp, tint = Color.White)
        PlayButton(player, 60.dp, 48.dp, circle = false)
        IconButton(AppIcons.Next, "Next song", player::next, size = 38.dp, target = 60.dp, tint = Color.White)
        SwitchIcon(AppIcons.Queue, "Queue", queue, if (queue) "Shown" else "Hidden", Overhang) { onPane(if (queue) Pane.COVER else Pane.QUEUE) }
    }
}

/** An icon that is on or off. On is the accent colour and a dot, so that it doesn't take colour vision to see it. */
@Composable
private fun SwitchIcon(icon: ImageVector, name: String, on: Boolean, state: String, shift: Dp, onClick: () -> Unit) {
    val accent = LocalPalette.current.accent
    val shown by animateFloatAsState(if (on) 1f else 0f, label = "switch")
    Box(
        Modifier
            .offset(x = shift)
            .size(48.dp)
            .clip(CircleShape)
            .clickable(role = Role.Button, onClick = onClick)
            .semantics {
                contentDescription = name
                stateDescription = state
            }
            .drawBehind {
                drawCircle(accent, 2.dp.toPx() * shown, Offset(size.width / 2, size.height - 5.dp.toPx()))
            },
        contentAlignment = Alignment.Center,
    ) { Icon(icon, null, Modifier.size(26.dp), if (on) accent else Color.White.copy(alpha = 0.86f)) }
}

/** Play or pause. While the next bit of music is loading for longer than a moment, a ring turns around it. */
@Composable
fun PlayButton(player: PlayerConnection, size: Dp, icon: Dp, modifier: Modifier = Modifier, circle: Boolean = true) {
    val playing by player.playing.collectAsStateWithLifecycle()
    val waiting by player.waiting.collectAsStateWithLifecycle()
    var slow by remember { mutableStateOf(false) }
    LaunchedEffect(waiting) {
        if (waiting) delay(500)
        slow = waiting
    }
    val presses = remember { MutableInteractionSource() }
    val pressed by presses.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed) 0.92f else 1f, label = "press")
    val content = if (circle) Color(0xFF101114) else Color.White
    Box(
        modifier
            .size(size)
            .scale(scale)
            .clip(CircleShape)
            .then(if (circle) Modifier.background(Color.White) else Modifier)
            .clickable(presses, ripple(color = content), role = Role.Button, onClick = player::togglePlay)
            .semantics { contentDescription = if (playing) "Pause" else "Play" },
        contentAlignment = Alignment.Center,
    ) {
        Crossfade(playing, animationSpec = tween(120), label = "play") { on ->
            Icon(if (on) AppIcons.Pause else AppIcons.Play, null, Modifier.size(icon), content)
        }
        if (slow) CircularProgressIndicator(Modifier.size(size - 4.dp), color = content.copy(alpha = 0.7f), strokeWidth = 3.dp)
    }
}
