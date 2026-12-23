package org.plsync.transitions

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * The filter behind [Resampler]: a low pass (sinc under a Kaiser window), sampled at [phases] positions between
 * two input frames. Row p holds the weights of the [taps] input frames around an output frame that falls p / phases
 * of the way from one input frame to the next. One more row is stored, so the row after the last one exists.
 */
internal class SincTable(inRate: Int, outRate: Int, val phases: Int) {
    /** Input frames on each side of an output frame. */
    val half: Int
    val taps: Int
    val weights: FloatArray

    init {
        // Going up, the ear can't hear what the soft edge of the filter lets through (it lies above 20 kHz). Going
        // down it would fold back into the music: a longer filter, and all of its edge below the new limit.
        val goingDown = inRate > outRate
        half = if (goingDown) 48 * inRate / outRate + 1 else 32
        taps = 2 * half
        val edge = (REJECTION_DB - 7.95) / (14.36 * taps)
        val cutoff = if (goingDown) 0.5 * outRate / inRate - edge / 2 else 0.5
        weights = FloatArray((phases + 1) * taps)
        val row = DoubleArray(taps)
        for (phase in 0..phases) {
            var sum = 0.0
            for (tap in 0 until taps) {
                val distance = tap - half + 1 - phase.toDouble() / phases
                row[tap] = sinc(2 * cutoff * distance) * kaiser(distance / half)
                sum += row[tap]
            }
            // every row adds up to exactly 1, or a steady signal would get a faint tone
            for (tap in 0 until taps) weights[phase * taps + tap] = (row[tap] / sum).toFloat()
        }
    }

    private fun sinc(x: Double): Double = if (abs(x) < 1e-9) 1.0 else sin(PI * x) / (PI * x)

    private fun kaiser(x: Double): Double =
        if (abs(x) >= 1) 0.0 else bessel(BETA * sqrt(max(0.0, 1 - x * x))) / bessel(BETA)

    /** The modified Bessel function of order zero, by its power series. */
    private fun bessel(x: Double): Double {
        var term = 1.0
        var sum = 1.0
        var n = 1
        while (term > sum * 1e-12) {
            term *= (x / (2 * n)) * (x / (2 * n))
            sum += term
            n++
        }
        return sum
    }

    private companion object {
        /** How far down everything beyond the limit is. 16-bit music has its own noise at about -98 dB. */
        const val REJECTION_DB = 90.0
        const val BETA = 0.1102 * (REJECTION_DB - 8.7)
    }
}
