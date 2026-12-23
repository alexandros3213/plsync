package org.plsync.player.ui.player

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Icon
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.Text
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedback
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.playback.NowPlaying
import org.plsync.player.playback.PlayerConnection
import org.plsync.player.playback.Upcoming
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.Cover
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.Veil
import org.plsync.player.ui.components.softEdges
import org.plsync.player.ui.theme.Type

/**
 * What comes next, in the order it will play: first what you added, then the rest of the list. Tap a song to
 * jump to it, drag the handle to move it, swipe it to the left to take it out.
 */
@Composable
fun QueueView(now: NowPlaying, modifier: Modifier = Modifier) {
    val player = LocalGraph.current.player
    val upcoming by player.upcoming.collectAsStateWithLifecycle()
    val source by rememberUpdatedState(upcoming)
    // what is on screen: the player's order, or the one your finger is making right now
    var shown by remember(upcoming) { mutableStateOf(upcoming) }
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current
    val reorder = remember(list) {
        Reorder(
            list, scope,
            canMove = { it is Long },
            onMove = { from, to -> shown = shown.withMoved(from, to) },
            onDrop = { key -> player.move(source.placeOf(key), shown.placeOf(key)) },
        )
    }
    if (upcoming.isEmpty()) {
        EmptyPage(
            "Nothing after this song", "Hold a song in any list and choose “Play next” or “Add to queue”.", modifier,
        )
        return
    }
    val added = shown.indexOfFirst { !it.entry.queued }.let { if (it < 0) shown.size else it }
    LazyColumn(modifier.fillMaxSize().softEdges(top = 0.dp, bottom = 32.dp), list, contentPadding = PaddingValues(bottom = 32.dp)) {
        if (added > 0) item("added", "title") { PartTitle("Added by you") { QuietButton("Clear", player::clearAdded, background = Veil, content = Color.White) } }
        queueRows(shown.subList(0, added), 0, shown.size, reorder, haptic, player)
        if (added < shown.size) item("rest", "title") { PartTitle(now.from?.let { "Next from “${it.title.trim('“', '”')}”" } ?: "Next") }
        queueRows(shown.subList(added, shown.size), added, shown.size, reorder, haptic, player)
    }
}

private fun LazyListScope.queueRows(
    songs: List<Upcoming>, first: Int, total: Int, reorder: Reorder,
    haptic: HapticFeedback, player: PlayerConnection,
) = itemsIndexed(songs, key = { _, it -> it.entry.key }, contentType = { _, _ -> "song" }) { i, song ->
    val key = song.entry.key
    val place = first + i
    val held = reorder.held == key
    QueueRow(
        song,
        Modifier
            .then(if (held) Modifier.zIndex(1f) else Modifier.animateItem())
            .graphicsLayer {
                translationY = reorder.shift(key)
                scaleX = if (held) 1.02f else 1f
                scaleY = scaleX
            },
        with(reorder) { Modifier.handle(key, haptic) },
        onClick = { player.jumpTo(song) },
        onRemove = { player.remove(song) },
        onUp = if (place > 0) ({ player.move(place, place - 1) }) else null,
        onDown = if (place < total - 1) ({ player.move(place, place + 1) }) else null,
        lifted = held,
    )
}

@Composable
private fun PartTitle(text: String, action: @Composable () -> Unit = {}) = Row(
    Modifier.fillMaxWidth().padding(start = 20.dp, end = 12.dp, top = 14.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically,
) {
    Text(text, Modifier.weight(1f).semantics { heading() }, style = Type.button, maxLines = 1, overflow = TextOverflow.Ellipsis)
    action()
}

@Composable
private fun QueueRow(
    song: Upcoming, modifier: Modifier, handle: Modifier, onClick: () -> Unit, onRemove: () -> Unit,
    onUp: (() -> Unit)?, onDown: (() -> Unit)?, lifted: Boolean,
) {
    val swipe = rememberSwipeToDismissBoxState()
    SwipeToDismissBox(
        swipe,
        backgroundContent = {
            if (swipe.dismissDirection == SwipeToDismissBoxValue.EndToStart) {
                Box(Modifier.fillMaxSize().background(Color(0xFF8C2F2A)).padding(end = 26.dp), Alignment.CenterEnd) {
                    Icon(AppIcons.Delete, null, tint = Color.White)
                }
            }
        },
        modifier = modifier,
        enableDismissFromStartToEnd = false,
        onDismiss = { if (it == SwipeToDismissBoxValue.EndToStart) onRemove() },
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .background(if (lifted) Color(0xFF2B2D33) else Color.Transparent)
                .clickable(role = Role.Button, onClickLabel = "Play now", onClick = onClick)
                .semantics {
                    customActions = listOfNotNull(
                        onUp?.let { CustomAccessibilityAction("Move up") { it(); true } },
                        onDown?.let { CustomAccessibilityAction("Move down") { it(); true } },
                        CustomAccessibilityAction("Remove from the queue") { onRemove(); true },
                    )
                }
                .heightIn(min = 58.dp)
                .padding(start = 20.dp, end = 6.dp, top = 5.dp, bottom = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Cover(song.song.coverArt, song.song.album, Modifier.size(46.dp))
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(song.song.title, style = Type.rowTitle, color = Color.White, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(song.song.artist, style = Type.rowDetail, color = OnWash, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Box(handle.size(48.dp).semantics { contentDescription = "Drag to move" }, Alignment.Center) {
                Icon(AppIcons.Drag, null, Modifier.size(24.dp), OnWash)
            }
        }
    }
}

private fun List<Upcoming>.placeOf(key: Any): Int = indexOfFirst { it.entry.key == key }

private fun List<Upcoming>.withMoved(from: Any, to: Any): List<Upcoming> {
    val a = placeOf(from)
    val b = placeOf(to)
    if (a < 0 || b < 0) return this
    return toMutableList().apply { add(b, removeAt(a)) }
}
