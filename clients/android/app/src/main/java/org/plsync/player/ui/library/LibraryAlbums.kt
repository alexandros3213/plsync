package org.plsync.player.ui.library

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.text.Collator
import org.plsync.core.AlbumInfo
import org.plsync.player.data.AlbumOrder
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.ChoiceSheet
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.route

@Composable
fun LibraryAlbums() {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val order by graph.settings.albumOrder.flow.collectAsStateWithLifecycle()
    val shelf = graph.library.albums(order.sort)
    LaunchedEffect(shelf) { shelf.need() }
    val load by shelf.state.collectAsStateWithLifecycle()
    val from = graph.player.now.collectAsStateWithLifecycle().value?.from
    var choosing by remember { mutableStateOf(false) }

    val shown = remember(load.data, order, from) {
        load.data?.sortedFor(order)?.map { album ->
            Shown(
                album.id, album.coverArt, album.name, album.artist,
                playing = from?.kind == PlaySource.Kind.ALBUM && from.id == album.id,
            ) { navigator.open(album.route) }
        }
    }
    LibraryGrid(
        load, shown, { shelf.refresh() },
        sortRow = { SortRow(order.label, { choosing = true }) },
        empty = {
            if (order == AlbumOrder.PLAYED || order == AlbumOrder.OFTEN) EmptyPage("Nothing played yet", "Albums show up here once you have listened to them.")
            else EmptyPage("No albums yet", "They come here with the songs your server gets.")
        },
    )
    if (choosing) {
        ChoiceSheet("Sort by", AlbumOrder.entries, order, { it.label }, { graph.settings.albumOrder.value = it }, { choosing = false })
    }
}

private fun List<AlbumInfo>.sortedFor(order: AlbumOrder): List<AlbumInfo> =
    if (order == AlbumOrder.ARTIST) sortedWith(compareBy<AlbumInfo, String>(Collator.getInstance()) { it.artist }.thenBy { it.year ?: 0u }) else this
