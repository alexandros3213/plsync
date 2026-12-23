package org.plsync.player.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** A field to type one line into. The label moves up when there is text. */
@Composable
fun InputField(
    text: String, onChange: (String) -> Unit, label: String, modifier: Modifier = Modifier,
    hint: String? = null, error: Boolean = false, enabled: Boolean = true,
    keyboard: KeyboardOptions = KeyboardOptions.Default, actions: KeyboardActions = KeyboardActions.Default,
    transformation: VisualTransformation = VisualTransformation.None,
    trailing: (@Composable () -> Unit)? = null,
) {
    val palette = LocalPalette.current
    OutlinedTextField(
        text, onChange, modifier, enabled,
        textStyle = Type.material.bodyLarge,
        label = { Text(label) },
        placeholder = hint?.let { { Text(it, color = palette.faint) } },
        trailingIcon = trailing,
        isError = error,
        visualTransformation = transformation,
        keyboardOptions = keyboard, keyboardActions = actions,
        singleLine = true,
        shape = RoundedCornerShape(12.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor = palette.text, unfocusedBorderColor = palette.faint.copy(alpha = 0.7f),
            focusedLabelColor = palette.text, unfocusedLabelColor = palette.muted, cursorColor = palette.accent,
        ),
    )
}

/** The field with the magnifying glass. */
@Composable
fun SearchField(text: String, onChange: (String) -> Unit, hint: String, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    val focus = LocalFocusManager.current
    Row(
        modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(palette.raised).heightIn(min = 50.dp).padding(start = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(AppIcons.Search, null, Modifier.size(22.dp), palette.muted)
        Spacer(Modifier.width(10.dp))
        BasicTextField(
            text, onChange, Modifier.weight(1f).semantics { contentDescription = hint },
            textStyle = Type.rowTitle.copy(color = palette.text),
            singleLine = true,
            cursorBrush = SolidColor(palette.accent),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
            decorationBox = { field ->
                Box(contentAlignment = Alignment.CenterStart) {
                    if (text.isEmpty()) Text(hint, style = Type.rowTitle.copy(fontWeight = Type.body.fontWeight), color = palette.muted, maxLines = 1)
                    field()
                }
            },
        )
        if (text.isNotEmpty()) IconButton(AppIcons.Close, "Clear", { onChange("") }, tint = palette.muted, size = 22.dp) else Spacer(Modifier.width(14.dp))
    }
}
