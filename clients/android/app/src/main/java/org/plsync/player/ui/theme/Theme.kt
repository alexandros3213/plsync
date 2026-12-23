package org.plsync.player.ui.theme

import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf

val LocalPalette = staticCompositionLocalOf { Palettes.all.first() }

/** Sets the colours and the type for everything inside. Material's components get the same colours. */
@Composable
fun PlsyncTheme(palette: Palette, content: @Composable () -> Unit) {
    val scheme = remember(palette) {
        darkColorScheme(
            primary = palette.accent,
            onPrimary = palette.page,
            primaryContainer = palette.raised,
            onPrimaryContainer = palette.text,
            secondary = palette.muted,
            onSecondary = palette.page,
            secondaryContainer = palette.raised,
            onSecondaryContainer = palette.text,
            background = palette.page,
            onBackground = palette.text,
            surface = palette.page,
            onSurface = palette.text,
            surfaceVariant = palette.raised,
            onSurfaceVariant = palette.muted,
            surfaceContainerLowest = palette.page,
            surfaceContainerLow = palette.bar,
            surfaceContainer = palette.bar,
            surfaceContainerHigh = palette.raised,
            surfaceContainerHighest = palette.raised,
            inverseSurface = palette.text,
            inverseOnSurface = palette.page,
            inversePrimary = palette.accent,
            outline = palette.faint,
            outlineVariant = palette.line,
            error = palette.bad,
        )
    }
    MaterialTheme(colorScheme = scheme, typography = Type.material) {
        CompositionLocalProvider(
            LocalPalette provides palette,
            LocalContentColor provides palette.text,
            LocalTextStyle provides Type.body,
            content = content,
        )
    }
}
