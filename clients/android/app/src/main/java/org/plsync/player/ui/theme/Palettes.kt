package org.plsync.player.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.ui.graphics.Color

/**
 * The colours of the whole app. Every palette is dark; the player adds the colours of the cover on top
 * (see CoverColors.kt). To add a palette, add a line to [Palettes.all]: the settings screen lists them.
 */
@Immutable
class Palette(
    /** Saved in the settings and shown there. */
    val name: String,
    /** The page itself. */
    val page: Color,
    /** The tab bar, sheets and cards. */
    val bar: Color,
    /** Chips, text fields and quiet buttons. */
    val raised: Color,
    /** What is switched on, and what is playing. Nothing else. */
    val accent: Color,
    val text: Color,
    /** Second lines. */
    val muted: Color,
    /** Hints and what can't be pressed. Still readable: 4.5 to 1 on the page. */
    val faint: Color,
    /** Thin lines. */
    val line: Color,
) {
    val good = Color(0xFF4ADE80)
    val bad = Color(0xFFFF8A80)
    val warn = Color(0xFFFFC857)
}

private fun palette(name: String, page: Int, bar: Int, raised: Int, accent: Int, text: Int, muted: Int, faint: Int, line: Int): Palette {
    fun c(rgb: Int) = Color(0xFF000000 or rgb.toLong())
    return Palette(name, c(page), c(bar), c(raised), c(accent), c(text), c(muted), c(faint), c(line))
}

object Palettes {
    /** The first one is what a new phone starts with. The others are the web interface's palettes. */
    val all = listOf(
        palette("c90", 0x0e0e11, 0x141418, 0x27272b, 0xffb054, 0xffffff, 0xb3b3ba, 0x8b8b94, 0x2a2a30),
        palette("mono", 0x0a0a0a, 0x121212, 0x232325, 0xffffff, 0xededed, 0xa3a3a3, 0x858585, 0x262626),
        palette("amber", 0x0c0a06, 0x15110a, 0x261e12, 0xffb000, 0xf5dca8, 0xc4a56b, 0x977f4d, 0x362a17),
        palette("emerald", 0x050b08, 0x0b130f, 0x14241d, 0x34d399, 0xcdeee0, 0x8cbfa8, 0x639280, 0x1b2e25),
        palette("nord", 0x242933, 0x2e3440, 0x3b4252, 0x88c0d0, 0xe5e9f0, 0xb4bccb, 0x9aa3b5, 0x434c5e),
        palette("sepia", 0x16120e, 0x1f1a14, 0x2f271e, 0xe8b872, 0xeadfcb, 0xb9a88c, 0x908168, 0x3a3025),
        palette("blossom", 0x140d10, 0x1d1317, 0x2f2027, 0xf6b3c8, 0xf3dfe6, 0xc69fad, 0x9b7a87, 0x3a2830),
    )

    fun byName(name: String): Palette = all.firstOrNull { it.name == name } ?: all.first()
}
