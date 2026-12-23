package org.plsync.player.ui.songs

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.data.SongOrder
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.ChoiceSheet
import org.plsync.player.ui.components.EmptyPage

val LovedSongs = PlaySource(PlaySource.Kind.LOVED, "loved", "Loved songs")

/** What the plain order of the loved songs is called: the last heart is on top. */
fun SongOrder.labelForLoved(): String = if (this == SongOrder.LIST) "Recently loved" else label

/** All songs with a heart. */
@Composable
fun LovedScreen() {
    val graph = LocalGraph.current
    val shelf = graph.library.loved
    LaunchedEffect(shelf) { shelf.need() }
    val loaded by shelf.state.collectAsStateWithLifecycle()
    val orderSetting = remember { graph.settings.songOrder(LovedSongs.id) }
    val order by orderSetting.flow.collectAsStateWithLifecycle()
    var choosing by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }

    val songs = loaded.data
    SongListPage(
        LovedSongs.title, songs?.firstOrNull()?.coverArt, LovedSongs, songs, loaded.error, { shelf.refresh() },
        sorting = Sorting(order, order.labelForLoved()) { choosing = true },
        onMenu = { menu = true },
        empty = { NoLovedSongs() },
    ) { if (songs != null) AboutLength(songs.size, songs.sumOf { it.duration.toLong() }) }

    if (choosing) {
        ChoiceSheet("Sort by", SongOrder.entries, order, { it.labelForLoved() }, { orderSetting.value = it }, { choosing = false })
    }
    if (menu) ListMenu(LovedSongs.title, songs.orEmpty(), onDismiss = { menu = false })
}

@Composable
fun NoLovedSongs() = EmptyPage("No loved songs yet", "Tap the heart in the player, and the song waits for you here.")
