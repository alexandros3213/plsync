package org.plsync.player.ui.songs

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.activity.compose.BackHandler
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** How high the bar is without the clock and battery above it. */
val FilterBarHeight = 60.dp

/** A text field in the place of the page's bar: the list below shows only what matches. */
@Composable
fun FilterBar(text: String, hint: String, onChange: (String) -> Unit, onClose: () -> Unit) {
    val palette = LocalPalette.current
    val focus = remember { FocusRequester() }
    val keyboard = LocalFocusManager.current
    LaunchedEffect(Unit) { focus.requestFocus() }
    BackHandler(onBack = onClose)
    Row(
        Modifier
            .fillMaxWidth()
            .background(palette.bar)
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top))
            .heightIn(min = FilterBarHeight)
            .padding(horizontal = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconButton(AppIcons.Back, "Show the whole list", onClose)
        BasicTextField(
            text, onChange,
            Modifier.weight(1f).padding(horizontal = 6.dp).focusRequester(focus).semantics { contentDescription = hint },
            textStyle = Type.rowTitle.copy(color = palette.text),
            singleLine = true,
            cursorBrush = SolidColor(palette.accent),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { keyboard.clearFocus() }),
            decorationBox = { field ->
                Box(contentAlignment = Alignment.CenterStart) {
                    if (text.isEmpty()) Text(hint, style = Type.rowTitle, color = palette.faint, maxLines = 1)
                    field()
                }
            },
        )
        if (text.isNotEmpty()) IconButton(AppIcons.Close, "Clear", { onChange("") })
    }
}
