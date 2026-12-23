package org.plsync.player.ui.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin
import org.plsync.core.SongMark
import org.plsync.core.Track
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** How far everything stays from the left and right edge of the screen. */
val PageMargin = 18.dp

/**
 * One song in a list. A tap plays it; holding it, or the three dots, opens its menu.
 *
 * A row only shows what it is given and looks nothing up, so that a list of thousands scrolls smoothly.
 *
 * @param current this is the song in the player; [playing] says whether it is moving
 * @param lead what stands on the left: the cover, or the song's number on an album
 * @param onKeep shows a "Keep" button, for Discover songs that would go away again
 */
@Composable
fun SongRow(
    song: Track, onClick: () -> Unit, onMore: () -> Unit,
    modifier: Modifier = Modifier,
    current: Boolean = false, playing: Boolean = false,
    detail: String = song.artist,
    mark: SongMark? = null, onKeep: (() -> Unit)? = null,
    lead: @Composable () -> Unit = { Cover(song.coverArt, song.album, Modifier.size(50.dp)) },
) {
    val palette = LocalPalette.current
    Row(
        modifier
            .fillMaxWidth()
            .combinedClickable(
                role = Role.Button, onClickLabel = "Play", onLongClickLabel = "Open the song's menu",
                onLongClick = onMore, onClick = onClick,
            )
            .heightIn(min = 64.dp)
            .padding(start = PageMargin, end = 4.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        lead()
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(
                song.title, style = Type.rowTitle, color = if (current) palette.accent else palette.text,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (mark != null) MarkIcon(mark)
                Text(detail, style = Type.rowDetail, color = palette.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Spacer(Modifier.width(10.dp))
        if (current && onKeep != null) NowPlayingBars(playing, Modifier.padding(end = 6.dp))
        when {
            onKeep != null -> KeepButton(onKeep)
            current -> NowPlayingBars(playing)
            else -> Text(clock(song.duration.toLong()), style = Type.rowDetail, color = palette.muted)
        }
        IconButton(AppIcons.More, "More about ${song.title}", onMore, tint = palette.muted, size = 22.dp)
    }
}

@Composable
private fun MarkIcon(mark: SongMark) {
    val palette = LocalPalette.current
    when {
        mark.suspect != null -> Icon(AppIcons.Report, "Maybe the wrong song", Modifier.padding(end = 5.dp).size(16.dp), palette.warn)
        mark.kept -> Icon(AppIcons.CheckCircle, "Kept", Modifier.padding(end = 5.dp).size(16.dp), palette.good)
    }
}

@Composable
private fun KeepButton(onClick: () -> Unit) {
    val palette = LocalPalette.current
    Box(
        Modifier
            .clip(CircleShape)
            .clickable(role = Role.Button, onClickLabel = "Keep this song", onClick = onClick)
            .defaultMinSize(minWidth = 48.dp, minHeight = 48.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            "Keep", Modifier.border(1.5.dp, palette.muted, CircleShape).padding(horizontal = 11.dp, vertical = 5.dp),
            style = Type.small, color = palette.text, fontWeight = FontWeight.SemiBold,
        )
    }
}

/** Four little bars that dance while the song plays and stand still while it is paused. */
@Composable
fun NowPlayingBars(moving: Boolean, modifier: Modifier = Modifier, color: Color = LocalPalette.current.accent) {
    val time = if (moving) {
        rememberInfiniteTransition(label = "bars")
            .animateFloat(0f, 1f, infiniteRepeatable(tween(3200, easing = LinearEasing)), label = "bars")
    } else {
        null
    }
    Canvas(modifier.size(22.dp, 18.dp).semantics { contentDescription = if (moving) "Playing" else "Paused" }) {
        val gap = 2.5.dp.toPx()
        val width = (size.width - gap * 3) / 4
        for (bar in 0 until 4) {
            // each bar has its own speed, all of them whole numbers, so the loop has no visible seam
            val height = if (time == null) STILL[bar] else 0.25f + 0.75f * abs(sin((time.value * SPEEDS[bar] + bar * 0.23f) * PI.toFloat()))
            val top = size.height * (1 - height)
            drawRoundRect(color, Offset(bar * (width + gap), top), Size(width, size.height - top), CornerRadius(width / 3))
        }
    }
}

private val STILL = floatArrayOf(0.45f, 0.75f, 0.3f, 0.6f)
private val SPEEDS = intArrayOf(5, 8, 6, 9)

/** "FLAC 24/96", in a thin frame. Shows nothing when the server doesn't know the format. */
@Composable
fun QualityBadge(song: Track, modifier: Modifier = Modifier, color: Color = LocalPalette.current.muted) {
    val quality = song.quality() ?: return
    Text(
        quality,
        modifier.border(1.dp, color.copy(alpha = 0.4f), RoundedCornerShape(4.dp)).padding(horizontal = 6.dp, vertical = 2.dp),
        style = Type.tab, color = color, fontWeight = FontWeight.Bold, maxLines = 1,
    )
}
