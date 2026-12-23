package org.plsync.player.ui.library

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.data.ListedSong
import org.plsync.player.data.SongOrder
import org.plsync.player.data.listed
import org.plsync.player.data.sortedFor
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.ChoiceSheet
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.SavedCopyNote
import org.plsync.player.ui.components.SortButton
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.songs.LovedSongs
import org.plsync.player.ui.songs.NoLovedSongs
import org.plsync.player.ui.songs.labelForLoved
import org.plsync.player.ui.songs.rememberRowState
import org.plsync.player.ui.songs.songRows

/** The loved songs right in the library, without opening a page for them. */
@Composable
fun LibraryLoved() {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val shelf = graph.library.loved
    LaunchedEffect(shelf) { shelf.need() }
    val load by shelf.state.collectAsStateWithLifecycle()
    val orderSetting = remember { graph.settings.songOrder(LovedSongs.id) }
    val order by orderSetting.flow.collectAsStateWithLifecycle()
    val songs = remember(load.data, order) { load.data?.listed()?.sortedFor(order) }
    var choosing by remember { mutableStateOf(false) }
    val list = rememberLazyListState()
    val rows = rememberRowState()
    LaunchedEffect(navigator) { navigator.toTop.collect { list.animateScrollToItem(0) } }

    LazyColumn(Modifier.fillMaxSize(), list, contentPadding = PaddingValues(bottom = LocalBottomSpace.current)) {
        if (load.error != null && songs != null) item("saved") { SavedCopyNote() }
        when {
            songs == null -> item("wait") { load.error?.let { ErrorPage(it, { shelf.refresh() }) } ?: LoadingRows(Modifier.padding(top = 12.dp)) }
            songs.isEmpty() -> item("empty") { NoLovedSongs() }
            else -> {
                item("play") {
                    Row(Modifier.fillMaxWidth().padding(start = PageMargin, end = PageMargin, top = 12.dp), Arrangement.spacedBy(12.dp)) {
                        StrongButton("Play", { graph.player.play(songs.map(ListedSong::song), 0, LovedSongs) }, Modifier.weight(1f), AppIcons.Play)
                        QuietButton("Shuffle", { graph.player.playShuffled(songs.map(ListedSong::song), LovedSongs) }, Modifier.weight(1f), AppIcons.Shuffle)
                    }
                }
                item("sort") { SortButton(order.labelForLoved(), { choosing = true }, Modifier.padding(start = PageMargin - 6.dp, top = 4.dp)) }
                songRows(songs, LovedSongs, rows)
            }
        }
    }
    if (choosing) {
        ChoiceSheet("Sort by", SongOrder.entries, order, { it.labelForLoved() }, { orderSetting.value = it }, { choosing = false })
    }
}
