package org.plsync.player.ui.songs

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import org.plsync.core.Track
import org.plsync.player.data.ListedSong
import org.plsync.player.data.SongOrder
import org.plsync.player.data.listed
import org.plsync.player.data.matching
import org.plsync.player.data.sortedFor
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.PageBar
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.SavedCopyNote
import org.plsync.player.ui.components.SortButton
import org.plsync.player.ui.components.rememberCoverTones
import org.plsync.player.ui.components.rememberFlowingTones
import org.plsync.player.ui.components.washFadingInto
import org.plsync.player.ui.theme.CoverTones
import org.plsync.player.ui.theme.LocalPalette

/** The order a list is in, what that is called, and what opens the choice of others. */
class Sorting(val order: SongOrder, val label: String, val onChange: () -> Unit)

/**
 * A page that is a list of songs: a playlist, an album, the loved songs. On top its cover and name in the
 * cover's colours, then "Play" and "Shuffle", then the songs. The magnifying glass filters the list.
 *
 * @param songs null while they load for the first time
 * @param error why they didn't load; if there are songs, they are the saved copy
 * @param about the lines under the name
 * @param sorting null for lists that only have one order (albums)
 * @param onMenu what the three dots on top open
 */
@Composable
fun SongListPage(
    title: String, cover: String?, from: PlaySource,
    songs: List<Track>?, error: String?, onRetry: () -> Unit,
    sorting: Sorting? = null, numbered: Boolean = false, onMenu: (() -> Unit)? = null,
    empty: @Composable () -> Unit = { EmptyPage("No songs in here yet", "Hold a song in any list and choose “Add to playlist”.") },
    about: @Composable ColumnScope.() -> Unit,
) {
    val marks = LocalGraph.current.marks
    LaunchedEffect(songs) { songs?.let(marks::need) }
    val order = sorting?.order ?: SongOrder.LIST
    val sorted = remember(songs, order) { songs?.listed()?.sortedFor(order) }
    var filter by rememberSaveable { mutableStateOf<String?>(null) }
    val list = rememberLazyListState()

    val typed = filter
    if (typed != null && sorted != null) {
        FilteredSongs(sorted, typed, title, from, numbered, onType = { filter = it }, onClose = { filter = null })
        return
    }

    val rows = rememberRowState()
    val tones = rememberCoverTones(cover)
    val page = LocalPalette.current.page
    Box(Modifier.fillMaxSize()) {
        CoverGlow(list, tones)
        LazyColumn(Modifier.fillMaxSize(), list, contentPadding = PaddingValues(bottom = LocalBottomSpace.current)) {
            item("header", "header") {
                SongListHeader(title, cover, from, remember(sorted) { sorted?.map(ListedSong::song) }, about)
            }
            if (error != null && songs != null) item("saved", "note") { SavedCopyNote() }
            when {
                sorted == null -> item("wait", "wait") { if (error != null) ErrorPage(error, onRetry) else LoadingRows() }
                sorted.isEmpty() -> item("empty", "empty") { empty() }
                else -> {
                    if (sorting != null) item("sort", "sort") {
                        SortButton(sorting.label, sorting.onChange, Modifier.padding(start = PageMargin - 6.dp, top = 4.dp))
                    }
                    songRows(sorted, from, rows, numbered)
                }
            }
        }
        val titleGone by remember { derivedStateOf { list.firstVisibleItemIndex > 0 || list.firstVisibleItemScrollOffset > 480 } }
        PageBar(
            title, LocalNavigator.current::back, titleGone, background = remember(tones, page) { lerp(page, tones.top, 0.55f) },
        ) {
            if (!songs.isNullOrEmpty()) IconButton(AppIcons.Search, "Find a song in this list", { filter = "" })
            if (onMenu != null) IconButton(AppIcons.More, "More about $title", onMenu)
        }
    }
}

/** Only the songs that match what was typed. */
@Composable
private fun FilteredSongs(
    songs: List<ListedSong>, filter: String, title: String, from: PlaySource, numbered: Boolean,
    onType: (String) -> Unit, onClose: () -> Unit,
) = Column(Modifier.fillMaxSize().imePadding()) {
    FilterBar(filter, "Find in “$title”", onType, onClose)
    val matching = remember(songs, filter) { songs.matching(filter) }
    val rows = rememberRowState()
    LazyColumn(contentPadding = PaddingValues(top = 6.dp, bottom = LocalBottomSpace.current)) {
        if (matching.isEmpty()) item { EmptyPage("Nothing matches", "Try part of the title, the artist or the album.") }
        songRows(matching, from, rows, numbered)
    }
}

/** The colours of the cover behind the top of the page. They scroll away with it. */
@Composable
fun CoverGlow(list: LazyListState, tones: CoverTones) {
    val height = 480.dp
    val pixels = with(LocalDensity.current) { height.toPx() }
    Box(
        Modifier
            .fillMaxWidth()
            .height(height)
            .graphicsLayer {
                translationY = if (list.firstVisibleItemIndex > 0) -pixels else -list.firstVisibleItemScrollOffset.toFloat()
                clip = true
            }
            .washFadingInto(LocalPalette.current.page, rememberFlowingTones(tones)),
    )
}
