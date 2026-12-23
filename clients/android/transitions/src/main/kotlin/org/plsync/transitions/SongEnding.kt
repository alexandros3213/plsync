package org.plsync.transitions

import kotlin.math.max
import kotlin.math.min

/** How a song ends. */
enum class EndingKind(val label: String) {
    /** The whole band gets quieter for several seconds. */
    FADE_OUT("fades out"),

    /** One last chord or hit that takes its time to die away. */
    RINGING_OUT("rings out"),

    /** Over within a second. */
    SUDDEN_STOP("stops"),

    /** The file ends while the music still plays (live recordings, mixes, radio edits). */
    RUNNING("still plays"),
    SILENT("is silent"),
}

/** The end of a song, found from its levels alone. All positions are frames of the song. */
internal class SongEnding(
    val kind: EndingKind,
    /** Length of the song as decoded. */
    val frames: Long,
    /** Where the last audible sound ends; after it there is only dead air. */
    val audibleEnd: Long,
    /** Loudness before the music goes down, in dB. */
    val loudness: Float,
    private val levels: LevelTrack,
    /** Loudness of the last full moment: of the band before the fade, or of the last hit. */
    private val full: Float,
    /** The window that levels are looked at with. */
    private val width: Int,
) {
    /** From here on the song stays at least [db] below its last full moment. */
    fun below(db: Float): Long {
        val end = (audibleEnd / levels.block).toInt()
        var at = end
        while (at > levels.first && levels.levelAround(at - 1, width, end) < full - db) at--
        return at.toLong() * levels.block
    }

    /** How far below its last full moment the song is at [frame], in dB. */
    fun depthAt(frame: Long): Float {
        val end = (audibleEnd / levels.block).toInt()
        val at = (frame / levels.block).toInt()
        return if (at >= end) -NOTHING_DB else full - levels.levelAround(at, width, end)
    }
}

internal fun findEnding(levels: LevelTrack, frames: Long): SongEnding {
    val whole = levels.loudness(levels.first, levels.size)
    val quiet = silenceBelow(whole)
    var end = levels.size
    while (end > levels.first && levels.level(end - 1, end) < quiet) end--
    if (whole <= NOTHING_DB || end - levels.first < SECOND / 10) {
        return SongEnding(EndingKind.SILENT, frames, audibleEnd = frames, NOTHING_DB, levels, NOTHING_DB, SECOND)
    }
    val audibleEnd = min(frames, end.toLong() * levels.block)

    fun ending(kind: EndingKind, full: Float, from: Int, width: Int) =
        SongEnding(kind, frames, audibleEnd, levels.loudness(from - 15 * SECOND, from), levels, full, width)

    // a fade-out: seconds of music that get quieter and quieter
    val band = lastFullLevel(levels, end, SECOND)
    val fadeStart = lastAbove(levels, end, SECOND, band - 2)
    val drop = band - levels.level(end - SECOND / 4, end)
    if (end - fadeStart >= 3 * SECOND && drop >= 12 && isSteady(levels, fadeStart, end)) {
        val kind = if (hasHits(levels, fadeStart, end, band)) EndingKind.FADE_OUT else EndingKind.RINGING_OUT
        return ending(kind, band, fadeStart, SECOND)
    }

    // the file ends in the middle of the music: nothing had time to die away, and there is no pause behind it
    val cutOff = levels.level(end - SECOND / 20, end) >= band - 18
    if (cutOff && levels.size - end <= SECOND / 10) return ending(EndingKind.RUNNING, band, end, SECOND)

    val hit = lastHit(levels, end)
    val hitEnd = lastAbove(levels, end, SECOND / 10, hit - 3)
    val kind = if (end - hitEnd > SECOND) EndingKind.RINGING_OUT else EndingKind.SUDDEN_STOP
    return ending(kind, hit, hitEnd, SECOND / 10)
}

/**
 * What counts as silence in a song of this loudness: 40 dB below it. A loud song must not lose its last quiet notes
 * (never above -45 dB), and the hiss of an old recording is not music (never below -70 dB).
 */
internal fun silenceBelow(loudness: Float): Float = (loudness - 40).coerceIn(-70f, -45f)

/**
 * The level before the final fall. Walking back from the end it gets louder and louder while we are inside the fall;
 * when nothing louder comes for three seconds, that was the music itself.
 */
private fun lastFullLevel(levels: LevelTrack, end: Int, width: Int): Float {
    var best = levels.level(end - width, end)
    var bestAt = end
    var at = end - width / 2
    while (at >= levels.first && bestAt - at <= 3 * SECOND) {
        val level = levels.levelAround(at, width, end)
        if (level > best + 0.5f) {
            best = level
            bestAt = at
        }
        at -= SECOND / 20
    }
    return best
}

private fun lastAbove(levels: LevelTrack, end: Int, width: Int, level: Float): Int {
    var at = end
    while (at > levels.first && levels.levelAround(at - 1, width, end) < level) at--
    return at
}

/** A fade never gets clearly louder again on its way down. */
private fun isSteady(levels: LevelTrack, from: Int, end: Int): Boolean {
    var lowest = Float.MAX_VALUE
    for (at in from until end step SECOND / 20) {
        val level = levels.levelAround(at, SECOND, end)
        if (level > lowest + 4) return false
        lowest = min(lowest, level)
    }
    return true
}

/** Does the band still play during the fall, or does only the last sound die away? */
private fun hasHits(levels: LevelTrack, from: Int, end: Int, band: Float): Boolean {
    var hits = 0
    var at = from + SECOND / 2
    while (at < end - 10) {
        val now = levels.level(at, at + 5)
        if (now > band - 30 && now > levels.level(at - 8, at - 3) + 3) {
            hits++
            at += 15
        } else at++
    }
    return hits >= 2
}

/** The level of the last clear hit or chord. The listener waits for it, so the next song must too. */
private fun lastHit(levels: LevelTrack, end: Int): Float {
    val width = SECOND / 10
    val band = lastFullLevel(levels, end, width)
    val start = max(levels.first, end - 12 * SECOND)
    var hit = band
    var lowest = levels.levelAround(start, width, end)
    var rising = false
    for (at in start until end) {
        val level = levels.levelAround(at, width, end)
        when {
            rising && level >= hit -> hit = level
            rising && level < hit - 1 -> {
                rising = false
                lowest = level
            }
            !rising && level >= lowest + 5 && level >= band - 20 -> {
                rising = true
                hit = level
            }
            !rising -> lowest = min(lowest, level)
        }
    }
    return hit
}

private const val SECOND = LevelTrack.PER_SECOND
