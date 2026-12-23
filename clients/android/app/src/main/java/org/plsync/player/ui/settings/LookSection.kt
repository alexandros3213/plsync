package org.plsync.player.ui.settings

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Palette
import org.plsync.player.ui.theme.Palettes
import org.plsync.player.ui.theme.Type

/** The colours of the app. A tap changes them at once. */
@Composable
fun LookSection() {
    val settings = LocalGraph.current.settings
    val chosen by settings.palette.flow.collectAsStateWithLifecycle()
    PartHeader("Colours")
    Row(
        Modifier.horizontalScroll(rememberScrollState()).selectableGroup().padding(horizontal = PageMargin - 6.dp, vertical = 4.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        for (palette in Palettes.all) {
            PaletteSwatch(palette, on = palette.name == Palettes.byName(chosen).name) { settings.palette.value = palette.name }
        }
    }
}

@Composable
private fun PaletteSwatch(palette: Palette, on: Boolean, onSelect: () -> Unit) {
    val here = LocalPalette.current
    Column(
        Modifier
            .clip(RoundedCornerShape(18.dp))
            .selectable(on, role = Role.RadioButton, onClick = onSelect)
            .padding(6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        val shape = RoundedCornerShape(12.dp)
        TinyApp(palette, Modifier.border(2.dp, if (on) here.text else Color.Transparent, shape).padding(4.dp).clip(RoundedCornerShape(9.dp)))
        Spacer(Modifier.height(5.dp))
        Text(palette.name.replaceFirstChar(Char::uppercase), style = Type.small, color = if (on) here.text else here.muted)
    }
}

/** The app seen from far away: a title, a song that plays, two others, and the tabs. */
@Composable
private fun TinyApp(palette: Palette, modifier: Modifier) = Canvas(modifier.size(62.dp, 78.dp)) {
    fun line(color: Color, x: Int, y: Int, width: Int, height: Int = 4) =
        drawRoundRect(color, Offset(x.dp.toPx(), y.dp.toPx()), Size(width.dp.toPx(), height.dp.toPx()), CornerRadius(2.dp.toPx()))
    drawRect(palette.page)
    line(palette.text, 8, 9, 28, 6)
    for ((i, color) in listOf(palette.accent, palette.text, palette.text).withIndex()) {
        val y = 22 + i * 14
        line(palette.raised, 8, y, 10, 10)
        line(color, 22, y + 1, if (i == 1) 24 else 30, 3)
        line(palette.muted, 22, y + 6, if (i == 1) 18 else 14, 3)
    }
    drawRect(palette.bar, Offset(0f, 65.dp.toPx()), size)
    for (i in 0..3) line(if (i == 0) palette.text else palette.faint, 9 + i * 13, 69, 5, 5)
}
