package org.plsync.transitions

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** What a plan has to keep to, in frames. */
internal class PlanLimits(
    /** What comes before this frame of the ending song is already on its way to the speaker. */
    val earliest: Long,
    /** The longest time both songs may be heard together. */
    val overlap: Long,
)

/** The beats of the ending song's last seconds and of the next song's first ones, where there are any. */
internal class BeatPair(val ending: Beat?, val next: Beat?)

/**
 * Decides how one song turns into the next, the way a good radio host would:
 *
 * - A song that fades or rings out keeps its own ending. The next one starts when it is about 10 dB down, which is
 *   when the ear lets go of it.
 * - After a sudden stop there is a short breath and no overlap: the stop is part of the song.
 * - A quiet intro may already begin under the end of the song before, but its first loud moment never meets a loud song.
 * - A song that is cut off while it still plays goes down first. Only when both songs have the same beat they are mixed.
 */
internal class SmartPlanner(private val rate: Int) {

    /** [beats] is only asked when the beat matters, because finding it is most of the work. */
    fun plan(
        ending: SongEnding,
        opening: SongOpening,
        limits: PlanLimits,
        startGainDb: Float,
        beats: () -> BeatPair,
    ): TransitionPlan {
        val draft = Draft(ending, opening)
        when (ending.kind) {
            EndingKind.SILENT -> draft.reason = TransitionReason.SILENCE
            EndingKind.SUDDEN_STOP -> afterStop(draft)
            EndingKind.FADE_OUT, EndingKind.RINGING_OUT -> underFall(draft)
            EndingKind.RUNNING -> overRunning(draft, limits)
        }
        draft.keepTo(limits)

        var beatPair: BeatPair? = null
        if (draft.leave > draft.enter && opening.kind != OpeningKind.SILENT && ending.kind != EndingKind.SUDDEN_STOP) {
            beatPair = beats()
            val mixed = ending.kind == EndingKind.RUNNING && opening.kind == OpeningKind.STRAIGHT &&
                mixOnBeat(draft, beatPair, limits)
            if (!mixed) {
                meetBeat(draft, beatPair, limits)
                partBeats(draft, beatPair)
            }
        }
        leaveQuietly(draft)
        swapBass(draft)
        return draft.toPlan(startGainDb, beatPair)
    }

    /** The stop is followed by a breath: what is left of the silence on both sides, 150 ms at most. */
    private fun afterStop(draft: Draft) {
        draft.reason = TransitionReason.SUDDEN_STOP
        draft.leave = draft.end
        draft.enter = draft.end
        // a quiet intro is already there when the song stops, so there is no hole
        if (draft.slow) draft.enter = draft.ending.audibleEnd - min(draft.rise / 2, seconds(2.0)) - draft.lead
    }

    /** The song goes down by itself, and the next one starts into that. */
    private fun underFall(draft: Draft) {
        val ringing = draft.ending.kind == EndingKind.RINGING_OUT
        draft.reason = if (ringing) TransitionReason.RINGING_OUT else TransitionReason.FADE_OUT
        // the last chord gets a moment of its own, also when it dies away quickly
        val meet = max(draft.ending.below(LET_GO_DB), draft.ending.below(3f) + seconds(0.4))
        draft.enter = meet - draft.lead
        if (draft.slow) draft.enter -= min(draft.rise * 7 / 10, seconds(3.0))
        draft.leave = draft.end
    }

    /** The song is cut off while it plays, so it has to be faded. */
    private fun overRunning(draft: Draft, limits: PlanLimits) {
        draft.leave = draft.end
        val room = max(0, draft.end - limits.earliest)
        if (draft.slow && draft.rise >= seconds(2.5)) {
            // the whole fade fits under the intro
            val overlap = min(min(draft.rise, seconds(5.0)), min(limits.overlap, room))
            draft.reason = TransitionReason.CROSSFADE
            draft.enter = draft.end - overlap
            draft.fadeFrom = draft.enter
            draft.fadeIn = min(overlap / 2, seconds(0.5))
        } else {
            // the song steps back, and the first loud moment of the next one comes when it is 9 dB down
            val intro = draft.lead + if (draft.slow) draft.rise else 0
            val fade = min(min(seconds(4.5), room), max(0, limits.overlap - intro) * 5 / 2)
            draft.reason = TransitionReason.STEP_BACK
            draft.shape = FadeShape.GENTLE
            draft.fadeFrom = draft.end - fade
            draft.enter = draft.end - fade * 2 / 5 - intro
        }
    }

    /** Two running songs with the same beat are mixed over whole beats, each beat on a beat. False if that can't be. */
    private fun mixOnBeat(draft: Draft, beats: BeatPair, limits: PlanLimits): Boolean {
        val ending = beats.ending ?: return false
        val next = beats.next ?: return false
        if (abs(tempoRatio(ending, next) - 1) > 0.015) return false
        // four, eight or twelve beats: 2.3 to 5 seconds
        val room = min(min(limits.overlap, draft.end - limits.earliest), seconds(5.0))
        val length = (room / ending.period).toInt() / 4 * 4 * ending.period
        if (length <= 0) return false
        // the beats meet in the middle, where both songs are equally loud; from there they drift apart both ways
        val firstBeat = next.from((draft.opening.firstSound - seconds(0.03)).toDouble())
        val middleBeat = next.closestTo(firstBeat + length / 2) - draft.skip
        var meet = ending.closestTo(draft.end - length + middleBeat)
        if (meet - middleBeat + length > draft.end) meet -= ending.period
        val enter = (meet - middleBeat).toLong()
        if (enter < limits.earliest) return false
        draft.reason = TransitionReason.SAME_BEAT
        draft.shape = FadeShape.EQUAL_POWER
        draft.enter = enter
        draft.leave = enter + length.toLong()
        draft.fadeFrom = enter
        draft.fadeIn = length.toLong()
        return true
    }

    /** If the tempos fit, moves the next song by up to half a beat, so that its beats fall on those of the ending one. */
    private fun meetBeat(draft: Draft, beats: BeatPair, limits: PlanLimits) {
        val ending = beats.ending ?: return
        val next = beats.next ?: return
        if (abs(tempoRatio(ending, next) - 1) > 0.04) return
        val beat = next.from((draft.opening.firstSound - seconds(0.03)).toDouble()) - draft.skip + draft.enter
        // when one song has twice the tempo, the beats of the faster one count
        val grid = if (next.period < 0.75 * ending.period) ending.period / 2 else ending.period
        val shift = (ending.first + Math.rint((beat - ending.first) / grid) * grid - beat).toLong()
        val enter = draft.enter + shift
        val tooLoud = draft.reason != TransitionReason.STEP_BACK && draft.ending.depthAt(enter + draft.lead) < LET_GO_DB - 4
        if (enter < limits.earliest || draft.leave - enter !in 0..limits.overlap || tooLoud && !draft.slow) return
        draft.enter = enter
        draft.beatShift = shift
    }

    /** Two beats that run against each other are the worst part of a crossfade: then the ending song leaves sooner. */
    private fun partBeats(draft: Draft, beats: BeatPair) {
        if (draft.ending.kind != EndingKind.FADE_OUT) return
        val ending = beats.ending ?: return
        val next = beats.next ?: return
        val apart = abs(tempoRatio(ending, next) - 1)
        val start = draft.enter + draft.lead + if (draft.slow) draft.rise else 0
        val together = if (apart <= 0.04 && draft.beatShift != 0L) seconds(0.04 / max(apart, 0.001)) else 0
        draft.leave = min(draft.leave, start + max(together, seconds(2.5)))
    }

    /** Nothing is ever cut off hard: the ending song goes to zero where it leaves. */
    private fun leaveQuietly(draft: Draft) {
        if (draft.fadeFrom < draft.leave) return
        val overlap = draft.leave - draft.enter
        val audible = draft.ending.depthAt(draft.leave - seconds(0.05)) < 30
        draft.shape = FadeShape.GENTLE
        draft.fadeFrom = draft.leave - when {
            audible && overlap > 0 -> min(overlap * 2 / 3, seconds(3.0))
            audible || draft.leave < draft.ending.frames -> seconds(0.02)
            else -> 0
        }
    }

    /** Two bass lines at once are mud. In a long overlap only one song has its low end at a time. */
    private fun swapBass(draft: Draft) {
        val overlap = draft.leave - draft.enter
        // a stop is the last thing the song says: it keeps its bass
        if (overlap < seconds(1.5) || draft.reason == TransitionReason.SUDDEN_STOP) return
        when (draft.reason) {
            TransitionReason.CROSSFADE, TransitionReason.SAME_BEAT -> {
                draft.bassSwap = seconds(0.4)
                draft.bassFrom = draft.enter + overlap / 2 - draft.bassSwap / 2
                draft.nextBassWaits = draft.reason == TransitionReason.SAME_BEAT
            }
            // the next song is there at full level at once, and so is its bass
            else -> {
                draft.bassSwap = seconds(0.3)
                val loud = draft.enter + draft.lead + if (draft.slow) draft.rise else 0
                draft.bassFrom = (loud - draft.bassSwap / 2).coerceIn(draft.enter, draft.leave - draft.bassSwap)
            }
        }
    }

    private fun seconds(value: Double): Long = (value * rate).toLong()

    /** A plan while it is being made. */
    private inner class Draft(val ending: SongEnding, val opening: SongOpening) {
        val slow = opening.kind == OpeningKind.SLOW

        val skip = max(0, opening.firstSound - seconds(KEPT_SILENCE))
        val lead = opening.firstSound - skip
        val end = min(ending.audibleEnd + seconds(KEPT_SILENCE), ending.frames)

        /** From the next song's first sound to its first loud moment. */
        val rise = opening.fullAt - opening.firstSound

        var reason = TransitionReason.SUDDEN_STOP
        var enter = end
        var leave = end
        var fadeFrom = Long.MAX_VALUE
        var shape = FadeShape.GENTLE
        var fadeIn = 0L
        var bassFrom = 0L
        var bassSwap = 0L
        var nextBassWaits = false
        var beatShift = 0L

        fun keepTo(limits: PlanLimits) {
            enter = max(enter, limits.earliest)
            leave = max(leave, enter)
            if (leave - enter > limits.overlap) {
                // a song that goes down by itself may be faded a little sooner; a running one has its own length already
                if (ending.kind == EndingKind.RUNNING || slow) enter = leave - limits.overlap
                else leave = enter + limits.overlap
            }
            if (fadeFrom != Long.MAX_VALUE) fadeFrom = max(fadeFrom, limits.earliest)
        }

        fun toPlan(startGainDb: Float, beats: BeatPair?) = TransitionPlan(
            reason = reason,
            sampleRate = rate,
            enterAt = enter,
            leaveAt = leave,
            skip = skip,
            fadeOutFrom = min(fadeFrom, leave),
            fadeOutShape = shape,
            // a start in the middle of faint noise would click
            fadeIn = if (fadeIn == 0L && skip > 0) min(seconds(0.01), lead) else fadeIn,
            bassSwapFrom = bassFrom,
            bassSwap = bassSwap,
            nextBassWaits = nextBassWaits,
            startGainDb = startGainDb,
            gainGlide = if (startGainDb == 0f) 0 else seconds(GLIDE_SECONDS),
            notes = PlanNotes(
                ending = ending.kind,
                opening = opening.kind,
                cutAtEnd = ending.frames - leave,
                endingTempo = beats?.ending?.perMinute,
                nextTempo = beats?.next?.perMinute,
                beatShift = beatShift,
            ),
        )
    }

    companion object {
        /** How long a correction of the next song's loudness takes to disappear. */
        const val GLIDE_SECONDS = 8.0

        /** 10 dB down is half as loud to the ear. */
        private const val LET_GO_DB = 10f

        /** The tempo of [next] as a multiple of that of [ending]; half and double tempo count as the same. */
        private fun tempoRatio(ending: Beat, next: Beat): Double {
            val ratio = ending.period / next.period
            return listOf(ratio, ratio * 2, ratio / 2).minBy { abs(it - 1) }
        }
    }
}
