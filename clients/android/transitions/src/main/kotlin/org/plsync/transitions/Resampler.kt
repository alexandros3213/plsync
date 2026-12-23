package org.plsync.transitions

import kotlin.math.min

/**
 * Changes the sample rate of stereo audio, frame by frame as it comes in.
 *
 * The filter's own delay is taken out: output frame n is the input at the time n / outRate, and N input frames give
 * exactly ceil(N * outRate / inRate) frames. So lengths and positions stay right to the sample.
 */
internal class Resampler(val inRate: Int, val outRate: Int, private val out: FrameSink) {
    // one output frame is `down / up` input frames after the one before it
    private val up: Int
    private val down: Int
    private val table: SincTable
    private val half: Int

    /** The input that is still needed; `held` frames, the first one being input frame number `first`. */
    private val input: FloatArray
    private var held = 0
    private var first = 0L
    private var received = 0L

    /** The next output frame lies `part / up` after input frame `whole`. */
    private var whole = 0L
    private var part = 0

    private val output = FloatArray(BLOCK * STEREO)
    private var ready = 0

    init {
        val common = gcd(inRate, outRate)
        up = outRate / common
        down = inRate / common
        // odd pairs of rates would need a huge table: 1024 rows, and the values in between by interpolation
        table = SincTable(inRate, outRate, min(up, MAX_PHASES))
        half = table.half
        input = FloatArray((table.taps + BLOCK) * STEREO)
        reset()
    }

    /** Output frames that belong to the input so far, but still wait for the input after it. */
    val owed: Int
        get() {
            val left = received * up - (whole * up + part)
            return if (left <= 0) 0 else ((left + down - 1) / down).toInt()
        }

    fun put(frames: FloatArray, count: Int) {
        var at = 0
        while (at < count) {
            val n = min(count - at, BLOCK)
            take(frames, at, n)
            at += n
        }
    }

    /** The song is over: gives out the last frames, and starts anew for the next song. */
    fun finish() {
        val end = received
        var silence = half
        while (silence > 0) {
            val n = min(silence, BLOCK)
            hold(null, 0, n)
            silence -= n
            produce(end)
        }
        flushOutput()
        reset()
    }

    fun reset() {
        // the filter looks back: there is silence before the first frame
        input.fill(0f)
        held = half - 1
        first = -(half - 1).toLong()
        received = 0
        whole = 0
        part = 0
        ready = 0
    }

    private fun take(frames: FloatArray, from: Int, count: Int) {
        hold(frames, from, count)
        received += count
        produce(Long.MAX_VALUE)
        flushOutput()
    }

    private fun hold(frames: FloatArray?, from: Int, count: Int) {
        // forget what no later output frame looks at
        val old = (whole - half + 1 - first).toInt()
        if (old > 0) {
            System.arraycopy(input, old * STEREO, input, 0, (held - old) * STEREO)
            held -= old
            first += old
        }
        if (frames != null) System.arraycopy(frames, from * STEREO, input, held * STEREO, count * STEREO)
        else input.fill(0f, held * STEREO, (held + count) * STEREO)
        held += count
    }

    /** Every output frame before the input frame [end] whose surroundings are complete. */
    private fun produce(end: Long) {
        val taps = table.taps
        val weights = table.weights
        while (whole < end && whole + half < first + held) {
            val from = (whole - half + 1 - first).toInt() * STEREO
            var left = 0f
            var right = 0f
            if (up == table.phases) {
                var w = part * taps
                var i = from
                val stop = from + taps * STEREO
                while (i < stop) {
                    val weight = weights[w++]
                    left += weight * input[i]
                    right += weight * input[i + 1]
                    i += STEREO
                }
            } else {
                val exact = part.toDouble() / up * table.phases
                val row = exact.toInt()
                val between = (exact - row).toFloat()
                var w = row * taps
                var i = from
                val stop = from + taps * STEREO
                while (i < stop) {
                    val weight = weights[w] + between * (weights[w + taps] - weights[w])
                    w++
                    left += weight * input[i]
                    right += weight * input[i + 1]
                    i += STEREO
                }
            }
            output[ready * STEREO] = left
            output[ready * STEREO + 1] = right
            if (++ready == BLOCK) flushOutput()
            part += down
            whole += part / up
            part %= up
        }
    }

    private fun flushOutput() {
        if (ready > 0) out.put(output, ready)
        ready = 0
    }

    private companion object {
        const val BLOCK = 1024
        const val MAX_PHASES = 1024

        tailrec fun gcd(a: Int, b: Int): Int = if (b == 0) a else gcd(b, a % b)
    }
}
