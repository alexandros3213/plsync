package org.plsync.player.ui.components

import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.plsync.player.data.CoverRef
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/**
 * A cover with its name below: playlists, albums and artists, in grids and in rows that scroll sideways.
 * The width comes from [modifier].
 *
 * @param playing its songs are in the player: the name gets the accent colour
 */
@Composable
fun CoverCard(
    cover: String?, name: String, detail: String, onClick: () -> Unit,
    modifier: Modifier = Modifier,
    shape: Shape = CoverShape.Medium, playing: Boolean = false, onLongClick: (() -> Unit)? = null,
) {
    val palette = LocalPalette.current
    val presses = remember { MutableInteractionSource() }
    val pressed by presses.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed) 0.96f else 1f, label = "press")
    val align = if (shape == CoverShape.Artist) TextAlign.Center else TextAlign.Start
    Column(
        modifier
            .combinedClickable(presses, null, role = Role.Button, onLongClick = onLongClick, onClick = onClick)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            },
    ) {
        Cover(cover, name, Modifier.fillMaxWidth().aspectRatio(1f), CoverRef.Size.MEDIUM, shape)
        Spacer(Modifier.height(8.dp))
        Text(
            name, Modifier.fillMaxWidth(), style = Type.rowTitle, color = if (playing) palette.accent else palette.text,
            textAlign = align, maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
        if (detail.isNotEmpty()) {
            Text(
                detail, Modifier.fillMaxWidth(), style = Type.rowDetail, color = palette.muted,
                textAlign = align, maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

/** The same as a line of a list. */
@Composable
fun CoverLine(
    cover: String?, name: String, detail: String, onClick: () -> Unit,
    modifier: Modifier = Modifier,
    shape: Shape = CoverShape.Small, playing: Boolean = false, onLongClick: (() -> Unit)? = null,
) {
    val palette = LocalPalette.current
    Row(
        modifier
            .fillMaxWidth()
            .combinedClickable(remember { MutableInteractionSource() }, ripple(), role = Role.Button, onLongClick = onLongClick, onClick = onClick)
            .heightIn(min = 72.dp)
            .padding(horizontal = PageMargin, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cover(cover, name, Modifier.size(58.dp), CoverRef.Size.SMALL, shape)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(
                name, style = Type.rowTitle, color = if (playing) palette.accent else palette.text,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            if (detail.isNotEmpty()) {
                Text(detail, style = Type.rowDetail, color = palette.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}
