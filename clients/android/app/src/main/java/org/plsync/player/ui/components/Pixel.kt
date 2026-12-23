package org.plsync.player.ui.components

import androidx.annotation.DrawableRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.MotionDurationScale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.painter.BitmapPainter
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.imageResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import kotlin.math.floor
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import org.plsync.player.R
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Silkscreen

// plsync's pixel art: headings, the tabs' icons, C-90, and the picture for songs without a cover.

/** One of the 16-pixel icons (`R.drawable.ic_…`, from desktop/assets/sprites/icons), in one colour and without blur. */
@Composable
fun PixelIcon(
    @DrawableRes id: Int, contentDescription: String?,
    modifier: Modifier = Modifier, size: Dp = 24.dp, tint: Color = LocalContentColor.current,
) {
    val picture = ImageBitmap.imageResource(id)
    val painter = remember(picture) { BitmapPainter(picture, filterQuality = FilterQuality.None) }
    Icon(painter, contentDescription, modifier.size(size), tint)
}

/** The title of a screen, in the pixel font. Only for the app's own English words: the font has no Greek. */
@Composable
fun PixelTitle(text: String, modifier: Modifier = Modifier) = PixelText(text, 29.sp, modifier.semantics { heading() })

/** The title of a part of a screen. */
@Composable
fun PixelHeading(text: String, modifier: Modifier = Modifier) = PixelText(text, 17.sp, modifier.semantics { heading() })

@Composable
private fun PixelText(text: String, size: TextUnit, modifier: Modifier) {
    // a letter is 8 font pixels high; a size that is a multiple of 8 screen pixels keeps the edges sharp
    val sharp = with(LocalDensity.current) { ((size.toPx() / 8).roundToInt() * 8).toSp() }
    Text(
        text, modifier,
        style = TextStyle(fontFamily = Silkscreen, fontSize = sharp, lineHeight = 1.1.em, letterSpacing = (-0.04).em),
        color = LocalPalette.current.text,
    )
}

/** C-90's moods: a row of four pictures in mascot.png, and how fast they play. */
enum class Mood(internal val row: Int, internal val picturesPerSecond: Int) {
    IDLE(0, 3), BUSY(1, 10), SEARCHING(2, 4), HAPPY(3, 6), ERROR(4, 4), RANT(5, 12), TALK(6, 10), ANGRY(7, 12), EXPLAIN(8, 4);

    companion object {
        /** plsync's words for a verdict about how you share. */
        fun of(verdict: String): Mood = when (verdict) {
            "praise", "great", "good", "generous", "success" -> HAPPY
            "leech", "angry", "talk_angry", "rant" -> ANGRY
            "error", "offline" -> ERROR
            "fair", "ok", "talk" -> TALK
            else -> EXPLAIN
        }
    }
}

/** C-90, plsync's cassette. Shows up only in small moments: nothing here yet, loading, an error, a strike. */
@Composable
fun Mascot(mood: Mood, modifier: Modifier = Modifier, size: Dp = 96.dp) {
    val sheet = ImageBitmap.imageResource(R.drawable.mascot)
    var picture by remember(mood) { mutableIntStateOf(0) }
    LaunchedEffect(mood) {
        // "Remove animations" is on in Android's settings: C-90 keeps still
        if (coroutineContext[MotionDurationScale]?.scaleFactor == 0f) return@LaunchedEffect
        while (true) {
            delay(1000L / mood.picturesPerSecond)
            picture = (picture + 1) % 4
        }
    }
    Canvas(modifier.size(size)) {
        // whole pixels only: 48 of them, each as large as fits
        val side = (this.size.minDimension / 48).toInt().coerceAtLeast(1) * 48
        val left = ((this.size.width - side) / 2).toInt()
        val top = ((this.size.height - side) / 2).toInt()
        drawImage(
            sheet, IntOffset(picture * 48, mood.row * 48), IntSize(48, 48), IntOffset(left, top), IntSize(side, side),
            filterQuality = FilterQuality.None,
        )
    }
}

private val COVER_COLORS = listOf(0xFF2F6B55, 0xFF6B3F7A, 0xFF7A4A2E, 0xFF2E6670, 0xFF5A5A2E, 0xFF703040)

/** For songs without a cover: a small symmetric pattern made from the name, always the same for the same name. */
fun DrawScope.drawPixelCover(name: String) {
    val seed = name.hashCode()
    drawRect(Color(COVER_COLORS[Math.floorMod(seed, COVER_COLORS.size)]))
    // whole screen pixels, or thin lines show between the squares
    val cell = floor(size.width / 7)
    val margin = floor((size.width - 5 * cell) / 2)
    for (y in 0 until 5) for (x in 0 until 3) {
        if ((seed ushr (y * 3 + x)) and 1 == 0) continue
        for (column in setOf(x, 4 - x)) {
            drawRect(Color.White.copy(alpha = 0.35f), Offset(margin + column * cell, margin + y * cell), Size(cell, cell))
        }
    }
}
