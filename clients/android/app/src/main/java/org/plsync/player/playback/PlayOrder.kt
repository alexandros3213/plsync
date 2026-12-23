package org.plsync.player.playback

import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.source.ShuffleOrder

/**
 * The order the player follows while shuffle is on: `order[0]` plays first, and so on, as places in the queue.
 *
 * ExoPlayer's own order drops new songs in at random. Here "Play next" really plays next, and what is added at
 * the end plays at the end.
 *
 * @param fresh makes the order for a whole new queue, from its size and the place it starts at
 */
@OptIn(UnstableApi::class)
class PlayOrder(private val order: IntArray, private val fresh: (size: Int, start: Int) -> IntArray) : ShuffleOrder {
    private val placeOf = IntArray(order.size).also { for (i in order.indices) it[order[i]] = i }

    fun toIntArray(): IntArray = order.copyOf()

    /** The same songs with one of them moved; both numbers count in the play order. */
    fun moved(from: Int, to: Int): PlayOrder {
        val list = order.toMutableList()
        list.add(to, list.removeAt(from))
        return with(list.toIntArray())
    }

    /** The order after [count] songs came into the queue behind place [after]: they play right after that song. */
    fun withSongsAfter(after: Int, count: Int): PlayOrder {
        val shifted = order.map { if (it > after) it + count else it }
        val at = placeOf[after] + 1
        val added = List(count) { after + 1 + it }
        return with((shifted.subList(0, at) + added + shifted.subList(at, shifted.size)).toIntArray())
    }

    override fun getLength() = order.size

    override fun getNextIndex(index: Int) = order.getOrElse(placeOf[index] + 1) { C.INDEX_UNSET }

    override fun getPreviousIndex(index: Int) = order.getOrElse(placeOf[index] - 1) { C.INDEX_UNSET }

    override fun getFirstIndex() = order.firstOrNull() ?: C.INDEX_UNSET

    override fun getLastIndex() = order.lastOrNull() ?: C.INDEX_UNSET

    override fun cloneAndInsert(insertionIndex: Int, insertionCount: Int): ShuffleOrder = when (insertionIndex) {
        order.size -> with(order + IntArray(insertionCount) { insertionIndex + it })
        0 -> with(IntArray(insertionCount) { it } + order.map { it + insertionCount })
        else -> withSongsAfter(insertionIndex - 1, insertionCount)
    }

    override fun cloneAndRemove(indexFrom: Int, indexToExclusive: Int): ShuffleOrder {
        val gone = indexToExclusive - indexFrom
        val left = order.filter { it < indexFrom || it >= indexToExclusive }
        return with(left.map { if (it >= indexToExclusive) it - gone else it }.toIntArray())
    }

    /** The queue's own order changed. The shuffled one stays; its songs just have new places. */
    override fun cloneAndMove(indexFrom: Int, indexToExclusive: Int, newIndexFrom: Int): ShuffleOrder {
        val places = order.indices.toMutableList()
        val block = places.subList(indexFrom, indexToExclusive).toList()
        places.subList(indexFrom, indexToExclusive).clear()
        places.addAll(newIndexFrom, block)
        val newPlace = IntArray(order.size).also { for (i in places.indices) it[places[i]] = i }
        return with(IntArray(order.size) { newPlace[order[it]] })
    }

    override fun cloneAndSet(insertionCount: Int, startIndex: Int): ShuffleOrder = with(fresh(insertionCount, startIndex))

    override fun cloneAndClear(): ShuffleOrder = with(IntArray(0))

    private fun with(order: IntArray) = PlayOrder(order, fresh)

    companion object {
        /** The queue's own order, but beginning with [start]. */
        fun startingWith(start: Int, size: Int): IntArray =
            if (start !in 0 until size) IntArray(size) { it } else intArrayOf(start) + (0 until size).filter { it != start }
    }
}
