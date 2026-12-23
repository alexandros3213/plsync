package org.plsync.player.ui.songs

import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.SongMark
import org.plsync.core.Track
import org.plsync.player.data.ListedSong
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.SongRow
import org.plsync.player.ui.song.LocalSongSheets
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** What the rows of a list have to know. Looked up once for the whole list, not in every row. */
@Immutable
data class RowState(val currentSong: String?, val playing: Boolean, val marks: Map<String, SongMark>)

@Composable
fun rememberRowState(): RowState {
    val graph = LocalGraph.current
    val now by graph.player.now.collectAsStateWithLifecycle()
    val playing by graph.player.playing.collectAsStateWithLifecycle()
    val marks by graph.marks.all.collectAsStateWithLifecycle()
    val current = now?.song?.id
    return remember(current, playing, marks) { RowState(current, playing, marks) }
}

/**
 * The songs of a list. A tap plays the list from there, in the order it has on screen.
 *
 * @param numbered shows the number on the album instead of the cover
 */
fun LazyListScope.songRows(songs: List<ListedSong>, from: PlaySource, state: RowState, numbered: Boolean = false) =
    itemsIndexed(songs, key = { _, it -> it.key }, contentType = { _, _ -> "song" }) { i, listed ->
        ListedSongRow(songs, i, listed, from, state, numbered, Modifier.animateItem())
    }

@Composable
private fun ListedSongRow(
    all: List<ListedSong>, index: Int, listed: ListedSong, from: PlaySource, state: RowState, numbered: Boolean, modifier: Modifier,
) {
    val graph = LocalGraph.current
    val sheets = LocalSongSheets.current
    val song = listed.song
    val mark = state.marks[song.id]
    SongRow(
        song,
        onClick = { graph.player.playFrom(all.map { it.song }, index, from) },
        onMore = { sheets.menu(song, from, listed.place) },
        modifier = modifier,
        current = song.id == state.currentSong,
        playing = state.playing,
        mark = mark,
        onKeep = if (mark?.canKeep == true) ({ graph.edits.keep(song) }) else null,
        lead = { if (numbered) TrackNumber(song) else Cover(song.coverArt, song.album, Modifier.size(50.dp)) },
    )
}

@Composable
private fun TrackNumber(song: Track) = Text(
    song.track?.toString().orEmpty(), Modifier.width(26.dp),
    style = Type.rowDetail, color = LocalPalette.current.muted, textAlign = TextAlign.End, maxLines = 1,
)
