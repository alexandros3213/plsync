package org.plsync.player.ui.soulseek

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.plsync.core.TopSharedInfo
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** The songs other people took from you most often. The bars all have the same scale. */
@Composable
fun MostShared(songs: List<TopSharedInfo>, modifier: Modifier = Modifier) {
    val most = songs.maxOfOrNull { it.times.toInt() } ?: return
    Column(modifier) {
        PartHeader("Most shared")
        songs.forEachIndexed { i, song -> SharedSong(i + 1, song, part = song.times.toFloat() / most) }
    }
}

@Composable
private fun SharedSong(rank: Int, song: TopSharedInfo, part: Float) {
    val palette = LocalPalette.current
    // plsync writes "Artist – Title"; a file it doesn't know has only its name
    val artist = song.name.substringBefore(" – ", "")
    val title = song.name.substringAfter(" – ")
    val times = song.times.toInt()
    Row(
        Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = PageMargin, vertical = 7.dp).semantics(mergeDescendants = true) {},
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("$rank", Modifier.widthIn(min = 32.dp), style = Type.heading, color = palette.muted)
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(title, style = Type.rowTitle, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (artist.isNotEmpty()) Text(artist, style = Type.rowDetail, color = palette.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                Spacer(Modifier.width(12.dp))
                Text(if (times == 1) "once" else "$times times", style = Type.rowDetail, color = palette.muted)
            }
            Spacer(
                Modifier.padding(top = 7.dp).fillMaxWidth().height(3.dp).drawBehind {
                    val round = CornerRadius(size.height / 2)
                    drawRoundRect(palette.raised, cornerRadius = round)
                    drawRoundRect(palette.text, size = Size(size.width * part, size.height), cornerRadius = round)
                },
            )
        }
    }
}
