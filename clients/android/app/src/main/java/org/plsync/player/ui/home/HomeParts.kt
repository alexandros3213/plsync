package org.plsync.player.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.PlaylistInfo
import org.plsync.player.data.CoverRef
import org.plsync.player.playback.PlaySource
import org.plsync.player.playback.Starter
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.CoverShape
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.Placeholder
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.components.WholeWords
import org.plsync.player.ui.components.rememberCoverTones
import org.plsync.player.ui.components.rememberFlowingTones
import org.plsync.player.ui.components.songs
import org.plsync.player.ui.components.wash
import org.plsync.player.ui.player.OnWash
import org.plsync.player.ui.route
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** The playlists plsync finds for you, as wide cards in the colours of their covers. */
@Composable
fun DiscoverCards(playlists: List<PlaylistInfo>) = Column {
    PartHeader("Discover")
    LazyRow(
        contentPadding = PaddingValues(horizontal = PageMargin),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        items(playlists, key = { it.id }) { playlist ->
            DiscoverCard(playlist, Modifier.fillParentMaxWidth(if (playlists.size > 1) 0.86f else 1f))
        }
    }
}

@Composable
private fun DiscoverCard(playlist: PlaylistInfo, modifier: Modifier) {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val now by graph.player.now.collectAsStateWithLifecycle()
    val playing by graph.player.playing.collectAsStateWithLifecycle()
    val here = now?.from?.let { it.kind == PlaySource.Kind.PLAYLIST && it.id == playlist.id } == true
    val fetching by graph.starter.fetching.collectAsStateWithLifecycle()
    Row(
        modifier
            .clip(RoundedCornerShape(16.dp))
            .wash(rememberFlowingTones(rememberCoverTones(playlist.coverArt)))
            .clickable(role = Role.Button) { navigator.open(playlist.route) }
            .padding(14.dp),
        verticalAlignment = Alignment.Bottom,
    ) {
        Cover(playlist.coverArt, playlist.name, Modifier.size(124.dp).shadow(10.dp, CoverShape.Medium), CoverRef.Size.MEDIUM, CoverShape.Medium)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f).heightIn(min = 124.dp), Arrangement.SpaceBetween) {
            Column {
                Text(
                    playlist.name, style = Type.heading, autoSize = WholeWords(Type.heading),
                    color = Color.White, maxLines = 2, overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(3.dp))
                Text(songs(playlist.songCount.toInt()), style = Type.rowDetail, color = OnWash)
            }
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.BottomEnd) {
                RoundPlay(if (here && playing) AppIcons.Pause else AppIcons.Play, "Play ${playlist.name}", fetching?.id == playlist.id) {
                    if (here) graph.player.togglePlay() else graph.starter.playlist(playlist)
                }
            }
        }
    }
}

@Composable
private fun RoundPlay(icon: ImageVector, description: String, waiting: Boolean, onClick: () -> Unit) = Box(
    Modifier
        .size(48.dp)
        .clip(CircleShape)
        .background(Color.White)
        .clickable(role = Role.Button, onClick = onClick)
        .semantics { contentDescription = description },
    contentAlignment = Alignment.Center,
) {
    if (waiting) CircularProgressIndicator(Modifier.size(24.dp), Color.Black, strokeWidth = 2.5.dp)
    else Icon(icon, null, Modifier.size(28.dp), Color.Black)
}

/** One tap for "just play something". */
@Composable
fun ShuffleEverything() {
    val graph = LocalGraph.current
    val palette = LocalPalette.current
    val fetching by graph.starter.fetching.collectAsStateWithLifecycle()
    Row(
        Modifier
            .padding(start = PageMargin, end = PageMargin, top = 16.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(palette.raised)
            .clickable(role = Role.Button, onClick = graph.starter::everything)
            .heightIn(min = 64.dp)
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(28.dp), contentAlignment = Alignment.Center) {
            if (fetching == Starter.EVERYTHING) CircularProgressIndicator(Modifier.size(22.dp), palette.text, strokeWidth = 2.5.dp)
            else Icon(AppIcons.Shuffle, null, Modifier.size(26.dp))
        }
        Spacer(Modifier.width(16.dp))
        Column {
            Text("Shuffle everything", style = Type.rowTitle)
            Text("Songs from your whole library", style = Type.rowDetail, color = palette.muted)
        }
    }
}

/** While no server is connected. */
@Composable
fun DemoCard(onConnect: () -> Unit) = Column(
    Modifier
        .padding(horizontal = PageMargin, vertical = 8.dp)
        .fillMaxWidth()
        .clip(RoundedCornerShape(14.dp))
        .background(LocalPalette.current.raised)
        .padding(16.dp),
) {
    Text("This is a demo library", style = Type.rowTitle)
    Spacer(Modifier.height(4.dp))
    Text("Connect your own server to hear your music.", style = Type.rowDetail, color = LocalPalette.current.muted)
    Spacer(Modifier.height(14.dp))
    StrongButton("Connect", onConnect, icon = AppIcons.Server)
}

/** Grey shapes where the tiles and rows will be. */
@Composable
fun LoadingHome() = Column(
    Modifier.padding(horizontal = PageMargin, vertical = 6.dp).clearAndSetSemantics { contentDescription = "Loading" },
    Arrangement.spacedBy(8.dp),
) {
    repeat(3) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            repeat(2) { Placeholder(Modifier.weight(1f).height(56.dp), RoundedCornerShape(10.dp)) }
        }
    }
    Spacer(Modifier.height(18.dp))
    Placeholder(Modifier.fillMaxWidth().height(152.dp), RoundedCornerShape(16.dp))
    Spacer(Modifier.height(18.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        repeat(2) { Placeholder(Modifier.size(148.dp), CoverShape.Medium) }
    }
}
