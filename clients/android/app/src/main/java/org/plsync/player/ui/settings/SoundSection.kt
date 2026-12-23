package org.plsync.player.ui.settings

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlin.math.roundToInt
import org.plsync.player.data.TransitionMode
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** How one song turns into the next. */
@Composable
fun SoundSection() {
    val settings = LocalGraph.current.settings
    val mode by settings.transition.flow.collectAsStateWithLifecycle()
    val seconds by settings.fadeSeconds.flow.collectAsStateWithLifecycle()

    PartHeader("Between songs")
    Column(Modifier.selectableGroup()) {
        for (option in TransitionMode.entries) {
            val (title, detail) = option.words()
            ChoiceRow(title, detail, on = option == mode) { settings.transition.value = option }
        }
    }
    AnimatedVisibility(mode == TransitionMode.FADE) {
        FadeLength(seconds) { settings.fadeSeconds.value = it }
    }
    SettingNote("The songs of an album always follow each other without a gap, just as they were recorded.")
}

private fun TransitionMode.words(): Pair<String, String> = when (this) {
    TransitionMode.SMART -> "Smart" to "Listens to how a song ends and how the next one starts, and does what fits."
    TransitionMode.FADE -> "Fade" to "Every song fades into the next one."
    TransitionMode.OFF -> "Off" to "One song ends, then the next one starts."
}

@Composable
private fun FadeLength(seconds: Int, onChange: (Int) -> Unit) {
    val palette = LocalPalette.current
    val length = if (seconds == 1) "1 second" else "$seconds seconds"
    Column(Modifier.padding(horizontal = PageMargin, vertical = 6.dp)) {
        Row(Modifier.fillMaxWidth()) {
            Text("Length of the fade", Modifier.weight(1f), style = Type.chip)
            Text(length, style = Type.chip, color = palette.muted)
        }
        Slider(
            seconds.toFloat(), { onChange(it.roundToInt()) },
            Modifier.semantics {
                contentDescription = "Length of the fade"
                stateDescription = length
            },
            valueRange = 1f..8f, steps = 6, // not longer: the player loads the next song only 10 s before the end
            colors = SliderDefaults.colors(
                thumbColor = palette.text, activeTrackColor = palette.text, inactiveTrackColor = palette.raised,
                activeTickColor = Color.Transparent, inactiveTickColor = Color.Transparent,
            ),
        )
    }
}
