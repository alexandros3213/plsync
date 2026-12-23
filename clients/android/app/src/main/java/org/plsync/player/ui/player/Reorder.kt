package org.plsync.player.ui.player

import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.lazy.LazyListItemInfo
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Moves rows of a LazyColumn by a handle. The rows must have keys; the ones that can move are those
 * [canMove] says yes to.
 *
 * @param onMove one row takes the place of another: change the list on screen
 * @param onDrop the finger let go: tell whoever owns the list
 */
@Stable
class Reorder(
    private val list: LazyListState,
    private val scope: CoroutineScope,
    private val canMove: (key: Any) -> Boolean,
    private val onMove: (from: Any, to: Any) -> Unit,
    private val onDrop: (key: Any) -> Unit,
) {
    /** The row in the hand. */
    var held by mutableStateOf<Any?>(null)
        private set
    private var grabbedAt = 0
    private var way by mutableFloatStateOf(0f)
    private var scrolling: Job? = null

    /** How far the row is drawn from its place in the list. */
    fun shift(key: Any): Float = if (key == held) row(key)?.let { grabbedAt + way - it.offset } ?: 0f else 0f

    fun Modifier.handle(key: Any, haptic: HapticFeedback): Modifier = pointerInput(key) {
        detectDragGestures(
            onDragStart = {
                grabbedAt = row(key)?.offset ?: return@detectDragGestures
                way = 0f
                held = key
                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
            },
            onDrag = { change, amount ->
                change.consume()
                way += amount.y
                if (swap(key)) haptic.performHapticFeedback(HapticFeedbackType.SegmentTick)
                scrollAtTheEdges(key)
            },
            onDragEnd = { drop() },
            onDragCancel = { drop() },
        )
    }

    private fun swap(key: Any): Boolean {
        val row = row(key) ?: return false
        val middle = grabbedAt + way + row.size / 2f
        val other = list.layoutInfo.visibleItemsInfo.firstOrNull {
            it.key != key && canMove(it.key) && middle >= it.offset && middle < it.offset + it.size
        } ?: return false
        // the list holds on to its first row by key: if that one is moving, keep the place instead
        if (row.index == list.firstVisibleItemIndex || other.index == list.firstVisibleItemIndex) {
            list.requestScrollToItem(list.firstVisibleItemIndex, list.firstVisibleItemScrollOffset)
        }
        onMove(key, other.key)
        return true
    }

    /** Held at the top or bottom edge, the list moves on underneath. */
    private fun scrollAtTheEdges(key: Any) {
        fun speed(): Float {
            val row = row(key) ?: return 0f
            val top = grabbedAt + way
            val area = list.layoutInfo
            return when {
                top < area.viewportStartOffset -> (top - area.viewportStartOffset) * 0.12f
                top + row.size > area.viewportEndOffset -> (top + row.size - area.viewportEndOffset) * 0.12f
                else -> 0f
            }
        }
        if (speed() == 0f || scrolling?.isActive == true) return
        scrolling = scope.launch {
            while (isActive && held == key) {
                val step = speed()
                if (step == 0f || list.scrollBy(step) == 0f) break
                swap(key)
                withFrame()
            }
        }
    }

    private suspend fun withFrame() = withFrameNanos { }

    private fun drop() {
        val key = held ?: return
        held = null
        way = 0f
        scrolling?.cancel()
        onDrop(key)
    }

    private fun row(key: Any): LazyListItemInfo? = list.layoutInfo.visibleItemsInfo.firstOrNull { it.key == key }
}
