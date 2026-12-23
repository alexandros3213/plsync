package org.plsync.player.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import org.plsync.player.R

/** Commissioner: one file with every weight, and Latin, Greek and Cyrillic drawn by the same hand. */
@OptIn(ExperimentalTextApi::class)
val Commissioner = FontFamily(
    listOf(400, 500, 600, 700, 800).map { weight ->
        Font(
            R.font.commissioner,
            FontWeight(weight),
            variationSettings = FontVariation.Settings(FontVariation.weight(weight)),
        )
    },
)

/** Silkscreen: plsync's pixel font, for the app's own headings. It has no Greek, so names never use it. */
val Silkscreen = FontFamily(Font(R.font.silkscreen_regular))

private fun type(size: Double, weight: Int, lineHeight: TextUnit, spacing: Double = 0.0) = TextStyle(
    fontFamily = Commissioner,
    fontWeight = FontWeight(weight),
    fontSize = size.sp,
    lineHeight = lineHeight,
    letterSpacing = spacing.em,
    // numbers of equal width: times and counts don't jump about
    fontFeatureSettings = "tnum",
    lineHeightStyle = LineHeightStyle(LineHeightStyle.Alignment.Center, LineHeightStyle.Trim.None),
)

/** Every text size of the app. Use these, not a size of your own. */
object Type {
    /** The name of a playlist, album or artist on its own page. */
    val pageName = type(28.0, 800, 1.12.em, -0.02)
    val playerTitle = type(24.0, 800, 1.15.em, -0.015)
    val playerArtist = type(17.0, 400, 1.3.em)
    val lyrics = type(27.0, 800, 1.22.em, -0.015)

    /** Titles of sheets and of empty pages. */
    val heading = type(20.0, 700, 1.25.em, -0.01)
    val rowTitle = type(16.0, 600, 1.25.em)
    val rowDetail = type(14.0, 400, 1.3.em)
    val body = type(15.0, 400, 1.45.em)
    val button = type(16.0, 600, 1.2.em)
    val chip = type(14.0, 600, 1.2.em)
    val small = type(13.0, 500, 1.3.em)
    val tab = type(11.5, 600, 1.2.em)

    /** Material's own components (text fields, dialogs) take their text from here. */
    val material = Typography().run {
        copy(
            headlineSmall = heading, titleLarge = heading, titleMedium = rowTitle, titleSmall = chip,
            bodyLarge = rowTitle.copy(fontWeight = FontWeight.Normal), bodyMedium = body, bodySmall = small,
            labelLarge = button, labelMedium = small, labelSmall = tab,
        )
    }
}
