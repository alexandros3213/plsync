package org.plsync.player.ui.player

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import org.plsync.core.Track
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** The bar above the tabs. Its cover and its background belong to [PlayerSheet], because they grow with it. */
@Composable
fun MiniPlayer(song: Track, place: MiniPlayerPlace, onOpen: () -> Unit, swipe: SkipSwipe, modifier: Modifier = Modifier) {
    val player = LocalGraph.current.player
    val position = rememberPlayPosition(player, everyMs = 500)
    val accent = LocalPalette.current.accent
    Box(modifier.fillMaxSize(), Alignment.BottomStart) {
        Row(
            Modifier
                .padding(start = place.start + MiniPlayerPlace.GAP, end = MiniPlayerPlace.GAP, bottom = place.bottom + MiniPlayerPlace.GAP)
                .fillMaxWidth()
                .height(MiniPlayerPlace.HEIGHT)
                .skipSwipe(swipe)
                .clickable(role = Role.Button, onClickLabel = "Open the player", onClick = onOpen)
                .drawBehind {
                    val high = 3.dp.toPx()
                    drawRect(Color.White.copy(alpha = 0.14f), Offset(0f, size.height - high), Size(size.width, high))
                    drawRect(accent, Offset(0f, size.height - high), Size(size.width * position.part, high))
                }
                .padding(end = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Spacer(Modifier.width(MiniPlayerPlace.COVER + 20.dp))
            Column(
                Modifier.weight(1f).graphicsLayer {
                    translationX = swipe.offset * size.width * 0.7f
                    alpha = 1f - abs(swipe.offset)
                },
            ) {
                Text(song.title, style = Type.rowTitle, color = Color.White, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(song.artist, style = Type.small, color = OnWash, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            PlayButton(player, 48.dp, 30.dp, circle = false)
            IconButton(AppIcons.Next, "Next song", player::next, size = 28.dp, tint = Color.White)
        }
    }
}
