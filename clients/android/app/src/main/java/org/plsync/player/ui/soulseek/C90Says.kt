package org.plsync.player.ui.soulseek

import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.unit.dp
import org.plsync.core.StatsInfo
import org.plsync.player.ui.components.Mascot
import org.plsync.player.ui.components.Mood
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** C-90 and what it has to say about how you share, in a speech bubble. */
@Composable
fun C90Says(stats: StatsInfo, modifier: Modifier = Modifier) {
    val text = stats.mascotText ?: return
    val bubble = LocalPalette.current.raised
    Row(modifier.fillMaxWidth().padding(start = PageMargin - 6.dp, end = PageMargin, top = 20.dp), verticalAlignment = Alignment.CenterVertically) {
        Mascot(Mood.of(stats.mascotMood ?: stats.verdict), size = 96.dp)
        Text(
            text,
            Modifier
                .weight(1f, fill = false)
                .padding(start = 14.dp)
                .drawBehind {
                    val tip = 10.dp.toPx()
                    val middle = size.height / 2
                    drawRoundRect(bubble, cornerRadius = CornerRadius(16.dp.toPx()))
                    drawPath(Path().apply { moveTo(-tip, middle); lineTo(1f, middle - tip * 0.8f); lineTo(1f, middle + tip * 0.8f); close() }, bubble)
                }
                .padding(horizontal = 16.dp, vertical = 12.dp),
            style = Type.body,
        )
    }
}
