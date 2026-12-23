package org.plsync.player.ui.theme

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import kotlin.random.Random
import org.junit.Assert.assertTrue
import org.junit.Test

/** Everything has to be readable, in every palette and on every cover. WCAG AA: 4.5 to 1 for text. */
class ColorsTest {
    private fun contrast(a: Color, b: Color): Float {
        val (dark, light) = listOf(a.luminance(), b.luminance()).sorted()
        return (light + 0.05f) / (dark + 0.05f)
    }

    private fun check(what: String, front: Color, back: Color, least: Float) =
        contrast(front, back).let { assertTrue("$what: $it to 1", it >= least) }

    @Test fun `every palette is readable`() {
        for (p in Palettes.all) {
            for ((name, back) in listOf("page" to p.page, "bar" to p.bar, "raised" to p.raised)) {
                check("${p.name}: text on $name", p.text, back, 7f)
                check("${p.name}: muted on $name", p.muted, back, 4.5f)
                check("${p.name}: accent on $name", p.accent, back, 4.5f)
            }
            check("${p.name}: faint on page", p.faint, p.page, 4.5f)
            check("${p.name}: button", p.page, p.text, 7f)
        }
    }

    @Test fun `white text is readable on the colours of any cover`() {
        val random = Random(7)
        val covers = List(300) { randomCover(random) } +
            listOf(0xFFFFFFFF, 0xFF000000, 0xFFFFFF00, 0xFF00FFFF, 0xFFFF0000, 0xFF00FF00).map { c -> IntArray(1600) { c.toInt() } }
        for (cover in covers) {
            val tones = CoverTones.from(cover)
            for ((name, tone) in listOf("top" to tones.top, "bottom" to tones.bottom, "warmth" to tones.warmth, "corner" to tones.corner)) {
                check("white on $name", Color.White, tone, 4.5f)
            }
            // the brightest spot of the light, behind large text only
            check("white on light", Color.White, tones.light, 3f)
        }
    }

    /** Two or three areas of loud colours, like many covers. */
    private fun randomCover(random: Random): IntArray {
        val colors = List(random.nextInt(1, 4)) { Color.hsv(random.nextFloat() * 360, random.nextFloat(), random.nextFloat()) }
        return IntArray(1600) { i ->
            val c = colors[i * colors.size / 1600]
            (0xFF shl 24) or ((c.red * 255).toInt() shl 16) or ((c.green * 255).toInt() shl 8) or (c.blue * 255).toInt()
        }
    }
}
