package org.plsync.player.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** A row of chips of which one is on: Playlists, Albums, Artists, Loved. */
@Composable
fun <T> ChoiceChips(options: List<T>, selected: T, label: (T) -> String, onSelect: (T) -> Unit, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    Row(
        modifier.horizontalScroll(rememberScrollState()).selectableGroup().padding(horizontal = 16.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        for (option in options) {
            val on = option == selected
            val background by animateColorAsState(if (on) palette.text else palette.raised, label = "chip")
            // the chip is 36 dp high, the finger gets 48
            Box(
                Modifier
                    .defaultMinSize(minHeight = 48.dp)
                    .selectable(on, interactionSource = null, indication = null, role = Role.Tab) { onSelect(option) },
                contentAlignment = Alignment.Center,
            ) {
                Box(
                    Modifier.clip(CircleShape).background(background).defaultMinSize(minHeight = 36.dp).padding(horizontal = 16.dp),
                    contentAlignment = Alignment.Center,
                ) { Text(label(option), style = Type.chip, color = if (on) palette.page else palette.text) }
            }
        }
    }
}

/** "Recently played", with the two arrows: opens the choice of orders. */
@Composable
fun SortButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier
            .clip(CircleShape)
            .clickable(role = Role.Button, onClickLabel = "Change the order", onClick = onClick)
            .heightIn(min = 48.dp)
            .padding(horizontal = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(AppIcons.Sort, null, Modifier.size(20.dp))
        Spacer(Modifier.width(6.dp))
        Text(label, style = Type.chip)
    }
}

/** A list of options of which one is on, in a sheet from the bottom. Picking one closes it. */
@Composable
fun <T> ChoiceSheet(title: String, options: List<T>, selected: T, label: (T) -> String, onSelect: (T) -> Unit, onDismiss: () -> Unit) {
    val palette = LocalPalette.current
    AppSheet(onDismiss) { close ->
        SheetTitle(title)
        for (option in options) {
            val on = option == selected
            Row(
                Modifier
                    .fillMaxWidth()
                    .selectable(on, role = Role.RadioButton) { onSelect(option); close() }
                    .heightIn(min = 52.dp)
                    .padding(horizontal = 24.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(label(option), Modifier.weight(1f), style = Type.rowTitle, color = if (on) palette.accent else palette.text)
                if (on) Icon(AppIcons.Check, null, Modifier.size(24.dp), palette.accent)
            }
        }
    }
}
