package org.plsync.player.ui.search

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusManager
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.AlbumInfo
import org.plsync.core.ArtistInfo
import org.plsync.core.PlaylistInfo
import org.plsync.player.data.ListedSong
import org.plsync.player.data.listed
import org.plsync.player.data.within
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.ChoiceChips
import org.plsync.player.ui.components.CoverCard
import org.plsync.player.ui.components.CoverLine
import org.plsync.player.ui.components.CoverRow
import org.plsync.player.ui.components.CoverShape
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.albums
import org.plsync.player.ui.library.detail
import org.plsync.player.ui.route
import org.plsync.player.ui.songs.RowState
import org.plsync.player.ui.songs.rememberRowState
import org.plsync.player.ui.songs.songRows

private enum class Show(val label: String) {
    ALL("All"), SONGS("Songs"), ARTISTS("Artists"), ALBUMS("Albums"), PLAYLISTS("Playlists")
}

/** What the library has for [words]: the best of everything, or all of one kind. */
@Composable
fun SearchResults(words: String) {
    val graph = LocalGraph.current
    val load by graph.search.found.collectAsStateWithLifecycle()
    val allPlaylists by graph.library.playlists.state.collectAsStateWithLifecycle()
    var show by rememberSaveable { mutableStateOf(Show.ALL) }

    val hits = load.data
    val songs = remember(hits) { hits?.songs.orEmpty().listed() }
    // the server's search leaves playlists out
    val playlists = remember(allPlaylists.data, words) { allPlaylists.data.orEmpty().filter { words.within(it.name) } }
    LaunchedEffect(hits) { hits?.let { graph.marks.need(it.songs) } }

    // a search that led to music is worth remembering
    val now by graph.player.now.collectAsStateWithLifecycle()
    LaunchedEffect(now?.from) { if (now?.from == from(words)) graph.search.remember() }

    val list = rememberLazyListState()
    LaunchedEffect(words, show) { list.scrollToItem(0) }
    val rows = rememberRowState()
    val open = rememberOpener()

    Column(Modifier.fillMaxSize()) {
        ChoiceChips(Show.entries, show, { it.label }, { show = it })
        LazyColumn(
            Modifier.fillMaxSize().putsKeyboardAway(LocalFocusManager.current), list,
            contentPadding = PaddingValues(bottom = LocalBottomSpace.current),
        ) {
            when {
                load.error != null -> item("error") { ErrorPage(load.error.orEmpty(), graph.search::retry) }
                hits == null -> item("wait") { LoadingRows() }
                show == Show.SONGS -> orNothing(songs, words) { songRows(songs, from(words), rows) }
                show == Show.ARTISTS -> orNothing(hits.artists, words) { artistLines(hits.artists, open) }
                show == Show.ALBUMS -> orNothing(hits.albums, words) { albumLines(hits.albums, open) }
                show == Show.PLAYLISTS -> orNothing(playlists, words) { playlistLines(playlists, open) }
                hits.artists.isEmpty() && hits.albums.isEmpty() && songs.isEmpty() && playlists.isEmpty() -> nothing(words)
                else -> bestOfAll(hits.artists, hits.albums, songs, playlists, words, rows, open) { show = it }
            }
        }
    }
}

/** The first touch on the results puts the keyboard away. */
private fun Modifier.putsKeyboardAway(focus: FocusManager) = pointerInput(focus) {
    awaitEachGesture {
        awaitFirstDown(requireUnconsumed = false)
        focus.clearFocus()
    }
}

private fun from(words: String) = PlaySource(PlaySource.Kind.SEARCH, words, "“$words”")

private fun LazyListScope.bestOfAll(
    artists: List<ArtistInfo>, albums: List<AlbumInfo>, songs: List<ListedSong>, playlists: List<PlaylistInfo>,
    words: String, rows: RowState, open: Opener, onShow: (Show) -> Unit,
) {
    fun part(kind: Show, count: Int, shown: Int) = item(kind.name, "part") {
        PartHeader(kind.label, action = if (count > shown) "Show all" else null, onAction = { onShow(kind) })
    }
    if (artists.isNotEmpty()) {
        part(Show.ARTISTS, artists.size, 10)
        item("artist covers", "covers") {
            CoverRow {
                items(artists.take(10), key = { it.id }) { artist ->
                    CoverCard(artist.coverArt, artist.name, "", { open.artist(artist) }, Modifier.width(108.dp), CoverShape.Artist)
                }
            }
        }
    }
    if (songs.isNotEmpty()) {
        part(Show.SONGS, songs.size, SONGS)
        songRows(songs.take(SONGS), from(words), rows)
    }
    if (albums.isNotEmpty()) {
        part(Show.ALBUMS, albums.size, 10)
        item("album covers", "covers") {
            CoverRow {
                items(albums.take(10), key = { it.id }) { album ->
                    CoverCard(album.coverArt, album.name, album.artist, { open.album(album) }, Modifier.width(144.dp))
                }
            }
        }
    }
    if (playlists.isNotEmpty()) {
        part(Show.PLAYLISTS, playlists.size, 4)
        playlistLines(playlists.take(4), open)
    }
}

/** So many songs are shown before "Show all". */
private const val SONGS = 6

private fun LazyListScope.artistLines(artists: List<ArtistInfo>, open: Opener) = items(artists, { "artist ${it.id}" }, { "artist" }) {
    CoverLine(it.coverArt, it.name, albums(it.albumCount.toInt()), { open.artist(it) }, Modifier.animateItem(), CoverShape.Artist)
}

private fun LazyListScope.albumLines(albums: List<AlbumInfo>, open: Opener) = items(albums, { "album ${it.id}" }, { "album" }) {
    CoverLine(it.coverArt, it.name, it.artist, { open.album(it) }, Modifier.animateItem())
}

private fun LazyListScope.playlistLines(playlists: List<PlaylistInfo>, open: Opener) = items(playlists, { "playlist ${it.id}" }, { "playlist" }) {
    CoverLine(it.coverArt, it.name, it.detail(), { open.playlist(it) }, Modifier.animateItem())
}

private fun LazyListScope.orNothing(found: List<*>, words: String, content: LazyListScope.() -> Unit) =
    if (found.isEmpty()) nothing(words) else content()

private fun LazyListScope.nothing(words: String) = item("nothing") {
    EmptyPage("Nothing for “$words”", "It isn’t in your library. Check the spelling, or try a single word.")
}

/** Opens a result, puts the keyboard away and remembers the search. */
private class Opener(val artist: (ArtistInfo) -> Unit, val album: (AlbumInfo) -> Unit, val playlist: (PlaylistInfo) -> Unit)

@Composable
private fun rememberOpener(): Opener {
    val search = LocalGraph.current.search
    val navigator = LocalNavigator.current
    val focus = LocalFocusManager.current
    return remember(search, navigator, focus) {
        fun leave() {
            search.remember()
            focus.clearFocus()
        }
        Opener({ leave(); navigator.open(it.route) }, { leave(); navigator.open(it.route) }, { leave(); navigator.open(it.route) })
    }
}
