package org.plsync.player.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.collectLatest
import org.plsync.player.data.Messages
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Shows what the app has to say, one sentence at a time. The newest one wins. */
@Composable
fun MessageHost(messages: Messages, modifier: Modifier = Modifier) {
    val host = remember { SnackbarHostState() }
    LaunchedEffect(messages) {
        messages.all.collectLatest { message ->
            val length = if (message.action == null && message.text.length < 60) SnackbarDuration.Short else SnackbarDuration.Long
            if (host.showSnackbar(message.text, message.action, duration = length) == SnackbarResult.ActionPerformed) message.onAction()
        }
    }
    SnackbarHost(host, modifier) { shown ->
        val palette = LocalPalette.current
        Row(
            Modifier
                .padding(horizontal = 8.dp, vertical = 6.dp)
                .widthIn(max = 560.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(palette.text)
                .heightIn(min = 48.dp)
                .padding(start = 16.dp, end = if (shown.visuals.actionLabel == null) 16.dp else 4.dp)
                .semantics { liveRegion = LiveRegionMode.Polite },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(shown.visuals.message, Modifier.weight(1f, fill = false).padding(vertical = 10.dp), style = Type.chip, color = palette.page)
            shown.visuals.actionLabel?.let { label ->
                Box(
                    Modifier
                        .padding(start = 8.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .clickable(role = Role.Button, onClick = shown::performAction)
                        .defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                        .padding(horizontal = 12.dp),
                    contentAlignment = Alignment.Center,
                ) { Text(label, style = Type.button, color = palette.page) }
            }
        }
    }
}
