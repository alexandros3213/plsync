package org.plsync.player.ui.song

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.plsync.core.CoreException
import org.plsync.core.SaveTargetInfo
import org.plsync.core.Track
import org.plsync.player.data.within
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.CoverShape
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.SearchField
import org.plsync.player.ui.components.SheetTitle
import org.plsync.player.ui.components.songs
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

private class Targets(val list: List<SaveTargetInfo>? = null, val error: String? = null)

/** With more playlists than this, a field to find one appears. */
private const val MANY = 12

/**
 * Every playlist there is, to add songs to one. The ones that already have the song say so; the ones that
 * can't take songs stand at the end and say why, so that nobody wonders where they are.
 */
@Composable
fun AddToPlaylistSheet(songs: List<Track>, onDismiss: () -> Unit) {
    val graph = LocalGraph.current
    val sheets = LocalSongSheets.current
    var attempt by remember { mutableIntStateOf(0) }
    var filter by remember { mutableStateOf("") }
    val targets by produceState(Targets(), songs, attempt) {
        value = Targets()
        value = try {
            Targets(graph.edits.targets(songs.first()).sortedBy { !it.canAdd })
        } catch (e: CoreException) {
            Targets(error = e.message ?: "The playlists didn't load.")
        }
    }
    AppSheet(onDismiss, scrolls = false) { close ->
        SheetTitle(if (songs.size == 1) "Add “${songs[0].title}” to" else "Add ${songs(songs.size)} to")
        val list = targets.list
        if (list != null && list.size > MANY) {
            SearchField(filter, { filter = it }, "Find a playlist", Modifier.padding(horizontal = 24.dp, vertical = 6.dp))
        }
        val shown = remember(list, filter) { list?.filter { filter.isBlank() || filter.trim().within(it.name) } }
        LazyColumn(Modifier.weight(1f, fill = false)) {
            if (filter.isBlank()) item("new") { NewPlaylistLine { sheets.newPlaylist(songs) } }
            when {
                targets.error != null -> item { ErrorPage(targets.error.orEmpty(), { attempt++ }) }
                shown == null -> item { LoadingRows(count = 5) }
                shown.isEmpty() -> item { NoMatch() }
                else -> items(shown, key = { it.playlistId }) { target ->
                    // a second copy of one song is hardly ever wanted; of a whole album it can't be told
                    val inThere = target.contains && songs.size == 1
                    TargetLine(target, inThere) {
                        graph.edits.add(songs, target)
                        close()
                    }
                }
            }
        }
    }
}

@Composable
private fun NewPlaylistLine(onClick: () -> Unit) {
    val palette = LocalPalette.current
    Row(
        Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onClick).padding(horizontal = 24.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(50.dp).clip(CoverShape.Small).background(palette.raised), Alignment.Center) { Icon(AppIcons.Add, null, Modifier.size(26.dp)) }
        Spacer(Modifier.width(14.dp))
        Text("New playlist", style = Type.rowTitle)
    }
}

@Composable
private fun TargetLine(target: SaveTargetInfo, inThere: Boolean, onClick: () -> Unit) {
    val palette = LocalPalette.current
    val open = target.canAdd && !inThere
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(open, role = Role.Button, onClickLabel = "Add it here", onClick = onClick)
            .heightIn(min = 64.dp)
            .padding(horizontal = 24.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cover(target.coverArt, target.name, Modifier.size(50.dp).alpha(if (target.canAdd) 1f else 0.45f))
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(
                target.name, style = Type.rowTitle, color = if (target.canAdd) palette.text else palette.muted,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            val detail = when {
                !target.canAdd -> target.note ?: "This playlist can't be changed from here."
                inThere -> "The song is already in it"
                else -> songs(target.songCount.toInt())
            }
            Text(detail, style = Type.rowDetail, color = palette.muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        if (inThere) Icon(AppIcons.CheckCircle, null, Modifier.padding(start = 10.dp).size(22.dp), palette.good)
    }
}

@Composable
private fun NoMatch() =
    Text("No playlist with that name.", Modifier.padding(24.dp), style = Type.body, color = LocalPalette.current.muted)
