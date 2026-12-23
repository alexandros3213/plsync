package org.plsync.player.ui.song

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import org.plsync.core.Track
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.InputField
import org.plsync.player.ui.components.SheetTitle
import org.plsync.player.ui.components.StrongButton

/** A name for a new playlist; [songs] go into it at once. */
@Composable
fun NewPlaylistSheet(songs: List<Track>, onDismiss: () -> Unit) {
    val edits = LocalGraph.current.edits
    val focus = remember { FocusRequester() }
    var name by rememberSaveable { mutableStateOf("") }
    LaunchedEffect(Unit) { focus.requestFocus() }
    AppSheet(onDismiss) { close ->
        val create = {
            if (name.isNotBlank()) {
                edits.createWith(songs, name.trim())
                close()
            }
        }
        SheetTitle("New playlist")
        Column(Modifier.imePadding().padding(horizontal = 24.dp)) {
            InputField(
                name, { name = it }, "Name", Modifier.fillMaxWidth().focusRequester(focus),
                keyboard = KeyboardOptions(KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
                actions = KeyboardActions(onDone = { create() }),
            )
            StrongButton(
                if (songs.isEmpty()) "Create" else "Create and add the song".takeIf { songs.size == 1 } ?: "Create and add the songs",
                create, Modifier.fillMaxWidth().padding(vertical = 16.dp), enabled = name.isNotBlank(),
            )
        }
    }
}
