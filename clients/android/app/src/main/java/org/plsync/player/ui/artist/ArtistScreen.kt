package org.plsync.player.ui.artist

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.ArtistPage
import org.plsync.player.data.CoverRef
import org.plsync.player.data.listed
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.ArtistRoute
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.CoverCard
import org.plsync.player.ui.components.CoverRow
import org.plsync.player.ui.components.CoverShape
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.PageBar
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.SavedCopyNote
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.components.Veil
import org.plsync.player.ui.components.albums
import org.plsync.player.ui.components.rememberCoverTones
import org.plsync.player.ui.route
import org.plsync.player.ui.songs.AboutLine
import org.plsync.player.ui.songs.CoverGlow
import org.plsync.player.ui.songs.rememberRowState
import org.plsync.player.ui.songs.songRows
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** An artist: picture, best known songs, albums, similar artists in your library, and a few words about them. */
@Composable
fun ArtistScreen(route: ArtistRoute) {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val shelf = remember(route.id) { graph.library.artist(route.id) }
    LaunchedEffect(shelf) { shelf.need() }
    val load by shelf.state.collectAsStateWithLifecycle()
    val page = load.data
    LaunchedEffect(page) { page?.let { graph.marks.need(it.topSongs) } }

    val picture = page?.artist?.coverArt ?: route.cover
    val tones = rememberCoverTones(picture)
    val list = rememberLazyListState()
    val rows = rememberRowState()
    val top = remember(page) { page?.topSongs.orEmpty().listed() }
    var allTop by rememberSaveable { mutableStateOf(false) }
    val from = remember(route) { PlaySource(PlaySource.Kind.ARTIST, route.id, route.name) }

    Box(Modifier.fillMaxSize()) {
        CoverGlow(list, tones)
        LazyColumn(Modifier.fillMaxSize(), list, contentPadding = PaddingValues(bottom = LocalBottomSpace.current)) {
            item("header") { ArtistHeader(route.name, picture, page) }
            if (load.error != null && page != null) item("saved") { SavedCopyNote() }
            if (page == null) {
                item("wait") { load.error?.let { ErrorPage(it, { shelf.refresh() }) } ?: LoadingRows() }
                return@LazyColumn
            }
            if (top.isNotEmpty()) {
                item("popular") {
                    PartHeader(
                        "Popular", action = if (top.size > TOP) (if (allTop) "Show less" else "Show all") else null,
                        onAction = { allTop = !allTop },
                    )
                }
                songRows(if (allTop) top else top.take(TOP), from, rows)
            }
            if (page.albums.isNotEmpty()) item("albums") {
                Column {
                    PartHeader("Albums")
                    CoverRow {
                        items(page.albums, key = { it.id }) { album ->
                            CoverCard(album.coverArt, album.name, album.year?.toString().orEmpty(), { navigator.open(album.route) }, Modifier.width(148.dp))
                        }
                    }
                }
            }
            if (page.similar.isNotEmpty()) item("similar") {
                Column {
                    PartHeader("Similar artists")
                    CoverRow {
                        items(page.similar, key = { it.id }) { artist ->
                            CoverCard(artist.coverArt, artist.name, "", { navigator.open(artist.route) }, Modifier.width(108.dp), CoverShape.Artist)
                        }
                    }
                }
            }
            page.bio?.takeIf { it.isNotBlank() }?.let { bio ->
                item("about") {
                    Column {
                        PartHeader("About")
                        Bio(bio)
                    }
                }
            }
        }
        val titleGone by remember { derivedStateOf { list.firstVisibleItemIndex > 0 || list.firstVisibleItemScrollOffset > 560 } }
        val solid = LocalPalette.current.page
        PageBar(route.name, navigator::back, titleGone, background = remember(tones, solid) { lerp(solid, tones.top, 0.55f) })
    }
}

/** So many of the best known songs are shown before "Show all". */
private const val TOP = 5

@Composable
private fun ArtistHeader(name: String, picture: String?, page: ArtistPage?) {
    val starter = LocalGraph.current.starter
    Column(
        Modifier.fillMaxWidth().statusBarsPadding().padding(start = PageMargin, end = PageMargin, top = 34.dp, bottom = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Cover(picture, name, Modifier.size(172.dp).shadow(16.dp, CoverShape.Artist), CoverRef.Size.MEDIUM, CoverShape.Artist)
        Spacer(Modifier.height(16.dp))
        Text(
            name, Modifier.semantics { heading() },
            style = Type.pageName, color = Color.White, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis,
        )
        Spacer(Modifier.height(4.dp))
        AboutLine(page?.let { albums(it.albums.size) }.orEmpty())
        Spacer(Modifier.height(16.dp))
        val ready = page != null && (page.albums.isNotEmpty() || page.topSongs.isNotEmpty())
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
            StrongButton("Play", { page?.let { starter.artist(it, shuffled = false) } }, Modifier.weight(1f), AppIcons.Play, ready)
            QuietButton(
                "Shuffle", { page?.let { starter.artist(it, shuffled = true) } }, Modifier.weight(1f), AppIcons.Shuffle, ready,
                background = Veil, content = Color.White,
            )
        }
    }
}

/** Four lines at first; a tap shows all of it. */
@Composable
private fun Bio(text: String) {
    var open by rememberSaveable { mutableStateOf(false) }
    // Without its paragraphs while it is short: an empty line would be one of the four.
    val short = remember(text) { text.replace(Regex("\\s*\\n\\s*"), " ") }
    Text(
        if (open) text else short,
        Modifier
            .fillMaxWidth()
            .clickable(onClickLabel = if (open) "Show less" else "Show all") { open = !open }
            .padding(horizontal = PageMargin, vertical = 8.dp),
        style = Type.body, color = LocalPalette.current.muted, maxLines = if (open) Int.MAX_VALUE else 4, overflow = TextOverflow.Ellipsis,
    )
}
