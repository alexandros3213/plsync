package org.plsync.player.ui.songs

import androidx.compose.runtime.Composable
import org.plsync.core.Track
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.SheetAction
import org.plsync.player.ui.components.SheetTitle
import org.plsync.player.ui.song.LocalSongSheets

/** What can be done with a whole playlist or album. */
@Composable
fun ListMenu(title: String, songs: List<Track>, onDismiss: () -> Unit) {
    val player = LocalGraph.current.player
    val sheets = LocalSongSheets.current
    AppSheet(onDismiss) { close ->
        SheetTitle(title)
        SheetAction(AppIcons.PlayNext, "Play next", { player.playNext(songs); close() }, enabled = songs.isNotEmpty())
        SheetAction(AppIcons.Queue, "Add to queue", { player.addToQueue(songs); close() }, enabled = songs.isNotEmpty())
        SheetAction(AppIcons.AddToPlaylist, "Add all songs to a playlist", { sheets.addToPlaylist(songs); close() }, enabled = songs.isNotEmpty())
    }
}
