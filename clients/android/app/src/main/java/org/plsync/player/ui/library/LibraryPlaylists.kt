package org.plsync.player.ui.library

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.text.Collator
import org.plsync.core.PlaylistInfo
import org.plsync.core.PlaylistKind
import org.plsync.player.data.PlaylistOrder
import org.plsync.player.data.Settings
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.ChoiceSheet
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.songs
import org.plsync.player.ui.route
import org.plsync.player.ui.song.LocalSongSheets
import org.plsync.player.ui.songs.ListMenu

@Composable
fun LibraryPlaylists() {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val sheets = LocalSongSheets.current
    val shelf = graph.library.playlists
    LaunchedEffect(shelf) { shelf.need() }
    val load by shelf.state.collectAsStateWithLifecycle()
    val order by graph.settings.playlistOrder.flow.collectAsStateWithLifecycle()
    val from = graph.player.now.collectAsStateWithLifecycle().value?.from
    var choosing by remember { mutableStateOf(false) }
    var menuOf by remember { mutableStateOf<PlaylistInfo?>(null) }

    val shown = remember(load.data, order, from) {
        load.data?.sortedFor(order, graph.settings)?.map { playlist ->
            Shown(
                playlist.id, playlist.coverArt, playlist.name, playlist.detail(),
                playing = from?.kind == PlaySource.Kind.PLAYLIST && from.id == playlist.id,
                onLongClick = { menuOf = playlist },
            ) { navigator.open(playlist.route) }
        }
    }
    LibraryGrid(
        load, shown, { shelf.refresh() },
        sortRow = { SortRow(order.label, { choosing = true }) },
        empty = { EmptyPage("No playlists yet", "Make the first one here, or add a song to a new one.", action = "New playlist", onAction = { sheets.newPlaylist() }) },
    )
    if (choosing) {
        ChoiceSheet("Sort by", PlaylistOrder.entries, order, { it.label }, { graph.settings.playlistOrder.value = it }, { choosing = false })
    }
    menuOf?.let { PlaylistMenu(it) { menuOf = null } }
}

/** The menu needs the songs, and the list of playlists comes without them. */
@Composable
private fun PlaylistMenu(playlist: PlaylistInfo, onDismiss: () -> Unit) {
    val library = LocalGraph.current.library
    val shelf = remember(playlist.id) { library.playlist(playlist.id) }
    LaunchedEffect(shelf) { shelf.need() }
    val load by shelf.state.collectAsStateWithLifecycle()
    ListMenu(playlist.name, load.data?.songs.orEmpty(), onDismiss)
}

fun PlaylistInfo.detail(): String =
    if (kind == PlaylistKind.DISCOVER) "Discover, ${songs(songCount.toInt())}" else songs(songCount.toInt())

internal fun List<PlaylistInfo>.sortedFor(order: PlaylistOrder, settings: Settings): List<PlaylistInfo> = when (order) {
    PlaylistOrder.PLAYED -> {
        val played = associate { it.id to settings.lastPlayed(it.id) }
        sortedWith(compareByDescending<PlaylistInfo> { played[it.id] }.thenByDescending { it.changed.orEmpty() })
    }
    PlaylistOrder.CHANGED -> sortedByDescending { it.changed.orEmpty() }
    PlaylistOrder.NAME -> sortedWith(compareBy(Collator.getInstance()) { it.name })
    PlaylistOrder.SIZE -> sortedByDescending { it.songCount }
}
