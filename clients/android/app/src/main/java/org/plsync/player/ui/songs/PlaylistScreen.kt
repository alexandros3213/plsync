package org.plsync.player.ui.songs

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.PlaylistInfo
import org.plsync.core.PlaylistKind
import org.plsync.player.data.SongOrder
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.PlaylistRoute
import org.plsync.player.ui.components.ChoiceSheet

/** A playlist: its songs with their covers, sorted the way you left it. */
@Composable
fun PlaylistScreen(route: PlaylistRoute) {
    val graph = LocalGraph.current
    val shelf = remember(route.id) { graph.library.playlist(route.id) }
    LaunchedEffect(shelf) { shelf.need() }
    val loaded by shelf.state.collectAsStateWithLifecycle()
    val orderSetting = remember(route.id) { graph.settings.songOrder(route.id) }
    val order by orderSetting.flow.collectAsStateWithLifecycle()
    var choosing by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }

    val playlist = loaded.data
    val name = playlist?.name ?: route.name
    val from = remember(route.id, name) { PlaySource(PlaySource.Kind.PLAYLIST, route.id, name) }
    SongListPage(
        name, playlist?.coverArt ?: route.cover, from, playlist?.songs, loaded.error, { shelf.refresh() },
        sorting = Sorting(order, order.label) { choosing = true },
        onMenu = { menu = true },
    ) { if (playlist != null) AboutPlaylist(playlist) }

    if (choosing) {
        ChoiceSheet("Sort by", SongOrder.entries, order, { it.label }, { orderSetting.value = it }, { choosing = false })
    }
    if (menu) ListMenu(name, playlist?.songs.orEmpty(), onDismiss = { menu = false })
}

@Composable
private fun AboutPlaylist(playlist: PlaylistInfo) {
    AboutLength(playlist.songs.size, playlist.songs.sumOf { it.duration.toLong() })
    when (playlist.kind) {
        PlaylistKind.DISCOVER -> AboutLine("New songs every week. Keep the ones you like.", maxLines = 2)
        PlaylistKind.SHARED -> playlist.owner?.let { AboutLine("Shared by $it") }
        PlaylistKind.OWN, PlaylistKind.KEPT, PlaylistKind.PLSYNC -> Unit
    }
}
