package org.plsync.player.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/**
 * A sheet from the bottom of the screen. [content] gets a function that slides it away; call that, then
 * [onDismiss] follows when it is gone.
 *
 * @param scrolls false when [content] has a list that scrolls by itself
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppSheet(onDismiss: () -> Unit, scrolls: Boolean = true, content: @Composable ColumnScope.(close: () -> Unit) -> Unit) {
    val palette = LocalPalette.current
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scope = rememberCoroutineScope()
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = state,
        shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
        containerColor = palette.bar,
        contentColor = palette.text,
        scrimColor = Color.Black.copy(alpha = 0.6f),
        dragHandle = {
            Box(Modifier.padding(top = 10.dp, bottom = 6.dp).size(36.dp, 4.dp).background(palette.faint, CircleShape))
        },
    ) {
        Column((if (scrolls) Modifier.verticalScroll(rememberScrollState()) else Modifier).navigationBarsPadding().padding(bottom = 8.dp)) {
            content { scope.launch { state.hide() }.invokeOnCompletion { onDismiss() } }
        }
    }
}

@Composable
fun SheetTitle(text: String, modifier: Modifier = Modifier) =
    Text(text, modifier.padding(start = 24.dp, end = 24.dp, top = 8.dp, bottom = 10.dp).semantics { heading() }, style = Type.heading)

/** One thing to do, in a sheet. [detail] says more about it, or why it can't be done now. */
@Composable
fun SheetAction(
    icon: ImageVector, text: String, onClick: () -> Unit,
    detail: String? = null, enabled: Boolean = true, tint: Color = LocalPalette.current.text,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(enabled, role = Role.Button, onClick = onClick)
            .heightIn(min = 52.dp)
            .padding(horizontal = 24.dp, vertical = 8.dp)
            .alpha(if (enabled) 1f else 0.55f),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, Modifier.size(24.dp), tint)
        Spacer(Modifier.width(18.dp))
        Column(Modifier.weight(1f)) {
            Text(text, style = Type.rowTitle, color = tint, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (detail != null) Text(detail, style = Type.rowDetail, color = LocalPalette.current.muted)
        }
    }
}

@Composable
fun SheetLine() {
    Spacer(Modifier.height(6.dp))
    Box(Modifier.fillMaxWidth().padding(horizontal = 24.dp).height(1.dp).background(LocalPalette.current.line))
    Spacer(Modifier.height(6.dp))
}
