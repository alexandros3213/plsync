package org.plsync.player.ui.home

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlin.time.Duration.Companion.hours
import org.plsync.core.AlbumInfo
import org.plsync.core.AlbumSort
import org.plsync.core.PlaylistKind
import org.plsync.player.data.AlbumOrder
import org.plsync.player.data.LibraryPart
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.Navigator
import org.plsync.player.ui.SettingsRoute
import org.plsync.player.ui.Tab
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.CoverCard
import org.plsync.player.ui.components.CoverRow
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.SavedCopyNote
import org.plsync.player.ui.components.TabHeader
import org.plsync.player.ui.components.clearStatusBar
import org.plsync.player.ui.route

/** The first page: what you listened to lately, this week's Discover, what is new in the library. */
@Composable
fun HomeScreen() {
    val graph = LocalGraph.current
    val library = graph.library
    val navigator = LocalNavigator.current
    LaunchedEffect(library) {
        library.playlists.need()
        library.loved.need()
        listOf(AlbumSort.NEWEST, AlbumSort.RECENT, AlbumSort.FREQUENT).forEach { library.albums(it).need() }
        library.albums(AlbumSort.RANDOM).need(maxAge = 12.hours)
    }
    val playlists by library.playlists.state.collectAsStateWithLifecycle()
    val newest by library.albums(AlbumSort.NEWEST).state.collectAsStateWithLifecycle()
    val recent by library.albums(AlbumSort.RECENT).state.collectAsStateWithLifecycle()
    val frequent by library.albums(AlbumSort.FREQUENT).state.collectAsStateWithLifecycle()
    val random by library.albums(AlbumSort.RANDOM).state.collectAsStateWithLifecycle()
    val loved by library.loved.state.collectAsStateWithLifecycle()
    val now by graph.player.now.collectAsStateWithLifecycle()
    val client by graph.session.client.collectAsStateWithLifecycle()

    val discover = remember(playlists.data) { playlists.data.orEmpty().filter { it.kind == PlaylistKind.DISCOVER && it.songCount > 0u } }
    val tiles = remember(playlists.data, recent.data, loved.data, now?.from) {
        homeTiles(playlists.data.orEmpty(), recent.data.orEmpty(), loved.data.orEmpty().isNotEmpty(), graph.settings, navigator)
    }
    val nothingYet = playlists.data == null && newest.data == null
    val error = playlists.error ?: newest.error

    val list = rememberLazyListState()
    LaunchedEffect(navigator) { navigator.toTop.collect { list.animateScrollToItem(0) } }
    LazyColumn(Modifier.fillMaxSize().clearStatusBar(), list, contentPadding = PaddingValues(bottom = LocalBottomSpace.current)) {
        item("title") {
            TabHeader("Home") { IconButton(AppIcons.Settings, "Settings", { navigator.open(SettingsRoute) }) }
        }
        when {
            nothingYet && error != null -> item("error") { ErrorPage(error, library::refresh) }
            nothingYet -> item("wait") { LoadingHome() }
            else -> {
                if (error != null) item("saved") { SavedCopyNote() }
                if (client?.isDemo() == true) item("demo") { DemoCard { navigator.open(SettingsRoute) } }
                if (tiles.isNotEmpty()) item("tiles") { HomeTiles(tiles, now?.from) }
                if (newest.data.orEmpty().isEmpty() && playlists.data.orEmpty().isEmpty()) {
                    item("empty") { EmptyPage("Your library is empty", "Songs you get from Soulseek and playlists you add will show up here.") }
                } else {
                    item("everything") { ShuffleEverything() }
                }
                if (discover.isNotEmpty()) item("discover") { DiscoverCards(discover) }
                albumRow("Recently added", newest.data, 148.dp, navigator) {
                    graph.settings.albumOrder.value = AlbumOrder.ADDED
                    graph.settings.libraryPart.value = LibraryPart.ALBUMS
                    navigator.select(Tab.LIBRARY)
                }
                albumRow("Most played", frequent.data, 124.dp, navigator)
                albumRow("Hear it again", random.data, 124.dp, navigator)
            }
        }
    }
}

private fun LazyListScope.albumRow(
    title: String, albums: List<AlbumInfo>?, width: Dp, navigator: Navigator, onShowAll: (() -> Unit)? = null,
) {
    if (albums.isNullOrEmpty()) return
    item(title, "albums") {
        Column {
            PartHeader(title, action = if (onShowAll != null) "Show all" else null, onAction = { onShowAll?.invoke() })
            CoverRow {
                items(albums.take(IN_A_ROW), key = { it.id }) { album ->
                    CoverCard(album.coverArt, album.name, album.artist, { navigator.open(album.route) }, Modifier.width(width))
                }
            }
            Spacer(Modifier.height(4.dp))
        }
    }
}

private const val IN_A_ROW = 20
