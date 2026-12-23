package org.plsync.player.ui.library

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.data.LibraryPart
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.SettingsRoute
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.ChoiceChips
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.SortButton
import org.plsync.player.ui.components.TabHeader
import org.plsync.player.ui.song.LocalSongSheets

/** Everything you have: playlists, albums, artists and loved songs, one at a time. */
@Composable
fun LibraryScreen() {
    val shown = LocalGraph.current.settings.libraryPart
    val part by shown.flow.collectAsStateWithLifecycle()
    val navigator = LocalNavigator.current
    val sheets = LocalSongSheets.current
    Column(Modifier.fillMaxSize()) {
        TabHeader("Library") {
            IconButton(AppIcons.Add, "New playlist", { sheets.newPlaylist() }, size = 28.dp)
            IconButton(AppIcons.Settings, "Settings", { navigator.open(SettingsRoute) })
        }
        ChoiceChips(LibraryPart.entries, part, { it.label }, { shown.value = it })
        // each part keeps its place in the list while you look at another one
        rememberSaveableStateHolder().SaveableStateProvider(part) {
            when (part) {
                LibraryPart.PLAYLISTS -> LibraryPlaylists()
                LibraryPart.ALBUMS -> LibraryAlbums()
                LibraryPart.ARTISTS -> LibraryArtists()
                LibraryPart.LOVED -> LibraryLoved()
            }
        }
    }
}

/** The line above a list: how it is sorted, and grid or list. */
@Composable
internal fun SortRow(label: String, onSort: (() -> Unit)?, modifier: Modifier = Modifier) {
    val grid = LocalGraph.current.settings.grid
    val isGrid by grid.flow.collectAsStateWithLifecycle()
    Row(modifier.fillMaxWidth().padding(start = PageMargin - 6.dp, end = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        if (onSort != null) SortButton(label, onSort)
        Spacer(Modifier.weight(1f))
        IconButton(
            if (isGrid) AppIcons.List else AppIcons.Grid, if (isGrid) "Show as a list" else "Show as a grid", { grid.value = !isGrid },
        )
    }
}
