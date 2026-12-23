package org.plsync.player.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.colorspace.ColorSpaces
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/**
 * The colours a cover gives to the player: two for the background from top to bottom, three soft lights on it.
 * All of them are dark enough for white text.
 */
@Immutable
data class CoverTones(val top: Color, val bottom: Color, val light: Color, val warmth: Color, val corner: Color) {
    companion object {
        /** While there is no cover: the default palette's greys. */
        val None = of(emptyList())

        /** Finds the tones in a picture. A small one is enough (40 by 40 is plenty). */
        fun from(pixels: IntArray): CoverTones = of(mainShades(pixels))

        private fun of(shades: List<Shade>): CoverTones {
            val main = shades.firstOrNull() ?: Shade(0.4f, 0.004f, 4.9f, 1f)
            // the second light: a colour that is clearly another one, else the same colour once more
            val other = shades.drop(1).firstOrNull { it.weight > 0.03f && it.chroma > 0.035f && hueGap(it.hue, main.hue) > 0.6f } ?: main
            return CoverTones(
                top = shade(0.37f, main, 0.060f),
                bottom = shade(0.225f, main, 0.032f),
                light = shade(0.535f, main, 0.085f),
                warmth = shade(0.465f, other, 0.105f),
                corner = shade(0.385f, other, 0.055f),
            )
        }

        private fun shade(lightness: Float, like: Shade, maxChroma: Float) =
            fromOkLch(lightness, minOf(like.chroma, maxChroma), like.hue)
    }
}

/** One colour of the picture: OKLCH values and how much of the picture it covers, colourful parts counting more. */
internal class Shade(val lightness: Float, val chroma: Float, val hue: Float, val weight: Float)

/** Sorts the pixels into 18 hues (and the greys) and returns the strongest ones, most important first. */
internal fun mainShades(pixels: IntArray): List<Shade> {
    if (pixels.isEmpty()) return emptyList()
    val weight = FloatArray(BINS + 1)
    val l = FloatArray(BINS + 1)
    val a = FloatArray(BINS + 1)
    val b = FloatArray(BINS + 1)
    for (argb in pixels) {
        val lab = Color(argb).convert(ColorSpaces.Oklab)
        val (light, x, y) = Triple(lab.red, lab.green, lab.blue)
        val chroma = hypot(x, y)
        val bin = if (chroma < 0.025f) BINS else ((atan2(y, x) + PI2) % PI2 / PI2 * BINS).toInt().coerceIn(0, BINS - 1)
        // nearly black and nearly white say little about a cover; colour says a lot
        val w = (0.15f + chroma * 9f) * (1f - abs(light - 0.55f)).coerceIn(0.2f, 1f)
        weight[bin] += w
        l[bin] += light * w
        a[bin] += x * w
        b[bin] += y * w
    }
    val total = weight.sum()
    return weight.indices.filter { weight[it] > 0f }.map { i ->
        val (x, y) = a[i] / weight[i] to b[i] / weight[i]
        Shade(l[i] / weight[i], hypot(x, y), (atan2(y, x) + PI2) % PI2, weight[i] / total)
    }.sortedByDescending { it.weight }
}

private const val BINS = 18
private const val PI2 = (2 * Math.PI).toFloat()

private fun hueGap(a: Float, b: Float): Float = abs(a - b).let { minOf(it, PI2 - it) }

private fun fromOkLch(lightness: Float, chroma: Float, hue: Float): Color =
    Color(lightness, chroma * cos(hue), chroma * sin(hue), 1f, ColorSpaces.Oklab).convert(ColorSpaces.Srgb)
        .let { Color(it.red.coerceIn(0f, 1f), it.green.coerceIn(0f, 1f), it.blue.coerceIn(0f, 1f)) }
