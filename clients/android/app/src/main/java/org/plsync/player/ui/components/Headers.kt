package org.plsync.player.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** The top of a tab: its name in pixel letters, and what can be done here on the right. */
@Composable
fun TabHeader(title: String, modifier: Modifier = Modifier, actions: @Composable RowScope.() -> Unit = {}) {
    Row(
        modifier
            .fillMaxWidth()
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))
            .heightIn(min = 60.dp)
            .padding(start = PageMargin, end = 6.dp, top = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PixelTitle(title, Modifier.weight(1f))
        actions()
    }
}

/** For a page whose title scrolls away: keeps the clock and the signs beside it readable. */
@Composable
fun Modifier.clearStatusBar(): Modifier {
    val page = LocalPalette.current.page
    val bar = WindowInsets.statusBars.getTop(LocalDensity.current)
    if (bar == 0) return this
    return drawWithContent {
        drawContent()
        val height = bar * 1.3f
        drawRect(Brush.verticalGradient(0.7f to page, 1f to page.copy(alpha = 0f), endY = height), size = Size(size.width, height))
    }
}

/**
 * The bar on top of a page that was opened from another one. It lies over the page: without a background at
 * first, and with one, and the page's name, once the page's own title has scrolled away ([solid]).
 */
@Composable
fun PageBar(
    title: String, onBack: () -> Unit, solid: Boolean,
    modifier: Modifier = Modifier, background: Color = LocalPalette.current.page,
    actions: @Composable RowScope.() -> Unit = {},
) {
    val shown by animateFloatAsState(if (solid) 1f else 0f, label = "bar")
    Row(
        modifier
            .fillMaxWidth()
            .drawBehind { drawRect(background, alpha = shown) }
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))
            .heightIn(min = 56.dp)
            .padding(horizontal = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconButton(AppIcons.Back, "Back", onBack)
        Text(
            title,
            Modifier.weight(1f).padding(horizontal = 6.dp).graphicsLayer { alpha = shown }.semantics { heading() },
            style = Type.heading, maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
        actions()
    }
}
