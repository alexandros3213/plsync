package org.plsync.transitions

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.tan

/**
 * How loud a song is over time: one value per 10 ms, measured while the audio comes in, so that at the end of a
 * song nothing is left to compute. Keeps the last three minutes.
 */
internal class LevelTrack(private val sampleRate: Int) {
    /** Frames per value. */
    val block = sampleRate / PER_SECOND

    /** Values since the song's first frame, and the oldest one that is still kept. */
    var size = 0
        private set
    val first: Int get() = max(0, size - KEPT)

    private val ear = EarFilter(sampleRate)
    private var powers = FloatArray(INITIAL)
    private var peaks = FloatArray(INITIAL)
    private var inBlock = 0
    private var power = 0.0
    private var peak = 0f

    fun add(frames: FloatArray, from: Int, count: Int) {
        for (i in from until from + count) {
            val left = frames[STEREO * i]
            val right = frames[STEREO * i + 1]
            power += ear.power(left, right)
            peak = max(peak, max(abs(left), abs(right)))
            if (++inBlock == block) store()
        }
    }

    /** The song is over: also counts the last few frames. */
    fun finish() {
        if (inBlock > 0) store()
    }

    fun peak(at: Int): Float = peaks[at % KEPT]

    /** Loudness of the values [from] until [until], in dB. */
    fun level(from: Int, until: Int): Float = powerToDb(meanPower(from, until))

    /** Loudness of [width] values around [at], but only of those before [limit]. */
    fun levelAround(at: Int, width: Int, limit: Int = size): Float = level(at - width / 2, min(at - width / 2 + width, limit))

    /**
     * How loud the music itself is between two values: pauses and quiet passages don't count, as in the loudness
     * standard EBU R 128 (parts of 400 ms, nothing below -70 dB, nothing 10 dB below the average of the rest).
     */
    fun loudness(from: Int, until: Int): Float {
        val start = max(from, first)
        val parts = (start..until - PART step PART).map { meanPower(it, it + PART) }.ifEmpty { listOf(meanPower(start, until)) }
        val heard = parts.filter { it > dbToPower(-70f) }.ifEmpty { return NOTHING_DB }
        val gate = heard.average() / 10
        return powerToDb(heard.filter { it >= gate }.average())
    }

    private fun meanPower(from: Int, until: Int): Double {
        val start = max(from, first)
        val end = min(until, size)
        if (end <= start) return 0.0
        var sum = 0.0
        for (i in start until end) sum += powers[i % KEPT]
        return sum / (end - start)
    }

    private fun store() {
        if (size == powers.size && size < KEPT) {
            powers = powers.copyOf(min(2 * size, KEPT))
            peaks = peaks.copyOf(powers.size)
        }
        powers[size % KEPT] = (power / inBlock).toFloat()
        peaks[size % KEPT] = peak
        size++
        inBlock = 0
        power = 0.0
        peak = 0f
    }

    companion object {
        const val PER_SECOND = 100
        private const val KEPT = 180 * PER_SECOND
        private const val INITIAL = 1024

        /** 400 ms. */
        private const val PART = 40
    }
}

/**
 * Weighs the sound as the ear does (the K-weighting of ITU-R BS.1770, which LUFS and ReplayGain 2 are based on):
 * deep bass counts less, voices and cymbals a little more. Without it, a bass drum would decide everything.
 */
private class EarFilter(sampleRate: Int) {
    private val head: DoubleArray
    private val bass: DoubleArray
    private val left = DoubleArray(4)
    private val right = DoubleArray(4)

    init {
        // the standard's two filters: a shelf of +4 dB above 1.7 kHz, and a high pass at 38 Hz
        var k = tan(PI * 1681.9744509555 / sampleRate)
        val q = 0.7071752369554
        val high = 10.0.pow(3.99984385397 / 20)
        val mid = high.pow(0.4996667741545)
        var norm = 1 + k / q + k * k
        head = doubleArrayOf(
            (high + mid * k / q + k * k) / norm, 2 * (k * k - high) / norm, (high - mid * k / q + k * k) / norm,
            2 * (k * k - 1) / norm, (1 - k / q + k * k) / norm,
        )
        k = tan(PI * 38.1354708761 / sampleRate)
        val q2 = 0.5003270373239
        norm = 1 + k / q2 + k * k
        bass = doubleArrayOf(1.0, -2.0, 1.0, 2 * (k * k - 1) / norm, (1 - k / q2 + k * k) / norm)
    }

    /** The power of one frame, both sides together. */
    fun power(l: Float, r: Float): Double {
        val a = run(bass, left, 2, run(head, left, 0, l.toDouble()))
        val b = run(bass, right, 2, run(head, right, 0, r.toDouble()))
        return a * a + b * b
    }

    private fun run(filter: DoubleArray, state: DoubleArray, at: Int, x: Double): Double {
        val y = filter[0] * x + state[at]
        state[at] = filter[1] * x - filter[3] * y + state[at + 1]
        state[at + 1] = filter[2] * x - filter[4] * y
        return y
    }
}
