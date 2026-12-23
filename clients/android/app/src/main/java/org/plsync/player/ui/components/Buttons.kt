package org.plsync.player.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.animation.core.animateFloatAsState
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** An icon you can press. The finger gets 48 dp, whatever the icon's size. */
@Composable
fun IconButton(
    icon: ImageVector, description: String, onClick: () -> Unit,
    modifier: Modifier = Modifier, size: Dp = 24.dp, target: Dp = 48.dp,
    tint: Color = LocalContentColor.current, enabled: Boolean = true,
) {
    Box(
        modifier
            .size(target)
            .clip(CircleShape)
            .clickable(enabled = enabled, role = Role.Button, onClickLabel = description, onClick = onClick)
            .semantics { contentDescription = description }
            .alpha(if (enabled) 1f else 0.4f),
        contentAlignment = Alignment.Center,
    ) { Icon(icon, null, Modifier.size(size), tint) }
}

/** The white (or the palette's text-coloured) button for the one thing a page is about. */
@Composable
fun StrongButton(
    text: String, onClick: () -> Unit,
    modifier: Modifier = Modifier, icon: ImageVector? = null, enabled: Boolean = true,
) {
    val palette = LocalPalette.current
    Pill(text, onClick, modifier, icon, enabled, background = palette.text, content = palette.page)
}

/** Everything else. On a coloured page it is a light veil instead of the palette's grey: pass [background]. */
@Composable
fun QuietButton(
    text: String, onClick: () -> Unit,
    modifier: Modifier = Modifier, icon: ImageVector? = null, enabled: Boolean = true,
    background: Color = LocalPalette.current.raised,
    content: Color = LocalPalette.current.text,
) = Pill(text, onClick, modifier, icon, enabled, background, content)

/** For [QuietButton] on the colours of a cover. */
val Veil = Color.White.copy(alpha = 0.13f)

@Composable
private fun Pill(
    text: String, onClick: () -> Unit, modifier: Modifier, icon: ImageVector?, enabled: Boolean,
    background: Color, content: Color,
) {
    val presses = remember { MutableInteractionSource() }
    val pressed by presses.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed) 0.97f else 1f, label = "press")
    Row(
        modifier
            .scale(scale)
            .defaultMinSize(minHeight = 48.dp)
            .alpha(if (enabled) 1f else 0.45f)
            .clip(CircleShape)
            .background(background)
            .clickable(presses, ripple(color = content), enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 20.dp, vertical = 10.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(icon, null, Modifier.size(22.dp), content)
            Spacer(Modifier.width(8.dp))
        }
        Text(text, style = Type.button, color = content, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}
