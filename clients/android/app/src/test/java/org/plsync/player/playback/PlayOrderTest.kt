package org.plsync.player.playback

import androidx.media3.common.C
import androidx.media3.exoplayer.source.ShuffleOrder
import org.junit.Assert.assertEquals
import org.junit.Test

class PlayOrderTest {
    private fun order(vararg places: Int) = PlayOrder(places) { size, start -> PlayOrder.startingWith(start, size) }

    private fun ShuffleOrder.asList(): List<Int> =
        generateSequence(firstIndex.takeIf { it != C.INDEX_UNSET }) { i -> getNextIndex(i).takeIf { it != C.INDEX_UNSET } }.toList()

    @Test fun `it can be followed in both directions`() {
        val order = order(2, 0, 3, 1)
        assertEquals(listOf(2, 0, 3, 1), order.asList())
        assertEquals(3, order.getPreviousIndex(1))
        assertEquals(C.INDEX_UNSET, order.getPreviousIndex(2))
        assertEquals(1, order.lastIndex)
    }

    @Test fun `play next plays next`() {
        // song 0 plays; two more come in behind it, at the places 1 and 2
        assertEquals(listOf(3 + 2, 0, 1, 2, 2 + 2, 1 + 2), order(3, 0, 2, 1).withSongsAfter(0, 2).asList())
        assertEquals(listOf(3 + 2, 0, 1, 2, 2 + 2, 1 + 2), order(3, 0, 2, 1).cloneAndInsert(1, 2).asList())
    }

    @Test fun `what is added at the end plays at the end`() =
        assertEquals(listOf(2, 0, 1, 3, 4), order(2, 0, 1).cloneAndInsert(3, 2).asList())

    @Test fun `songs taken out leave the others in their order`() {
        assertEquals(listOf(2, 0, 1), order(3, 0, 1, 2).cloneAndRemove(1, 2).asList())
        assertEquals(listOf(1, 0), order(3, 0, 1, 2).cloneAndRemove(1, 3).asList())
    }

    @Test fun `moving a song in the list does not change what plays when`() {
        // the songs a b c d play as c a d b. Now a moves to the end: b c d a.
        val names = mutableListOf("a", "b", "c", "d")
        val before = order(2, 0, 3, 1)
        val played = before.asList().map { names[it] }
        names.add(3, names.removeAt(0))
        assertEquals(played, before.cloneAndMove(0, 1, 3).asList().map { names[it] })
    }

    @Test fun `a song can be moved in the play order`() {
        assertEquals(listOf(2, 3, 1, 0), order(2, 0, 3, 1).moved(1, 3).asList())
        assertEquals(listOf(1, 2, 0, 3), order(2, 0, 3, 1).moved(3, 0).asList())
    }

    @Test fun `a new queue gets a new order`() {
        assertEquals(listOf(1, 0, 2, 3), order(2, 0, 1).cloneAndSet(4, 1).asList())
        assertEquals(listOf(0, 1), order().cloneAndSet(2, C.INDEX_UNSET).asList())
        assertEquals(emptyList<Int>(), order(1, 0).cloneAndClear().asList())
    }
}
