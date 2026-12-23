package org.plsync.player.ui.components

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.layout
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.offset
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** The heading of a part of a page, with "Show all" or the like on the right. */
@Composable
fun PartHeader(title: String, modifier: Modifier = Modifier, action: String? = null, onAction: () -> Unit = {}) = Row(
    modifier.fillMaxWidth().padding(start = PageMargin, end = 8.dp, top = 22.dp, bottom = 4.dp).defaultMinSize(minHeight = 44.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    PixelHeading(title, Modifier.weight(1f))
    if (action != null) {
        Box(
            Modifier
                .clip(CircleShape)
                .clickable(role = Role.Button, onClick = onAction)
                .defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                .padding(horizontal = 10.dp),
            contentAlignment = Alignment.Center,
        ) { Text(action, style = Type.chip, color = LocalPalette.current.muted) }
    }
}

/** Lets a line of a list reach the edges of the screen, although the list keeps [margin] free on both sides. */
fun Modifier.reachEdges(margin: Dp): Modifier = layout { measurable, constraints ->
    val extra = (margin * 2).roundToPx()
    val line = measurable.measure(constraints.offset(horizontal = extra))
    layout(line.width - extra, line.height) { line.place(-extra / 2, 0) }
}

/** Covers side by side that scroll sideways, from one edge of the screen to the other. */
@Composable
fun CoverRow(modifier: Modifier = Modifier, content: LazyListScope.() -> Unit) = LazyRow(
    modifier.fillMaxWidth(),
    contentPadding = PaddingValues(horizontal = PageMargin),
    horizontalArrangement = Arrangement.spacedBy(14.dp),
    content = content,
)
