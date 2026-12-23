package org.plsync.player.ui.components

import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.layout.ContentScale
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import org.plsync.player.data.CoverRef

object CoverShape {
    /** In a row of a list. */
    val Small: Shape = RoundedCornerShape(7.dp)
    val Medium: Shape = RoundedCornerShape(12.dp)
    val Large: Shape = RoundedCornerShape(14.dp)
    val Artist: Shape = CircleShape
}

/**
 * The cover of a song, album, playlist or artist. The size comes from [modifier]. Without a cover it draws
 * a pixel pattern made from [name].
 *
 * It has no description for screen readers: the name always stands next to it.
 */
@Composable
fun Cover(
    id: String?, name: String,
    modifier: Modifier = Modifier,
    size: CoverRef.Size = CoverRef.Size.SMALL,
    shape: Shape = CoverShape.Small,
) {
    var missing by remember(id) { mutableStateOf(id.isNullOrEmpty()) }
    // while it loads: a little lighter than whatever lies behind it
    Box(modifier.clip(shape).drawBehind { if (missing) drawPixelCover(name) else drawRect(Color.White, alpha = 0.07f) }) {
        if (!missing) AsyncImage(
            model = remember(id, size) { CoverRef(id.orEmpty(), size) },
            contentDescription = null,
            modifier = Modifier.fillMaxSize(),
            contentScale = ContentScale.Crop,
            onError = { missing = true },
        )
    }
}
