package org.plsync.transitions

import kotlin.math.max
import kotlin.math.min

/** Looks at two songs in the ring and makes the plan for the way from one to the other. */
internal class TransitionPlanner(private val rate: Int) {
    private val smart = SmartPlanner(rate)

    /** The song whose end was listened to last, and the beat there. */
    private var heard: BufferedSong? = null
    private var heardBeat: Beat? = null

    /** [ending] is complete, of [next] at least a second is there. Before the ring's place [playedUntil] nothing can change. */
    fun plan(ring: FrameRing, ending: BufferedSong, next: BufferedSong, playedUntil: Long, settings: TransitionSettings): TransitionPlan {
        val endingFrames = ending.end - ending.start
        val shorter = min(ending.length(), next.length())
        if (shorter < SHORT_SECONDS * rate) return plainPlan(TransitionReason.TOO_SHORT, rate, endingFrames)

        val pair = next.info.pair
        val opening = findOpening(next.levels, pair.startingGainDb?.let { REPLAY_GAIN_DB - it })
        val skip = max(0, opening.firstSound - (KEPT_SILENCE * rate).toLong())
        val nextFrames = next.framesIn(ring.end) - skip - if (next.isComplete) 0 else rate
        val longest = if (settings.mode == TransitionMode.FADE) 12 else 8
        val limits = PlanLimits(
            earliest = min(playedUntil - ending.start + rate / 5, endingFrames),
            overlap = max(0, minOf(longest.toLong() * rate, shorter / 4, nextFrames)),
        )
        if (settings.mode == TransitionMode.FADE) return fadePlan(ending.ending, opening, limits, rate, settings.fadeSeconds)

        val startGain = startGain(ending.ending, opening, next.levels, skip, pair)
        return smart.plan(ending.ending, opening, limits, startGain) {
            listenToEnd(ring, ending)
            val until = min(next.framesIn(ring.end), opening.firstSound + BEAT_SECONDS * rate)
            BeatPair(heardBeat, beatOf(ring, next.start, opening.firstSound, until))
        }
    }

    /**
     * Finds the beat at the end of a song. That is half of the work for a plan and can be done while the next song is
     * still on its way. Does nothing the second time.
     */
    fun listenToEnd(ring: FrameRing, ending: BufferedSong) {
        if (heard === ending) return
        heard = ending
        heardBeat = null
        if (ending.ending.kind == EndingKind.SUDDEN_STOP || ending.ending.kind == EndingKind.SILENT) return
        val until = ending.ending.audibleEnd
        heardBeat = beatOf(ring, ending.start, max(ring.start - ending.start, until - BEAT_SECONDS * rate), until)
    }

    /** Lets go of the last song. */
    fun forget() {
        heard = null
    }

    private fun beatOf(ring: FrameRing, song: Long, from: Long, until: Long): Beat? {
        if (until <= from) return null
        val onsets = findOnsets(rate, from, (until - from).toInt()) { at, to, count -> ring.read(song + at, to, count) }
        return findBeat(onsets, rate)
    }

    private companion object {
        /** Jingles and interludes shorter than this are left as they are. */
        const val SHORT_SECONDS = 12

        /** More doesn't make a beat any clearer. */
        const val BEAT_SECONDS = 12

        /** The loudness ReplayGain 2 brings every song to. */
        const val REPLAY_GAIN_DB = -18f
    }
}
