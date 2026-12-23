package org.plsync.player.ui.soulseek

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import kotlin.math.acos
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Palette

/** Width to height of a cassette. */
const val CASSETTE_SHAPE = 1.6f

/**
 * A see-through cassette. The tape on the left reel is what you took, the tape on the right reel what you gave back,
 * and as on a real one the areas are true to the amounts: half as much given is half as much tape to see.
 *
 * New numbers wind the tape on. The numbers themselves stand below the picture, so screen readers skip it.
 */
@Composable
fun Cassette(taken: Long, given: Long, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    val share = if (given == 0L) 0f else given.toFloat() / (taken + given)
    var shown by rememberSaveable { mutableFloatStateOf(0f) }
    val wound = remember { Animatable(shown) }
    LaunchedEffect(share) {
        shown = share
        wound.animateTo(share, tween(1400, easing = FastOutSlowInEasing))
    }
    Canvas(modifier.aspectRatio(CASSETTE_SHAPE)) {
        // drawn on a sheet of 320 by 200, whatever the real size
        scale(size.width / SHEET.width, Offset.Zero) { cassette(palette, wound.value) }
    }
}

private val SHEET = Size(320f, 200f)
private val LEFT = Offset(96f, 88f)
private val RIGHT = Offset(224f, 88f)
private const val HUB = 21f
private const val FULL = 72f

private fun DrawScope.cassette(palette: Palette, given: Float) {
    drawRoundRect(palette.raised, size = SHEET, cornerRadius = CornerRadius(16f))
    drawRoundRect(palette.page, Offset(11f, 10f), Size(298f, 156f), CornerRadius(10f))
    for (x in listOf(17f, 303f)) drawCircle(palette.faint, 2.5f, Offset(x, 183f)) // screws
    // the holes for the player's pins, in the thicker part at the bottom
    for ((x, radius) in listOf(98f to 5f, 128f to 3.5f, 192f to 3.5f, 222f to 5f)) drawCircle(palette.page, radius, Offset(x, 183f))

    val taken = radiusOf(1 - given)
    val back = radiusOf(given)
    val rollers = listOf(Offset(26f, 152f), Offset(294f, 152f))
    val tape = palette.faint
    drawLine(tape, touch(LEFT, taken, rollers[0], left = true), rollers[0] - Offset(4f, 0f), 1.6f, StrokeCap.Round)
    drawLine(tape, touch(RIGHT, back, rollers[1], left = false), rollers[1] + Offset(4f, 0f), 1.6f, StrokeCap.Round)
    drawLine(tape, rollers[0] + Offset(0f, 5f), rollers[1] + Offset(0f, 5f), 1.6f, StrokeCap.Round)
    for (roller in rollers) drawCircle(palette.muted, 4.2f, roller)

    reel(LEFT, taken, palette.faint, palette, turned = given * 1100)
    reel(RIGHT, back, palette.text, palette, turned = given * 1500)
}

/** The tape is a ring around the hub; its area, not its radius, grows with the amount. */
private fun radiusOf(part: Float) = sqrt(HUB * HUB + part * (FULL * FULL - HUB * HUB))

private fun DrawScope.reel(center: Offset, radius: Float, tape: Color, palette: Palette, turned: Float) {
    if (radius > HUB + 0.5f) {
        drawCircle(tape, radius, center)
        // the windings, and the light on them
        var winding = HUB + 4f
        while (winding < radius - 1f) {
            drawCircle(palette.page.copy(alpha = 0.16f), winding, center, style = Stroke(0.7f))
            winding += 3.4f
        }
        drawCircle(Brush.sweepGradient(LIGHT.map { palette.page.copy(alpha = it) }, center), radius, center)
    }
    drawCircle(palette.page, HUB, center)
    drawCircle(palette.muted, HUB - 6f, center, style = Stroke(7f))
    rotate(turned, center) {
        for (tooth in 0 until 6) rotate(tooth * 60f, center) {
            drawRoundRect(palette.muted, center + Offset(-1.8f, -HUB + 7f), Size(3.6f, 7f), CornerRadius(1.2f))
        }
    }
}

/** Wound tape shines in two directions; this is how much darker it is in between. */
private val LIGHT = listOf(0.34f, 0.05f, 0.34f, 0.42f, 0.34f, 0.05f, 0.34f, 0.42f, 0.34f)

/** Where a line from [point] just touches the circle, on its left or its right side. */
private fun touch(center: Offset, radius: Float, point: Offset, left: Boolean): Offset {
    val way = point - center
    val open = acos((radius / way.getDistance()).coerceAtMost(1f))
    val angle = atan2(way.y, way.x) + if (left) open else -open
    return center + Offset(cos(angle), sin(angle)) * radius
}
