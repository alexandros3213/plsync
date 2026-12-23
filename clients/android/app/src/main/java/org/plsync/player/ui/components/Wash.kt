package org.plsync.player.ui.components

import android.graphics.Bitmap
import android.util.LruCache
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.platform.LocalContext
import coil3.SingletonImageLoader
import coil3.request.ImageRequest
import coil3.request.SuccessResult
import coil3.request.allowHardware
import coil3.toBitmap
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.plsync.player.data.CoverRef
import org.plsync.player.ui.theme.CoverTones

private val known = LruCache<String, CoverTones>(200)

/** The colours of a cover; greys until it has loaded. [id] is null for a song without one. */
@Composable
fun rememberCoverTones(id: String?): CoverTones {
    val context = LocalContext.current
    val tones by produceState(id?.let(known::get) ?: CoverTones.None, id) {
        if (id.isNullOrEmpty()) {
            value = CoverTones.None
            return@produceState
        }
        known.get(id)?.let {
            value = it
            return@produceState
        }
        val request = ImageRequest.Builder(context).data(CoverRef(id, CoverRef.Size.SMALL)).size(SAMPLE).allowHardware(false).build()
        val picture = (SingletonImageLoader.get(context).execute(request) as? SuccessResult)?.image?.toBitmap() ?: return@produceState
        value = withContext(Dispatchers.Default) { CoverTones.from(picture.smallPixels()) }.also { known.put(id, it) }
    }
    return tones
}

private const val SAMPLE = 40

private fun Bitmap.smallPixels(): IntArray {
    val small = if (width <= SAMPLE && height <= SAMPLE) this else Bitmap.createScaledBitmap(this, SAMPLE, SAMPLE, true)
    return IntArray(small.width * small.height).also { small.getPixels(it, 0, small.width, 0, 0, small.width, small.height) }
}

/** Cover tones that flow into the next song's instead of jumping. Read them while drawing, not while composing. */
@Stable
class FlowingTones(
    top: State<Color>, bottom: State<Color>, light: State<Color>, warmth: State<Color>, corner: State<Color>,
) {
    val top by top
    val bottom by bottom
    val light by light
    val warmth by warmth
    val corner by corner
}

@Composable
fun rememberFlowingTones(tones: CoverTones): FlowingTones {
    @Composable
    fun flowing(color: Color) = animateColorAsState(color, tween(700), label = "tones")
    val top = flowing(tones.top)
    val bottom = flowing(tones.bottom)
    val light = flowing(tones.light)
    val warmth = flowing(tones.warmth)
    val corner = flowing(tones.corner)
    return remember { FlowingTones(top, bottom, light, warmth, corner) }
}

/** The background of the player: the cover's two main tones with three soft lights on them. */
fun Modifier.wash(tones: FlowingTones): Modifier = drawBehind {
    drawRect(Brush.verticalGradient(listOf(tones.top, tones.bottom)))
    softLight(tones.light, Offset(0.82f, 0.12f), Size(0.64f, 0.40f))
    softLight(tones.warmth, Offset(0.06f, 0.60f), Size(0.74f, 0.36f))
    softLight(tones.corner, Offset(0.94f, 0.96f), Size(0.70f, 0.36f))
}

/** The same behind the top of a page, running out into the page's own colour. */
fun Modifier.washFadingInto(page: Color, tones: FlowingTones): Modifier = drawBehind {
    drawRect(tones.top)
    softLight(tones.light, Offset(0.82f, 0.12f), Size(0.64f, 0.60f))
    softLight(tones.warmth, Offset(0.02f, 0.62f), Size(0.60f, 0.50f))
    drawRect(Brush.verticalGradient(0f to page.copy(alpha = 0f), 0.35f to page.copy(alpha = 0.12f), 1f to page))
}

/** An oval glow. [center] and [reach] are parts of the area's width and height. */
private fun DrawScope.softLight(color: Color, center: Offset, reach: Size) {
    val fade = Brush.radialGradient(
        0f to color, 0.35f to color.copy(alpha = 0.62f), 0.7f to color.copy(alpha = 0.16f), 1f to color.copy(alpha = 0f),
        center = Offset.Zero, radius = 1f,
    )
    withTransform({
        translate(center.x * size.width, center.y * size.height)
        scale(reach.width * size.width, reach.height * size.height, Offset.Zero)
    }) { drawCircle(fade, radius = 1f, center = Offset.Zero) }
}
