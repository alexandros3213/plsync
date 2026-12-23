package org.plsync.player.ui.soulseek

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.Mascot
import org.plsync.player.ui.components.Mood
import org.plsync.player.ui.components.PixelHeading
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** You took much and gave hardly anything back: C-90 stops working and says why. */
@Composable
fun StrikeDialog() {
    val stats = LocalGraph.current.stats
    val strike = stats.strike.collectAsStateWithLifecycle().value ?: return
    val palette = LocalPalette.current
    Dialog({ stats.answerStrike(silence = false) }) {
        Column(
            Modifier.clip(RoundedCornerShape(24.dp)).background(palette.bar).verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Mascot(Mood.RANT, size = 144.dp)
            Spacer(Modifier.height(16.dp))
            PixelHeading("C-90 IS ON STRIKE")
            Spacer(Modifier.height(10.dp))
            Text(strike.text, style = Type.body, color = palette.text, textAlign = TextAlign.Center)
            Spacer(Modifier.height(22.dp))
            StrongButton("OK, I'll share more", { stats.answerStrike(silence = false) }, Modifier.fillMaxWidth())
            if (strike.canSilence) {
                Spacer(Modifier.height(8.dp))
                QuietButton("Don't show this again", { stats.answerStrike(silence = true) }, Modifier.fillMaxWidth())
            }
        }
    }
}
