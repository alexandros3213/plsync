package org.plsync.transitions

import kotlin.math.max
import kotlin.math.min

/** One song after the other, without touching either: the last frame of one is followed by the first of the next. */
internal fun plainPlan(reason: TransitionReason, rate: Int, endingFrames: Long) =
    TransitionPlan(reason, rate, enterAt = endingFrames, leaveAt = endingFrames)

/** The same fade for every pair, as in [TransitionMode.FADE]. Only the silence between the songs is cut first. */
internal fun fadePlan(ending: SongEnding, opening: SongOpening, limits: PlanLimits, rate: Int, seconds: Float): TransitionPlan {
    val skip = max(0, opening.firstSound - (KEPT_SILENCE * rate).toLong())
    val end = max(ending.audibleEnd, min(limits.earliest, ending.frames))
    val overlap = min((seconds.coerceIn(1f, 12f) * rate).toLong(), min(limits.overlap, max(0, end - limits.earliest)))
    return TransitionPlan(
        reason = TransitionReason.FIXED_FADE,
        sampleRate = rate,
        enterAt = end - overlap,
        leaveAt = end,
        skip = skip,
        fadeOutFrom = end - overlap,
        fadeOutShape = FadeShape.EQUAL_POWER,
        fadeIn = overlap,
        notes = PlanNotes(ending.kind, opening.kind, cutAtEnd = ending.frames - end),
    )
}

/**
 * How much louder or quieter than the file the next song starts, in dB, when the two differ a lot. Up to 3 dB of
 * difference is normal between songs and stays. [levels] are those of the next song: made louder, it must not clip.
 */
internal fun startGain(ending: SongEnding, opening: SongOpening, levels: LevelTrack, skip: Long, pair: SongPair): Float {
    val endingGain = pair.endingGainDb
    val startingGain = pair.startingGainDb
    val louder = when {
        // ReplayGain says how much a song has to be turned up: the louder song has the smaller number
        endingGain != null && startingGain != null -> endingGain - startingGain
        ending.loudness <= NOTHING_DB || opening.loudness <= NOTHING_DB -> 0f
        else -> opening.loudness - ending.loudness
    }
    if (louder > 3) return -min(louder - 3, MOST_DB)
    if (louder >= -3) return 0f
    var gain = min(-louder - 3, MOST_DB)
    val start = (skip / levels.block).toInt()
    val glide = (SmartPlanner.GLIDE_SECONDS * LevelTrack.PER_SECOND).toInt()
    for (i in 0 until min(glide, levels.size - start)) {
        val left = 1 - i.toFloat() / glide
        gain = min(gain, -gainToDb(levels.peak(start + i)) / left)
    }
    return max(0f, gain)
}

/** Seconds of silence that stay before the first and after the last sound. Cut any closer, they would seem clipped. */
internal const val KEPT_SILENCE = 0.06

private const val MOST_DB = 5f
