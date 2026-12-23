package org.plsync.player.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** One line of the settings: what it is, a sentence about it, and something at the [end]. */
@Composable
fun SettingRow(title: String, detail: String?, modifier: Modifier = Modifier, end: (@Composable () -> Unit)? = null) = Row(
    modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = PageMargin, vertical = 10.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(title, style = Type.rowTitle)
        if (detail != null) Text(detail, Modifier.padding(top = 1.dp), style = Type.rowDetail, color = LocalPalette.current.muted)
    }
    if (end != null) {
        Spacer(Modifier.width(16.dp))
        end()
    }
}

/** On or off. The whole line can be pressed. */
@Composable
fun SwitchRow(title: String, detail: String, on: Boolean, onChange: (Boolean) -> Unit) =
    SettingRow(title, detail, Modifier.toggleable(on, role = Role.Switch, onValueChange = onChange)) { Switch(on, null) }

/** One of several, of which exactly one is on. */
@Composable
fun ChoiceRow(title: String, detail: String, on: Boolean, onSelect: () -> Unit) =
    SettingRow(title, detail, Modifier.selectable(on, role = Role.RadioButton, onClick = onSelect)) { ChoiceMark(on) }

@Composable
fun ChoiceMark(on: Boolean, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    Icon(if (on) AppIcons.CheckCircle else AppIcons.RadioOff, null, modifier.size(24.dp), if (on) palette.accent else palette.faint)
}

/** A sentence that explains what is above it. */
@Composable
fun SettingNote(text: String, modifier: Modifier = Modifier) = Text(
    text, modifier.padding(horizontal = PageMargin, vertical = 6.dp),
    style = Type.rowDetail, color = LocalPalette.current.muted,
)

/** Something that has to be done before a setting works. */
@Composable
fun SettingCard(title: String, text: String, buttons: @Composable ColumnScope.() -> Unit) = Column(
    Modifier
        .padding(horizontal = PageMargin, vertical = 6.dp)
        .fillMaxWidth()
        .clip(RoundedCornerShape(14.dp))
        .background(LocalPalette.current.raised)
        .padding(16.dp),
    Arrangement.spacedBy(6.dp),
) {
    Text(title, style = Type.rowTitle)
    Text(text, style = Type.rowDetail, color = LocalPalette.current.muted)
    buttons()
}
