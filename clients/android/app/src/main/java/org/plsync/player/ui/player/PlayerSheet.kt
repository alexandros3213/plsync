package org.plsync.player.ui.player

import androidx.activity.compose.PredictiveBackHandler
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.State
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.geometry.lerp
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.util.lerp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.SingletonImageLoader
import coil3.request.ImageRequest
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.delay
import org.plsync.core.Track
import org.plsync.player.data.CoverRef
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.rememberCoverTones
import org.plsync.player.ui.components.rememberFlowingTones
import org.plsync.player.ui.components.wash

/** Where the mini player lies: right of the side bar (if there is one) and above the tabs. */
@Immutable
data class MiniPlayerPlace(val start: Dp, val bottom: Dp) {
    internal fun rect(screen: Size, density: Density): Rect = with(density) {
        val low = screen.height - (bottom + GAP).toPx()
        Rect((start + GAP).toPx(), low - HEIGHT.toPx(), screen.width - GAP.toPx(), low)
    }

    companion object {
        val HEIGHT = 62.dp
        val GAP = 8.dp
        internal val COVER = 46.dp
    }
}

/**
 * The player: a small bar above the tabs that grows into the whole screen, by a tap or with the finger.
 *
 * It is one surface, not two. Its outline, the background and the cover are drawn between their two places
 * according to [PlayerSheetState.progress]; the small controls fade out and the large ones in.
 */
@Composable
fun PlayerSheet(sheet: PlayerSheetState, place: MiniPlayerPlace, modifier: Modifier = Modifier) {
    val player = LocalGraph.current.player
    val now by player.now.collectAsStateWithLifecycle()
    val current = now ?: return
    val song = current.song
    val density = LocalDensity.current
    val panes = rememberPlayerPanes()
    val covers = remember { CoverPlaces() }
    val swipe = rememberSkipSwipe(player)
    val tones = rememberFlowingTones(rememberCoverTones(song.coverArt))
    val largeShown = remember(sheet) { derivedStateOf { sheet.progress > 0f } }
    val barShown = remember(sheet) { derivedStateOf { sheet.progress < 0.3f } }
    val idle = rememberIdle()

    if (sheet.isOpen) CloseWithBack(sheet)
    LoadNextCover()

    Box(
        modifier
            .fillMaxSize()
            .graphicsLayer {
                clip = true
                shape = Surface(sheet.progress, place)
            }
            .draggable(
                rememberDraggableState { sheet.drag(-it / covers.height) },
                Orientation.Vertical,
                onDragStopped = { sheet.letGo(-it / covers.height) },
            )
            .onPlaced { covers.height = it.size.height.coerceAtLeast(1).toFloat() },
    ) {
        Box(
            Modifier
                .fillMaxSize()
                .graphicsLayer {
                    val corner = lerp(place.rect(size, density), Rect(0f, 0f, size.width, size.height), sheet.progress)
                    translationX = corner.left
                    translationY = corner.top
                    // three gradients over the whole screen: painted once and kept as a picture while the sheet moves
                    compositingStrategy = CompositingStrategy.Offscreen
                }
                .wash(tones),
        )
        if (idle || largeShown.value) {
            FullPlayer(
                current, panes, covers, swipe, sheet::close,
                Modifier.placedIf(largeShown).graphicsLayer {
                    alpha = ((sheet.progress - 0.3f) / 0.5f).coerceIn(0f, 1f)
                    translationY = (1f - sheet.progress) * 90.dp.toPx()
                },
            )
        }
        MiniPlayer(
            song, place, sheet::open, swipe,
            Modifier.placedIf(barShown).graphicsLayer { alpha = (1f - sheet.progress * 5f).coerceIn(0f, 1f) },
        )
        MovingCover(song, sheet, place, panes, covers, swipe)
    }
}

/** The outline between the mini player and the whole screen. */
private class Surface(private val progress: Float, private val place: MiniPlayerPlace) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline {
        val rect = lerp(place.rect(size, density), Rect(0f, 0f, size.width, size.height), progress)
        // round while it moves, square once it fills the screen
        val radius = with(density) { lerp(16.dp.toPx(), 32.dp.toPx(), progress) } * (1f - ((progress - 0.9f) / 0.1f).coerceIn(0f, 1f))
        return Outline.Rounded(RoundRect(rect, CornerRadius(radius)))
    }
}

/** Where the open player keeps room for the cover: large, or small beside the title over lyrics and queue. */
@Stable
class CoverPlaces {
    var large by mutableStateOf(Rect.Zero)
        private set
    var small by mutableStateOf(Rect.Zero)
        private set
    internal var height = 1f
    private var page: LayoutCoordinates? = null

    /** For the outermost part of the player: the places are measured from here. */
    fun Modifier.coverPage() = onPlaced { page = it }

    fun Modifier.largeCoverHere() = onPlaced { here -> locate(here)?.let { large = it } }

    fun Modifier.smallCoverHere() = onPlaced { here -> locate(here)?.let { small = it } }

    private fun locate(here: LayoutCoordinates): Rect? =
        page?.takeIf { it.isAttached && here.isAttached }?.localBoundingBoxOf(here, clipBounds = false)
}

/**
 * The one cover that is mini player, large picture and small picture in turn. It is laid out once, as large as
 * it gets, and only moved and scaled from there.
 */
@Composable
private fun MovingCover(
    song: Track, sheet: PlayerSheetState, place: MiniPlayerPlace, panes: PlayerPanes, covers: CoverPlaces, swipe: SkipSwipe,
) {
    val density = LocalDensity.current
    val window = LocalWindowInfo.current.containerSize
    val side = with(density) {
        if (window.width > window.height) window.height.toDp() * 0.8f else minOf(window.width.toDp() - 48.dp, window.height.toDp() * 0.62f)
    }
    val playing by LocalGraph.current.player.playing.collectAsStateWithLifecycle()
    val small by animateFloatAsState(if (panes.coverIsSmall) 1f else 0f, spring(dampingRatio = 0.92f, stiffness = 330f), label = "cover")
    // a paused song steps back a little
    val rest = animateFloatAsState(if (playing) 1f else 0.9f, spring(dampingRatio = 0.7f, stiffness = 300f), label = "rest")
    Box(
        Modifier.size(side).graphicsLayer {
            val open = sheet.progress
            val screen = Size(window.width.toFloat(), window.height.toFloat())
            val bar = place.rect(screen, density)
            val inset = (MiniPlayerPlace.HEIGHT - MiniPlayerPlace.COVER).toPx() / 2
            val mini = Rect(bar.left + inset, bar.top + inset, bar.left + inset + MiniPlayerPlace.COVER.toPx(), bar.bottom - inset)
            val full = lerp(covers.large.shrunkTo(rest.value), covers.small, small)
            val now = lerp(mini, full, open)
            val factor = now.width / size.width
            transformOrigin = TransformOrigin(0f, 0f)
            scaleX = factor
            scaleY = factor
            translationX = now.left + swipe.offset * screen.width * (1f - small) * open
            translationY = now.top
            shape = RoundedCornerShape(lerp(10.dp.toPx(), lerp(14.dp.toPx(), 8.dp.toPx(), small), open) / factor)
            clip = true
            shadowElevation = 18.dp.toPx() * open * (1f - small)
        },
    ) { Cover(song.coverArt, song.album, Modifier.fillMaxSize(), CoverRef.Size.LARGE, RoundedCornerShape(0.dp)) }
}

private fun Rect.shrunkTo(part: Float): Rect = Rect(center, width * part / 2)

/** The back gesture pulls the player down a little and closes it when it is finished. */
@Composable
private fun CloseWithBack(sheet: PlayerSheetState) = PredictiveBackHandler { gesture ->
    try {
        var last = 0f
        gesture.collect { event ->
            val pull = FastOutSlowInEasing.transform(event.progress) * 0.18f
            sheet.drag(last - pull)
            last = pull
        }
        sheet.close()
    } catch (e: CancellationException) {
        sheet.open()
        throw e
    }
}

/** The large cover of the next song is there before the song is. */
@Composable
private fun LoadNextCover() {
    val upcoming by LocalGraph.current.player.upcoming.collectAsStateWithLifecycle()
    val id = upcoming.firstOrNull()?.song?.coverArt ?: return
    val context = LocalContext.current
    LaunchedEffect(id) {
        delay(2_000)
        SingletonImageLoader.get(context).enqueue(ImageRequest.Builder(context).data(CoverRef(id, CoverRef.Size.LARGE)).build())
    }
}

/** False for the first second: the large player is built once the app has started, so that it opens at once later. */
@Composable
private fun rememberIdle(): Boolean {
    var idle by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        delay(1_200)
        idle = true
    }
    return idle
}

/** Lays the content out, but shows it, lets it be touched and read aloud only while [shown]. */
private fun Modifier.placedIf(shown: State<Boolean>): Modifier = layout { measurable, constraints ->
    val content = measurable.measure(constraints)
    layout(content.width, content.height) { if (shown.value) content.place(0, 0) }
}
