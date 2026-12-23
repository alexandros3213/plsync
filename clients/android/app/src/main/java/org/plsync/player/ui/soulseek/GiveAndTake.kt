package org.plsync.player.ui.soulseek

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import org.plsync.core.StatsInfo
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** The picture: a cassette with what you took on one reel and what you gave back on the other. Below it, what that means. */
@Composable
fun GiveAndTake(stats: StatsInfo, modifier: Modifier = Modifier) = Column(modifier.padding(horizontal = PageMargin)) {
    Cassette(stats.downloaded.toLong(), stats.uploaded.toLong(), Modifier.align(Alignment.CenterHorizontally).widthIn(max = 420.dp).fillMaxWidth())
    Row(Modifier.align(Alignment.CenterHorizontally).widthIn(max = 420.dp).padding(horizontal = 20.dp, vertical = 10.dp)) {
        Amount(stats.downloaded.toLong(), "taken", Modifier.weight(1f))
        Amount(stats.uploaded.toLong(), "given back", Modifier.weight(1f))
    }
    Spacer(Modifier.height(10.dp))
    Text(verdictInWords(stats.verdict), style = Type.heading)
    Spacer(Modifier.height(4.dp))
    val context = LocalContext.current
    Text("${ratioInWords(stats)} ${peopleInWords(stats, context)}", style = Type.body, color = LocalPalette.current.muted)
}

/** Stands under its reel. */
@Composable
private fun Amount(songs: Long, what: String, modifier: Modifier) = Column(
    modifier.semantics(mergeDescendants = true) {}, horizontalAlignment = Alignment.CenterHorizontally,
) {
    Text(songs.grouped(), style = Type.heading)
    Text(what, style = Type.rowDetail, color = LocalPalette.current.muted, textAlign = TextAlign.Center)
}
