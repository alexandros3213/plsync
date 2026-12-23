package org.plsync.player.ui.songs

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.Track
import org.plsync.player.data.CoverRef
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.CoverShape
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.components.Veil
import org.plsync.player.ui.components.WholeWords
import org.plsync.player.ui.components.hoursAndMinutes
import org.plsync.player.ui.components.songs
import org.plsync.player.ui.player.OnWash
import org.plsync.player.ui.theme.Type

/** The top of a song list: cover, name, a few lines about it, "Play" and "Shuffle". It lies on the cover's colours. */
@Composable
fun SongListHeader(
    title: String, cover: String?, from: PlaySource, songs: List<Track>?, about: @Composable ColumnScope.() -> Unit,
) = Column(Modifier.statusBarsPadding().padding(start = PageMargin, end = PageMargin, top = 62.dp, bottom = 6.dp)) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Cover(cover, title, Modifier.size(140.dp).shadow(14.dp, CoverShape.Medium), CoverRef.Size.MEDIUM, CoverShape.Medium)
        Spacer(Modifier.width(18.dp))
        Column(Modifier.weight(1f)) {
            Text(
                title, Modifier.semantics { heading() },
                style = Type.pageName, autoSize = WholeWords(Type.pageName),
                color = Color.White, maxLines = 3, overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.height(6.dp))
            about()
        }
    }
    Spacer(Modifier.height(18.dp))
    PlayButtons(songs, from)
}

@Composable
private fun PlayButtons(songs: List<Track>?, from: PlaySource) {
    val player = LocalGraph.current.player
    val now by player.now.collectAsStateWithLifecycle()
    val playing by player.playing.collectAsStateWithLifecycle()
    val here = now?.from.let { it?.kind == from.kind && it.id == from.id }
    val ready = !songs.isNullOrEmpty()
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
        StrongButton(
            if (here && playing) "Pause" else "Play",
            { if (here) player.togglePlay() else player.play(songs.orEmpty(), 0, from) },
            Modifier.weight(1f), if (here && playing) AppIcons.Pause else AppIcons.Play, ready,
        )
        QuietButton(
            "Shuffle", { player.playShuffled(songs.orEmpty(), from) }, Modifier.weight(1f), AppIcons.Shuffle, ready,
            background = Veil, content = Color.White,
        )
    }
}

/** A line under the name. */
@Composable
fun AboutLine(text: String, modifier: Modifier = Modifier, maxLines: Int = 1) =
    Text(text, modifier, style = Type.rowDetail, color = OnWash, maxLines = maxLines, overflow = TextOverflow.Ellipsis)

/** "82 songs" and, below, "5 h 12 min". */
@Composable
fun AboutLength(count: Int, seconds: Long) {
    AboutLine(songs(count))
    if (seconds > 0) AboutLine(hoursAndMinutes(seconds))
}
