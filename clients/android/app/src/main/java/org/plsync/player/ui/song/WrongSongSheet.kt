package org.plsync.player.ui.song

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import org.plsync.core.Track
import org.plsync.core.WrongKind
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.InputField
import org.plsync.player.ui.components.SheetTitle
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Sends a wrong recording back to plsync, which looks for another file or for another song. */
@Composable
fun WrongSongSheet(song: Track, onDismiss: () -> Unit) {
    val edits = LocalGraph.current.edits
    var another by rememberSaveable { mutableStateOf(false) }
    var replacement by rememberSaveable { mutableStateOf("") }
    AppSheet(onDismiss) { close ->
        SheetTitle("What is wrong with it?")
        SongLine(song)
        Column(Modifier.selectableGroup()) {
            Reason("The file is bad", "It is the right song, but it is cut off, noisy or another version. plsync looks for a better file.", !another) { another = false }
            Reason("It is another song", "plsync looks for the song you name here instead.", another) { another = true }
        }
        Column(Modifier.imePadding().padding(horizontal = 24.dp)) {
            AnimatedVisibility(another) {
                InputField(replacement, { replacement = it }, "A link, or “Artist - Title”", Modifier.fillMaxWidth().padding(top = 8.dp))
            }
            StrongButton(
                "Send it back",
                {
                    edits.wrong(song, if (another) WrongKind.ANOTHER_SONG else WrongKind.ANOTHER_FILE, replacement.takeIf { another })
                    close()
                },
                Modifier.fillMaxWidth().padding(vertical = 16.dp), enabled = !another || replacement.isNotBlank(),
            )
        }
    }
}

@Composable
private fun Reason(title: String, text: String, selected: Boolean, onSelect: () -> Unit) = Row(
    Modifier.fillMaxWidth().selectable(selected, role = Role.RadioButton, onClick = onSelect).padding(horizontal = 24.dp, vertical = 10.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    RadioButton(selected, null)
    Spacer(Modifier.width(16.dp))
    Column(Modifier.weight(1f)) {
        Text(title, style = Type.rowTitle)
        Text(text, style = Type.rowDetail, color = LocalPalette.current.muted)
    }
}
