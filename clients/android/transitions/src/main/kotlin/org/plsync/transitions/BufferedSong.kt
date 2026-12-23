package org.plsync.transitions

import kotlin.math.max

/** A song that is decoded and waits to be played, or plays right now. */
internal class BufferedSong(
    val info: SongInfo,
    /** Place of its first frame in the ring. The first frame is not always the song's beginning: there are seeks. */
    val start: Long,
    private val sampleRate: Int,
) {
    val levels = LevelTrack(sampleRate)

    /** Place in the ring after its last frame, once all of it has arrived. */
    var end = UNKNOWN
        private set
    val isComplete: Boolean get() = end != UNKNOWN

    /** The player's time must stay below this while the song plays. */
    var untilUs = Long.MAX_VALUE

    /** Correction of its loudness, for the frames from [glideFrom] on, counted from the frame [startedAt]. */
    var glide: GainGlide? = null
    var glideFrom = 0L
    var startedAt = 0L

    /** Points at which the player's time is known. Normally one: the first frame. */
    private val anchors = ArrayList<Anchor>(1)

    class Anchor(val frame: Long, val timeUs: Long)

    val ending: SongEnding by lazy { findEnding(levels, end - start) }

    fun complete(end: Long) {
        levels.finish()
        this.end = end
    }

    /** Frames that are in a ring reaching until [ringEnd]. */
    fun framesIn(ringEnd: Long): Long = max(0, minOf(end, ringEnd) - start)

    /** Length of the whole song in frames, as far as it is known. */
    fun length(): Long {
        val before = anchors.firstOrNull()?.let { max(0, it.timeUs - info.startsAtUs) * sampleRate / 1_000_000 } ?: 0
        return when {
            isComplete -> before + end - start
            info.durationUs != null -> info.durationUs * sampleRate / 1_000_000
            else -> UNKNOWN
        }
    }

    fun setTime(frame: Long, timeUs: Long) {
        anchors.add(Anchor(frame, timeUs))
    }

    /** The point that decides about the time of [frame]; null before the first audio. */
    fun anchor(frame: Long): Anchor? = anchors.lastOrNull { it.frame <= frame } ?: anchors.firstOrNull()

    fun anchorAfter(frame: Long): Long = anchors.firstOrNull { it.frame > frame }?.frame ?: UNKNOWN

    fun timeOf(frame: Long): Long? = anchor(frame)?.let { it.timeUs + (frame - it.frame) * 1_000_000 / sampleRate }

    companion object {
        const val UNKNOWN = Long.MAX_VALUE
    }
}
