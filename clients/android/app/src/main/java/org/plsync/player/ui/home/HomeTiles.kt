package org.plsync.player.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.plsync.core.AlbumInfo
import org.plsync.core.PlaylistInfo
import org.plsync.core.PlaylistKind
import org.plsync.player.data.Settings
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LovedRoute
import org.plsync.player.ui.Navigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.WholeWords
import org.plsync.player.ui.route
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** A small card on Home. [source] says what it is, to light up while something from it plays. */
class HomeTile(val source: PlaySource, val cover: String?, val onClick: () -> Unit)

/**
 * The way back to what you played on this phone, the latest first. A new phone hasn't played anything: then
 * the albums you heard elsewhere and the playlists that changed last take their place.
 */
fun homeTiles(
    playlists: List<PlaylistInfo>, recentAlbums: List<AlbumInfo>, hasLoved: Boolean, settings: Settings, navigator: Navigator,
): List<HomeTile> {
    fun tile(it: PlaylistInfo) = HomeTile(PlaySource(PlaySource.Kind.PLAYLIST, it.id, it.name), it.coverArt) { navigator.open(it.route) }
    fun tile(it: AlbumInfo) = HomeTile(PlaySource(PlaySource.Kind.ALBUM, it.id, it.name), it.coverArt) { navigator.open(it.route) }

    val all = playlists.map(::tile) + recentAlbums.map(::tile)
    val played = all.map { it to settings.lastPlayed(it.source.id) }.filter { it.second > 0 }.sortedByDescending { it.second }.map { it.first }
    val others = playlists.filter { it.kind == PlaylistKind.OWN && it.songCount > 0u }.sortedByDescending { it.changed.orEmpty() }.take(3).map(::tile) +
        recentAlbums.take(TILES).map(::tile)
    val loved = if (hasLoved) listOf(HomeTile(PlaySource(PlaySource.Kind.LOVED, "", "Loved songs"), null) { navigator.open(LovedRoute) }) else emptyList()

    val tiles = (loved + played + others).distinctBy { it.source.kind to it.source.id }.take(TILES)
    return tiles.take(tiles.size / 2 * 2) // no gap in the last row
}

private const val TILES = 6

@Composable
fun HomeTiles(tiles: List<HomeTile>, playing: PlaySource?) =
    BoxWithConstraints(Modifier.fillMaxWidth().padding(horizontal = PageMargin, vertical = 6.dp)) {
        val columns = if (maxWidth >= 560.dp) 3 else 2
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            for (row in tiles.chunked(columns)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (tile in row) Tile(tile, playing?.kind == tile.source.kind && playing.id == tile.source.id, Modifier.weight(1f))
                    repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }

@Composable
private fun Tile(tile: HomeTile, playing: Boolean, modifier: Modifier) {
    val palette = LocalPalette.current
    Row(
        modifier
            .clip(RoundedCornerShape(10.dp))
            .background(palette.raised)
            .clickable(role = Role.Button, onClick = tile.onClick)
            .heightIn(min = 56.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (tile.source.kind == PlaySource.Kind.LOVED) {
            Box(Modifier.size(56.dp).background(palette.accent.copy(alpha = 0.16f)), contentAlignment = Alignment.Center) {
                Icon(AppIcons.HeartFilled, null, Modifier.size(26.dp), palette.accent)
            }
        } else {
            Cover(tile.cover, tile.source.title, Modifier.size(56.dp), shape = RectangleShape)
        }
        Text(
            tile.source.title, Modifier.weight(1f).padding(start = 9.dp, top = 6.dp, end = 5.dp, bottom = 6.dp),
            style = Type.chip, autoSize = WholeWords(Type.chip),
            color = if (playing) palette.accent else palette.text, maxLines = 2, overflow = TextOverflow.Ellipsis,
        )
    }
}
