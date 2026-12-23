package org.plsync.player.ui.components

import android.animation.ValueAnimator
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.key
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay

/** A list that goes on under the cover's colours fades out instead of being cut off. */
fun Modifier.softEdges(top: Dp, bottom: Dp): Modifier =
    graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }.drawWithContent {
        drawContent()
        if (top > 0.dp) fadeOut(Offset.Zero, Size(size.width, top.toPx()), Brush.verticalGradient(OUT_IN, endY = top.toPx()))
        val from = size.height - bottom.toPx()
        if (bottom > 0.dp) fadeOut(Offset(0f, from), Size(size.width, bottom.toPx()), Brush.verticalGradient(IN_OUT, from, size.height))
    }

/** One line of text. What doesn't fit glides past twice, with soft ends. With animations off it ends in "…" instead. */
@Composable
fun GlidingText(text: String, style: TextStyle, modifier: Modifier = Modifier) {
    if (!ValueAnimator.areAnimatorsEnabled()) {
        Text(text, modifier, style = style, maxLines = 1, overflow = TextOverflow.Ellipsis)
        return
    }
    key(text) {
        val place = rememberScrollState()
        val dp = with(LocalDensity.current) { 1.dp.toPx() }
        LaunchedEffect(place.maxValue) {
            if (place.maxValue == 0 || place.maxValue == Int.MAX_VALUE) return@LaunchedEffect
            repeat(2) {
                delay(2_500)
                place.animateScrollTo(place.maxValue, tween((place.maxValue / dp / GLIDE * 1000).toInt(), easing = LinearEasing))
                delay(1_200)
                place.animateScrollTo(0, tween(500))
            }
        }
        Text(text, modifier.softSides(place).horizontalScroll(place, enabled = false), style = style, maxLines = 1, softWrap = false)
    }
}

/** Only the side that hides something is soft. */
private fun Modifier.softSides(place: ScrollState): Modifier = graphicsLayer {
    compositingStrategy = if (place.maxValue > 0) CompositingStrategy.Offscreen else CompositingStrategy.Auto
}.drawWithContent {
    drawContent()
    val soft = Size(18.dp.toPx(), size.height)
    val right = size.width - soft.width
    if (place.value > 0) fadeOut(Offset.Zero, soft, Brush.horizontalGradient(OUT_IN, endX = soft.width))
    if (place.value < place.maxValue) fadeOut(Offset(right, 0f), soft, Brush.horizontalGradient(IN_OUT, right, size.width))
}

private fun DrawScope.fadeOut(at: Offset, part: Size, how: Brush) =
    drawRect(how, at, part, blendMode = BlendMode.DstIn)

private val OUT_IN = listOf(Color.Transparent, Color.Black)
private val IN_OUT = listOf(Color.Black, Color.Transparent)

/** dp a second: slow enough to read. */
private const val GLIDE = 40f
