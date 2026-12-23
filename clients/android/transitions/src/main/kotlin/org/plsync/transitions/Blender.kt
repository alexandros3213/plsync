package org.plsync.transitions

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/** A correction of loudness that disappears by itself: [startDb] when the song sets in, nothing after [frames] frames. */
internal class GainGlide(private val startDb: Float, private val frames: Long) {
    fun at(frame: Long): Float =
        if (frame >= frames || startDb == 0f) 1f else dbToGain(startDb * (1 - max(0, frame).toFloat() / frames))
}

/**
 * Carries out a [TransitionPlan]: mixes the end of one song into the start of the next. The result takes the place of
 * the next song's first frames in the ring, so that playing stays a simple matter of reading on.
 */
internal class Blender(private val ring: FrameRing, private val rate: Int) {
    private val blockFrames = rate / 100

    /**
     * [ending] and [next] are the places of the two songs' first frames in the ring; the next song follows directly
     * after the ending one, and is there until [until]. Returns the frame of the next song from which on nothing was
     * changed (but [glide] still has to be applied there).
     */
    fun blend(ending: Long, next: Long, until: Long, plan: TransitionPlan, glide: GainGlide): Long {
        val together = plan.overlap > 0
        // the limiter needs some room on both sides to get in and out without being heard
        val margin = if (together) (2L * Limiter.REACH + 1) * blockFrames else 0
        val nextAt = next + plan.skip - plan.enterAt // from a frame of the ending song to the ring place of the next song
        val from = max(ring.start - ending, min(plan.fadeOutFrom, plan.enterAt - margin))
        val to = min(max(plan.leaveAt + margin, plan.enterAt + plan.fadeIn), until - nextAt)

        val endingPart = Part(ring, ending, next, if (plan.bassSwap > 0) LowBand(rate) else null)
        val nextPart = Part(ring, next, until, if (plan.nextBassWaits) LowBand(rate) else null)
        endingPart.start(ending + from)
        nextPart.start(nextAt + plan.enterAt)
        val limiter = Limiter()
        val mix = FloatArray(blockFrames * STEREO)

        var at = from
        while (at < to) {
            val stop = min(at + blockFrames, borderAfter(at, plan, to))
            val count = (stop - at).toInt()
            mix.fill(0f)
            var alone = 0f
            if (at < plan.leaveAt) {
                alone = endingPart.addTo(
                    mix, count, endingGain(plan, at), endingGain(plan, stop), endingBass(plan, at), endingBass(plan, stop),
                )
            }
            if (at >= plan.enterAt) {
                val frame = at - plan.enterAt
                alone = max(
                    alone,
                    nextPart.addTo(
                        mix, count, nextGain(plan, at) * glide.at(frame), nextGain(plan, stop) * glide.at(frame + count),
                        nextBass(plan, at), nextBass(plan, stop),
                    ),
                )
            }
            limiter.look(at, count, peak(mix, count), alone)
            ring.write(place(at, plan, ending, nextAt), mix, count)
            at = stop
        }
        limiter.apply { frame, count, gainFrom, gainTo ->
            val place = place(frame, plan, ending, nextAt)
            ring.read(place, mix, count)
            ramp(mix, count, gainFrom, gainTo)
            ring.write(place, mix, count)
        }
        return plan.skip + max(0, to - plan.enterAt)
    }

    /** Blocks end where something begins or ends, so that every gain is exact there. */
    private fun borderAfter(at: Long, plan: TransitionPlan, to: Long): Long = when {
        at < plan.enterAt -> plan.enterAt
        at < plan.leaveAt -> plan.leaveAt
        else -> to
    }

    private fun place(at: Long, plan: TransitionPlan, ending: Long, nextAt: Long) =
        if (at < plan.enterAt) ending + at else nextAt + at

    private fun endingGain(plan: TransitionPlan, at: Long): Float {
        val x = progress(at, plan.fadeOutFrom, plan.leaveAt - plan.fadeOutFrom)
        val gain = cos(x * PI / 2)
        return (if (plan.fadeOutShape == FadeShape.GENTLE) gain * gain else gain).toFloat()
    }

    private fun nextGain(plan: TransitionPlan, at: Long): Float = rise(progress(at, plan.enterAt, plan.fadeIn))

    private fun endingBass(plan: TransitionPlan, at: Long): Float =
        if (plan.bassSwap == 0L) 1f else cos(progress(at, plan.bassSwapFrom, plan.bassSwap) * PI / 2).toFloat()

    private fun nextBass(plan: TransitionPlan, at: Long): Float =
        if (!plan.nextBassWaits) 1f else rise(progress(at, plan.bassSwapFrom, plan.bassSwap))

    private fun rise(x: Double): Float = if (x >= 1) 1f else sin(x * PI / 2).toFloat()

    private fun progress(at: Long, from: Long, length: Long): Double =
        if (length == 0L) (if (at < from) 0.0 else 1.0) else ((at - from).toDouble() / length).coerceIn(0.0, 1.0)
}

/** One of the two songs on its way into the mix. Only reads the ring, always a little ahead of what is written. */
private class Part(private val ring: FrameRing, private val from: Long, private val until: Long, private val bass: LowBand?) {
    private var at = 0L
    private var samples = FloatArray(0)
    private var ahead = FloatArray(0)

    fun start(place: Long) {
        at = place
        if (bass == null) return
        val warmUp = FloatArray(2 * bass.ahead * STEREO)
        read(place - bass.ahead, warmUp, 2 * bass.ahead)
        for (i in 0 until 2 * bass.ahead) bass.put(warmUp[STEREO * i], warmUp[STEREO * i + 1])
    }

    /** Adds the next frames to [mix], with gains that change evenly over them. Returns their own peak. */
    fun addTo(mix: FloatArray, count: Int, gainFrom: Float, gainTo: Float, bassFrom: Float, bassTo: Float): Float {
        if (samples.size < count * STEREO) {
            samples = FloatArray(count * STEREO)
            ahead = FloatArray(count * STEREO)
        }
        read(at, samples, count)
        if (bass != null) read(at + bass.ahead, ahead, count)
        at += count
        var peak = 0f
        for (i in 0 until count) {
            val x = i.toFloat() / count
            val gain = if (gainFrom == gainTo) gainTo else gainFrom + x * (gainTo - gainFrom)
            var left = samples[STEREO * i]
            var right = samples[STEREO * i + 1]
            if (bass != null) {
                bass.put(ahead[STEREO * i], ahead[STEREO * i + 1])
                val less = 1 - (bassFrom + x * (bassTo - bassFrom))
                left -= less * bass.left
                right -= less * bass.right
            }
            left *= gain
            right *= gain
            peak = max(peak, max(abs(left), abs(right)))
            mix[STEREO * i] += left
            mix[STEREO * i + 1] += right
        }
        return peak
    }

    /** Beyond its own ends a song is silent, whatever the ring has there. */
    private fun read(place: Long, to: FloatArray, count: Int) {
        ring.read(place, to, count)
        val before = (from - place).coerceIn(0, count.toLong()).toInt()
        val after = (until - place).coerceIn(0, count.toLong()).toInt()
        to.fill(0f, 0, before * STEREO)
        to.fill(0f, after * STEREO, count * STEREO)
    }
}

internal fun peak(frames: FloatArray, count: Int): Float {
    var peak = 0f
    for (i in 0 until count * STEREO) peak = max(peak, abs(frames[i]))
    return peak
}

/** Multiplies by a gain that changes evenly from the first frame to the one after the last. */
internal fun ramp(frames: FloatArray, count: Int, from: Float, to: Float) {
    if (from == 1f && to == 1f) return
    for (i in 0 until count) {
        val gain = from + i.toFloat() / count * (to - from)
        frames[STEREO * i] *= gain
        frames[STEREO * i + 1] *= gain
    }
}
