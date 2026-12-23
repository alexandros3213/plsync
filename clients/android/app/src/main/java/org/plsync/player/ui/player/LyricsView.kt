package org.plsync.player.ui.player

import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.animateScrollBy
import androidx.compose.foundation.interaction.collectIsDraggedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.keepScreenOn
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import org.plsync.core.LyricLine
import org.plsync.core.Track
import org.plsync.player.data.Lyrics
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.Mood
import org.plsync.player.ui.components.Placeholder
import org.plsync.player.ui.components.softEdges
import org.plsync.player.ui.theme.Type

/** The words of the song, large, moving along with it when they have times. */
@Composable
fun LyricsView(song: Track, position: PlayPosition, modifier: Modifier = Modifier) {
    val lyrics = LocalGraph.current.lyrics
    var attempt by remember { mutableIntStateOf(0) }
    val answer by produceState(lyrics.known(song), song.id, attempt) {
        value = lyrics.known(song)
        if (value == null) value = lyrics.of(song)
    }
    when (val found = answer) {
        null -> LoadingLyrics(modifier)
        is Lyrics.Found -> if (found.lyrics.synced) MovingLyrics(found.lyrics.lines, position, modifier) else StillLyrics(found.lyrics.lines, modifier)
        is Lyrics.None -> Centered(modifier) {
            EmptyPage("No lyrics for this one", "Your server has none for it. It might be an instrumental.", mood = Mood.EXPLAIN)
        }
        is Lyrics.Failed -> Centered(modifier) { ErrorPage(found.error, { attempt++ }) }
    }
}

@Composable
private fun MovingLyrics(lines: List<LyricLine>, position: PlayPosition, modifier: Modifier) {
    val list = rememberLazyListState()
    val playing by LocalGraph.current.player.playing.collectAsStateWithLifecycle()
    val current by remember(lines, position) { derivedStateOf { lines.lineAt(position.ms) } }

    // whoever scrolls wants to read: the words wait for three seconds, then find their place again
    val held by list.interactionSource.collectIsDraggedAsState()
    var reading by remember { mutableStateOf(false) }
    LaunchedEffect(held) {
        if (held) {
            reading = true
        } else if (reading) {
            delay(3_000)
            reading = false
        }
    }
    LaunchedEffect(lines) { list.scrollToItem(current.coerceAtLeast(0), -list.eyeLevel()) }
    LaunchedEffect(lines, reading) {
        if (!reading) snapshotFlow { current }.collectLatest { list.glideTo(it.coerceAtLeast(0)) }
    }

    LazyColumn(
        modifier.softEdges(32.dp, 72.dp).then(if (playing) Modifier.keepScreenOn() else Modifier),
        list,
        contentPadding = PaddingValues(top = 36.dp, bottom = 320.dp),
    ) {
        itemsIndexed(lines) { i, line ->
            LyricsLine(line, sung = i == current, past = i < current, reading) { line.startMs?.let { position.jumpToMs(it.toLong()) } }
        }
    }
}

@Composable
private fun LyricsLine(line: LyricLine, sung: Boolean, past: Boolean, reading: Boolean, onClick: () -> Unit) {
    val strength by animateFloatAsState(
        when {
            sung -> 1f
            reading -> 0.75f
            past -> 0.55f
            else -> 0.65f
        },
        tween(320), label = "line",
    )
    val size by animateFloatAsState(if (sung) 1f else 0.965f, tween(420), label = "line")
    Box(
        Modifier
            .fillMaxWidth()
            .clickable(interactionSource = null, indication = null, onClickLabel = "Play from here", onClick = onClick)
            .padding(horizontal = 24.dp, vertical = 11.dp)
            .graphicsLayer {
                alpha = strength
                scaleX = size
                scaleY = size
                transformOrigin = TransformOrigin(0f, 0.5f)
            },
    ) {
        if (line.text.isNotBlank()) Text(line.text, style = Type.lyrics, color = Color.White)
        else Icon(AppIcons.MusicNote, "Only music", Modifier.size(28.dp), Color.White)
    }
}

/** Words without times: they stay where they are and are read like a page. */
@Composable
private fun StillLyrics(lines: List<LyricLine>, modifier: Modifier) = LazyColumn(
    modifier.softEdges(32.dp, 72.dp), contentPadding = PaddingValues(start = 24.dp, end = 24.dp, top = 28.dp, bottom = 80.dp),
) {
    items(lines) { line ->
        if (line.text.isBlank()) Spacer(Modifier.height(20.dp))
        else Text(line.text, Modifier.padding(vertical = 5.dp), style = Type.heading, color = Color.White)
    }
    item {
        Text(
            "These lyrics have no times, so they can't follow the song.", Modifier.padding(top = 28.dp),
            style = Type.small, color = OnWash,
        )
    }
}

@Composable
private fun LoadingLyrics(modifier: Modifier) {
    // most lyrics are there in no time: don't flash grey bars before them
    val late by produceState(false) {
        delay(300)
        value = true
    }
    Column(modifier.padding(horizontal = 24.dp, vertical = 36.dp).semantics { contentDescription = "Loading the lyrics" }) {
        if (late) for (width in listOf(0.9f, 0.6f, 0.8f, 0.7f, 0.5f)) {
            Placeholder(Modifier.fillMaxWidth(width).height(26.dp))
            Spacer(Modifier.height(24.dp))
        }
    }
}

@Composable
private fun Centered(modifier: Modifier, content: @Composable () -> Unit) =
    Box(modifier.fillMaxSize(), Alignment.Center) { content() }

/** The line that is being sung at [ms]; -1 before the first one. A little early, because reading takes time. */
internal fun List<LyricLine>.lineAt(ms: Long): Int {
    val time = ms + 180
    var low = 0
    var high = lastIndex
    var found = -1
    while (low <= high) {
        val middle = (low + high) / 2
        if ((this[middle].startMs?.toLong() ?: 0) <= time) {
            found = middle
            low = middle + 1
        } else {
            high = middle - 1
        }
    }
    return found
}

private fun LazyListState.eyeLevel(): Int = (layoutInfo.viewportSize.height * 0.26f).toInt()

private suspend fun LazyListState.glideTo(line: Int) {
    val item = layoutInfo.visibleItemsInfo.firstOrNull { it.index == line }
    if (item == null) animateScrollToItem(line, -eyeLevel())
    else animateScrollBy((item.offset - eyeLevel()).toFloat(), tween(620, easing = CubicBezierEasing(0.3f, 0f, 0.1f, 1f)))
}
