package org.plsync.player.ui.songs

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.AlbumInfo
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.AlbumRoute
import org.plsync.player.ui.ArtistRoute
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.QualityBadge
import org.plsync.player.ui.components.quality
import org.plsync.player.ui.player.OnWash
import org.plsync.player.ui.theme.Type

/** An album: its songs with their numbers, in the album's order. */
@Composable
fun AlbumScreen(route: AlbumRoute) {
    val graph = LocalGraph.current
    val shelf = remember(route.id) { graph.library.album(route.id) }
    LaunchedEffect(shelf) { shelf.need() }
    val loaded by shelf.state.collectAsStateWithLifecycle()
    var menu by remember { mutableStateOf(false) }

    val album = loaded.data
    val name = album?.name ?: route.name
    val from = remember(route.id, name) { PlaySource(PlaySource.Kind.ALBUM, route.id, name) }
    SongListPage(
        name, album?.coverArt ?: route.cover, from, album?.songs, loaded.error, { shelf.refresh() },
        numbered = true, onMenu = { menu = true },
    ) {
        ArtistLine(album?.artist ?: route.artist, album?.songs?.firstOrNull()?.artistId)
        if (album != null) AboutAlbum(album)
    }
    if (menu) ListMenu(name, album?.songs.orEmpty(), onDismiss = { menu = false })
}

@Composable
private fun ArtistLine(name: String, id: String?) {
    val navigator = LocalNavigator.current
    if (name.isEmpty()) return
    Text(
        name,
        Modifier
            .clip(RoundedCornerShape(6.dp))
            .then(if (id == null) Modifier else Modifier.clickable(role = Role.Button, onClickLabel = "Open the artist") { navigator.open(ArtistRoute(id, name)) })
            .padding(vertical = 4.dp),
        style = Type.rowTitle, color = Color.White, maxLines = 2, overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun AboutAlbum(album: AlbumInfo) {
    AboutLine(listOfNotNull(album.year?.takeIf { it > 0u }?.toString(), album.genre).joinToString(", "))
    AboutLength(album.songs.size, album.songs.sumOf { it.duration.toLong() })
    // one label for the album only if every song has that quality
    val first = album.songs.firstOrNull()
    if (first != null && album.songs.all { it.quality() == first.quality() }) {
        Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) { QualityBadge(first, color = OnWash) }
    }
}
