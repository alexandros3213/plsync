package org.plsync.player.ui

import androidx.annotation.DrawableRes
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.components.PixelIcon
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

val TabBarHeight = 62.dp
val SideBarWidth = 88.dp

/** The four tabs at the bottom. A tap on the one that is open goes back to its start, then to its top. */
@Composable
fun TabBar(navigator: Navigator, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    Column(modifier.fillMaxWidth().background(palette.bar).navigationBarsPadding()) {
        Row(Modifier.fillMaxWidth().height(TabBarHeight).selectableGroup()) {
            for (tab in Tab.entries) TabButton(tab, navigator, Modifier.weight(1f).fillMaxHeight())
        }
    }
}

/** The same four on the left, for tablets and for phones on their side. */
@Composable
fun SideBar(navigator: Navigator, modifier: Modifier = Modifier) {
    Column(
        modifier.fillMaxHeight().background(LocalPalette.current.bar).safeDrawingPadding().width(SideBarWidth).selectableGroup(),
        verticalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterVertically),
    ) {
        for (tab in Tab.entries) TabButton(tab, navigator, Modifier.fillMaxWidth().height(TabBarHeight))
    }
}

@Composable
private fun TabButton(tab: Tab, navigator: Navigator, modifier: Modifier) {
    val palette = LocalPalette.current
    val open = navigator.tab == tab
    val color = if (open) palette.text else palette.muted
    Column(
        modifier.selectable(open, interactionSource = null, indication = null, role = Role.Tab) { navigator.select(tab) },
        Arrangement.Center, Alignment.CenterHorizontally,
    ) {
        TabIcon(tab.icon, open, color)
        Spacer(Modifier.height(3.dp))
        Text(tab.label, style = Type.tab, color = color, maxLines = 1)
    }
}

/** A light pill grows behind the icon of the open tab. */
@Composable
private fun TabIcon(@DrawableRes icon: Int, open: Boolean, color: Color) {
    val shown by animateFloatAsState(if (open) 1f else 0f, label = "tab")
    val pill = LocalPalette.current.text
    Box(
        Modifier.size(56.dp, 30.dp).drawBehind {
            val width = size.width * (0.5f + 0.5f * shown)
            drawRoundRect(
                pill, Offset((size.width - width) / 2, 0f), Size(width, size.height), CornerRadius(size.height / 2), alpha = 0.13f * shown,
            )
        },
        contentAlignment = Alignment.Center,
    ) { PixelIcon(icon, null, size = 24.dp, tint = color) }
}
