package org.plsync.transitions

import kotlin.math.max
import kotlin.math.min

/**
 * Two loud songs together can be louder than a sample can say. This turns the mix down just enough, and so slowly
 * that nobody hears it: it knows every peak 80 ms before it comes. It works in blocks of about 10 ms.
 */
internal class Limiter {
    private class Block(val at: Long, val frames: Int, val gain: Float)

    private val blocks = ArrayList<Block>()

    /** [peak] is that of the mix, [alone] the higher one of the two songs by themselves: what they do is not our business. */
    fun look(at: Long, frames: Int, peak: Float, alone: Float) {
        val allowed = max(1f, alone)
        blocks.add(Block(at, frames, if (peak > allowed) allowed / peak else 1f))
    }

    /** Calls [change] for every block that has to be turned down, with the gain at its start and at its end. */
    fun apply(change: (at: Long, frames: Int, from: Float, to: Float) -> Unit) {
        if (blocks.all { it.gain == 1f }) return
        // The lowest gain around every border between two blocks, then the average of those: the result changes slowly,
        // and because each average only has values that already look at the block, it is never above what the block needs.
        val lowest = FloatArray(blocks.size + 1) { border ->
            var gain = 1f
            for (i in max(0, border - REACH) until min(blocks.size, border + REACH)) gain = min(gain, blocks[i].gain)
            gain
        }
        val smooth = FloatArray(lowest.size) { border ->
            var sum = 0f
            for (i in border - REACH + 1 until border + REACH) sum += if (i in lowest.indices) lowest[i] else 1f
            sum / (2 * REACH - 1)
        }
        for ((i, block) in blocks.withIndex()) {
            if (smooth[i] < 1f || smooth[i + 1] < 1f) change(block.at, block.frames, smooth[i], smooth[i + 1])
        }
    }

    companion object {
        /** Blocks before and after a peak in which the gain moves. */
        const val REACH = 8
    }
}
