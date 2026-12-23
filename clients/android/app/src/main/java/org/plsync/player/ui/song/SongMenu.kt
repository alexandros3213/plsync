package org.plsync.player.ui.song

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.Track
import org.plsync.player.data.placeOf
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.AlbumRoute
import org.plsync.player.ui.ArtistRoute
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.QualityBadge
import org.plsync.player.ui.components.SheetAction
import org.plsync.player.ui.components.SheetLine
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Everything that can be done with one song. */
@Composable
fun SongMenu(menu: SongSheet.Menu, onDismiss: () -> Unit) {
    val graph = LocalGraph.current
    val sheets = LocalSongSheets.current
    val navigator = LocalNavigator.current
    val song = menu.song
    val changes by graph.loved.changes.collectAsStateWithLifecycle()
    val marks by graph.marks.all.collectAsStateWithLifecycle()
    LaunchedEffect(song) { graph.marks.need(listOf(song)) }
    val loved = changes[song.id] ?: song.starred
    val hasPlsync = graph.session.client.collectAsStateWithLifecycle().value?.hasPlsync() == true

    AppSheet(onDismiss) { close ->
        SongLine(song)
        SheetLine()
        SheetAction(AppIcons.PlayNext, "Play next", { graph.player.playNext(listOf(song)); close() })
        SheetAction(AppIcons.Queue, "Add to queue", { graph.player.addToQueue(listOf(song)); close() })
        SheetAction(AppIcons.AddToPlaylist, "Add to playlist", { sheets.addToPlaylist(listOf(song)) })
        if (menu.from?.kind == PlaySource.Kind.PLAYLIST) RemoveAction(song, menu.from, menu.place, close)
        SheetAction(
            if (loved) AppIcons.HeartFilled else AppIcons.Heart, if (loved) "Remove from loved songs" else "Add to loved songs",
            { graph.loved.toggle(song); close() },
        )
        val mark = marks[song.id]
        if (mark?.canKeep == true) {
            SheetAction(AppIcons.CheckCircle, "Keep", { graph.edits.keep(song); close() }, detail = "It stays when the Discover list changes, and joins your library.")
        }
        SheetLine()
        song.artistId?.let { id -> SheetAction(AppIcons.Artist, "Go to the artist", { navigator.open(ArtistRoute(id, song.artist)); close() }) }
        song.albumId?.let { id ->
            SheetAction(AppIcons.Album, "Go to the album", { navigator.open(AlbumRoute(id, song.album, song.artist, song.coverArt)); close() })
        }
        if (hasPlsync) SheetAction(AppIcons.Report, "Wrong song", { sheets.wrongSong(song) }, detail = mark?.suspect)
        SheetAction(AppIcons.Info, "Details", { sheets.details(song) })
    }
}

/** The song this is about: the first line of its sheets. */
@Composable
fun SongLine(song: Track) = Row(Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
    Cover(song.coverArt, song.album, Modifier.size(56.dp))
    Spacer(Modifier.width(14.dp))
    Column(Modifier.weight(1f)) {
        Text(song.title, Modifier.semantics { heading() }, style = Type.rowTitle, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(song.artist, style = Type.rowDetail, color = LocalPalette.current.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
    Spacer(Modifier.width(10.dp))
    QualityBadge(song)
}

/**
 * "Remove from “Night drive”". From the player the song's place isn't known, and the playlist may have changed
 * since the queue began: then the playlist itself is asked.
 */
@Composable
private fun RemoveAction(song: Track, from: PlaySource, place: Int?, close: () -> Unit) {
    val graph = LocalGraph.current
    val shelf = remember(from.id) { graph.library.playlist(from.id) }
    LaunchedEffect(shelf) { shelf.need() }
    val playlist = shelf.state.collectAsStateWithLifecycle().value.data ?: return
    val at = place?.takeIf { playlist.songs.getOrNull(it)?.id == song.id } ?: playlist.placeOf(song) ?: return
    SheetAction(
        AppIcons.RemoveFromPlaylist, "Remove from “${playlist.name}”",
        { graph.edits.remove(playlist.id, playlist.name, song, at); close() },
        detail = playlist.editNote.takeUnless { playlist.canEdit }, enabled = playlist.canEdit,
    )
}
