package org.plsync.transitions

import kotlin.math.PI
import kotlin.math.roundToInt

/**
 * Splits off the bass of a song, everything below about 180 Hz.
 *
 * Usual filters shift the bass against the rest, which could be heard when both come back together. This one is four
 * moving averages in a row: perfectly symmetric, so a song minus its bass plus its bass is the song again. The price
 * is that it has to look [ahead] frames into the future, which is no problem here.
 */
internal class LowBand(rate: Int) {
    private val length = (rate / (PI * SPLIT_HZ) / 2).roundToInt() * 2 + 1
    private val history = Array(STAGES) { FloatArray(length * STEREO) }
    private val sums = DoubleArray(STAGES * STEREO)
    private var at = 0

    /** The bass that comes out belongs to the frame that went in this many frames ago. */
    val ahead = STAGES * (length - 1) / 2

    var left = 0f
        private set
    var right = 0f
        private set

    fun put(newLeft: Float, newRight: Float) {
        var l = newLeft
        var r = newRight
        for (stage in 0 until STAGES) {
            val old = history[stage]
            val sum = stage * STEREO
            sums[sum] += l.toDouble() - old[at]
            sums[sum + 1] += r.toDouble() - old[at + 1]
            old[at] = l
            old[at + 1] = r
            l = (sums[sum] / length).toFloat()
            r = (sums[sum + 1] / length).toFloat()
        }
        at += STEREO
        if (at == length * STEREO) at = 0
        left = l
        right = r
    }

    private companion object {
        const val SPLIT_HZ = 180
        const val STAGES = 4
    }
}
