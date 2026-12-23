package org.plsync.player.ui.library

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.text.Collator
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.albums
import org.plsync.player.ui.route

/** All artists from A to Z. */
@Composable
fun LibraryArtists() {
    val library = LocalGraph.current.library
    val navigator = LocalNavigator.current
    val shelf = library.artists
    LaunchedEffect(shelf) { shelf.need() }
    val load by shelf.state.collectAsStateWithLifecycle()
    val shown = remember(load.data) {
        load.data?.sortedWith(compareBy(Collator.getInstance()) { it.name })?.map { artist ->
            Shown(artist.id, artist.coverArt, artist.name, albums(artist.albumCount.toInt())) { navigator.open(artist.route) }
        }
    }
    LibraryGrid(
        load, shown, { shelf.refresh() }, round = true,
        sortRow = { SortRow("", onSort = null) },
        empty = { EmptyPage("No artists yet", "They come here with the songs your server gets.") },
    )
}
