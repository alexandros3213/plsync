package org.plsync.player.ui.components

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

// What a page shows when it has nothing to show: C-90 with a sentence, or grey shapes while it loads.

/** C-90 says why the page is empty and what to do about it. Where there is little height (a phone on its side) the words stand next to it. */
@Composable
fun EmptyPage(
    title: String, text: String,
    modifier: Modifier = Modifier, mood: Mood = Mood.IDLE,
    action: String? = null, onAction: () -> Unit = {},
) {
    BoxWithConstraints(modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        if (constraints.hasBoundedHeight && maxHeight < 300.dp) {
            Row(
                Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Mascot(mood, size = 84.dp)
                Spacer(Modifier.width(20.dp))
                Column { EmptyWords(title, text, TextAlign.Start, action, onAction) }
            }
        } else {
            Column(Modifier.padding(horizontal = 32.dp, vertical = 40.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Mascot(mood, size = 112.dp)
                Spacer(Modifier.height(18.dp))
                EmptyWords(title, text, TextAlign.Center, action, onAction)
            }
        }
    }
}

@Composable
private fun EmptyWords(title: String, text: String, align: TextAlign, action: String?, onAction: () -> Unit) {
    Text(title, style = Type.heading, textAlign = align)
    Spacer(Modifier.height(6.dp))
    Text(text, Modifier.widthIn(max = 420.dp), style = Type.body, color = LocalPalette.current.muted, textAlign = align)
    if (action != null) {
        Spacer(Modifier.height(if (align == TextAlign.Start) 12.dp else 20.dp))
        StrongButton(action, onAction)
    }
}

/** The page couldn't be loaded and there is no saved copy of it. */
@Composable
fun ErrorPage(error: String, onRetry: () -> Unit, modifier: Modifier = Modifier) =
    EmptyPage("That didn't load", error, modifier, Mood.ERROR, "Try again", onRetry)

/** Under a header, when the page shows the saved copy because the server didn't answer. */
@Composable
fun SavedCopyNote(modifier: Modifier = Modifier) {
    val muted = LocalPalette.current.muted
    Row(modifier.fillMaxWidth().padding(horizontal = PageMargin, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(AppIcons.CloudOff, null, Modifier.size(18.dp), muted)
        Spacer(Modifier.width(8.dp))
        Text("No answer from your server. This is the saved copy.", style = Type.small, color = muted)
    }
}

/** A grey shape that breathes. The size comes from [modifier]. */
@Composable
fun Placeholder(modifier: Modifier = Modifier, shape: Shape = RoundedCornerShape(6.dp)) {
    val breath = rememberInfiniteTransition(label = "loading")
        .animateFloat(1f, 0.45f, infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "loading")
    Box(modifier.graphicsLayer { alpha = breath.value }.clip(shape).background(LocalPalette.current.raised))
}

/** A list of songs that is still on its way. */
@Composable
fun LoadingRows(modifier: Modifier = Modifier, count: Int = 8) {
    Column(modifier.clearAndSetSemantics { contentDescription = "Loading" }) {
        repeat(count) { i ->
            Row(Modifier.fillMaxWidth().padding(horizontal = PageMargin, vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
                Placeholder(Modifier.size(50.dp), CoverShape.Small)
                Spacer(Modifier.width(14.dp))
                Column {
                    Placeholder(Modifier.size(if (i % 3 == 0) 190.dp else if (i % 3 == 1) 140.dp else 165.dp, 14.dp))
                    Spacer(Modifier.height(8.dp))
                    Placeholder(Modifier.size(if (i % 2 == 0) 100.dp else 120.dp, 11.dp))
                }
            }
        }
    }
}

/** A grid of covers that is still on its way. */
@Composable
fun LoadingGrid(modifier: Modifier = Modifier, rows: Int = 3) {
    Column(
        modifier.padding(horizontal = PageMargin).clearAndSetSemantics { contentDescription = "Loading" },
        verticalArrangement = Arrangement.spacedBy(20.dp),
    ) {
        repeat(rows) {
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                repeat(2) {
                    Column(Modifier.weight(1f)) {
                        Placeholder(Modifier.fillMaxWidth().aspectRatio(1f), CoverShape.Medium)
                        Spacer(Modifier.height(10.dp))
                        Placeholder(Modifier.size(110.dp, 14.dp))
                        Spacer(Modifier.height(7.dp))
                        Placeholder(Modifier.size(60.dp, 11.dp))
                    }
                }
            }
        }
    }
}
