package org.plsync.transitions

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** A steady beat: at frame [first] of its song, and every [period] frames before and after it. */
internal class Beat(val first: Double, val period: Double, private val rate: Int) {
    val perMinute: Double get() = 60 * rate / period

    /** The beat closest to [frame]. */
    fun closestTo(frame: Double): Double = first + Math.rint((frame - first) / period) * period

    /** The first beat at or after [frame]. */
    fun from(frame: Double): Double = first + ceil((frame - first) / period) * period
}

/**
 * Finds the beat of a few seconds of music, or null when there is none to be sure of.
 *
 * For every tempo from 70 to 180 the curve of [Onsets] is wound up like a string around a wheel of that length: at
 * the right tempo all the beats come to lie on top of each other. A wrong beat sounds worse than none, so it has to
 * stand out clearly, and both halves of the music have to agree on it.
 */
internal fun findBeat(onsets: Onsets, rate: Int): Beat? {
    val curve = softened(onsets.values)
    val perSecond = rate.toDouble() / onsets.step
    if (curve.size < MIN_SECONDS * perSecond) return null
    val average = curve.average()
    val spread = sqrt(curve.sumOf { (it - average) * (it - average) } / curve.size)
    if (spread < 1e-6) return null

    var best = Wheel(0.0, 0.0, 0.0)
    var period = 60 * perSecond / FASTEST
    while (period <= 60 * perSecond / SLOWEST) {
        val found = wind(curve, period, 0, curve.size)
        if (found.score > best.score) best = found
        period *= 1.002
    }
    best = refine(curve, best)

    val beats = curve.size / best.period
    val standsOut = (best.height - average) / (spread / sqrt(beats))
    if (standsOut < SURE || best.height < STRONG) return null
    // a tempo that changes, or a chance hit, puts the two halves in different places
    val middle = curve.size / 2
    val early = wind(curve, best.period, 0, middle).phase
    val late = wind(curve, best.period, middle, curve.size).phase
    if (abs(distance(early, late, best.period)) > AGREE_SECONDS * perSecond) return null
    return Beat(onsets.from + best.phase * onsets.step, best.period * onsets.step, rate)
}

/** One way to wind up the curve: [height] is the average on the beat, [score] also looks between the beats. */
private class Wheel(val period: Double, val phase: Double, val score: Double, val height: Double = 0.0)

private fun wind(curve: FloatArray, period: Double, from: Int, until: Int): Wheel {
    val sums = DoubleArray(PLACES)
    val counts = IntArray(PLACES)
    val turn = PLACES / period
    var place = (from / period % 1) * PLACES
    for (i in from until until) {
        val at = min(place.toInt(), PLACES - 1)
        sums[at] += curve[i]
        counts[at]++
        place += turn
        if (place >= PLACES) place -= PLACES
    }
    // a beat may fall on the border between two places
    val heights = DoubleArray(PLACES) {
        val next = (it + 1) % PLACES
        (sums[it] + sums[next]) / max(1, counts[it] + counts[next])
    }
    var best = 0
    var score = -1.0
    for (i in heights.indices) {
        // at half the real tempo every second beat would lie in the middle: that costs points
        val value = heights[i] - 0.5 * heights[(i + PLACES / 2) % PLACES]
        if (value > score) {
            score = value
            best = i
        }
    }
    return Wheel(period, (best + 1) / turn, score, heights[best])
}

/** The search went in steps of 0.2 %; this finds the tempo and the place of the beat between those steps. */
private fun refine(curve: FloatArray, rough: Wheel): Wheel {
    var best = rough
    var height = 0.0
    for (p in -8..8) for (s in -12..12) {
        val period = rough.period * (1 + p * 0.0002)
        val phase = rough.phase + s * 0.25
        var sum = 0.0
        var beats = 0
        var at = phase
        while (at < curve.size - 1) {
            if (at >= 0) {
                val i = at.toInt()
                sum += curve[i] + (at - i) * (curve[i + 1] - curve[i])
                beats++
            }
            at += period
        }
        if (beats > 0 && sum / beats > height) {
            height = sum / beats
            best = Wheel(period, phase, rough.score, height)
        }
    }
    return best
}

/** Real beats are some milliseconds off, so each one is made a little wider. */
private fun softened(values: FloatArray): FloatArray = FloatArray(values.size) {
    val before = values[max(0, it - 1)]
    val after = values[min(values.size - 1, it + 1)]
    (before + 2 * values[it] + after) / 4
}

/** From [a] to [b] on a wheel of [period], the short way. */
private fun distance(a: Double, b: Double, period: Double): Double {
    val d = b - a
    return d - (d / period).roundToInt() * period
}

/** Places on the wheel; one is about 10 ms wide. */
private const val PLACES = 48
private const val SLOWEST = 70.0
private const val FASTEST = 180.0
private const val MIN_SECONDS = 4
private const val AGREE_SECONDS = 0.025

/** How clearly a beat must stand out from chance. Noise and hits without a rhythm reach 8, a drummer 17 and more. */
private const val SURE = 10.0

/** How strong it must be. Held notes that rub against each other pulse too, very evenly, but only up to 6; drums reach 40. */
private const val STRONG = 25.0
