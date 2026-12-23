package org.plsync.transitions

import java.util.Locale

/** Why two songs were joined the way they were. [label] fits into a line of the log. */
enum class TransitionReason(val label: String) {
    OFF("transitions are off"),
    AS_IS("album or repeat"),
    TOO_SHORT("song too short"),
    TOO_LATE("next song came too late"),
    FIXED_FADE("fixed fade"),
    FADE_OUT("fade-out"),
    RINGING_OUT("ringing out"),
    SUDDEN_STOP("sudden stop"),

    /** The ending song still plays: it goes down first, then the next one starts at full level. */
    STEP_BACK("still playing, steps back"),

    /** The ending song still plays, and the next one has a quiet intro. */
    CROSSFADE("still playing, crossfade"),

    /** The ending song still plays, and both have the same beat. */
    SAME_BEAT("still playing, same beat"),
    SILENCE("silence"),
}

/** The way a song goes down. */
enum class FadeShape {
    /** Together with a rising song of the same shape, the loudness stays the same. */
    EQUAL_POWER,

    /** Starts and ends more gently, for a song that goes down alone. */
    GENTLE,
}

/**
 * How one song turns into the next. The first three positions say when, the rest says how it sounds.
 * "Ending" positions are frames of the ending song, "next" ones frames of the next song, both at [sampleRate].
 */
data class TransitionPlan(
    val reason: TransitionReason,
    val sampleRate: Int,
    /** Frame of the ending song at which the next one sets in. From here on the player shows the next song. */
    val enterAt: Long,
    /** Frame of the ending song at which it is gone. The time in between is the overlap. */
    val leaveAt: Long,
    /** Frames at the start of the next song that are left out because they are silent. */
    val skip: Long = 0,

    /** Frame of the ending song at which it starts to go down, until [leaveAt]. */
    val fadeOutFrom: Long = leaveAt,
    val fadeOutShape: FadeShape = FadeShape.EQUAL_POWER,
    /** Frames over which the next song rises. 0: it starts at its own level. */
    val fadeIn: Long = 0,

    /** Frame of the ending song at which its bass starts to leave, over [bassSwap] frames. 0: nobody loses the bass. */
    val bassSwapFrom: Long = 0,
    val bassSwap: Long = 0,
    /** Whether the next song waits with its own bass until then. */
    val nextBassWaits: Boolean = false,

    /** The next song starts this much louder or quieter, in dB, and glides back to 0 over [gainGlide] frames. */
    val startGainDb: Float = 0f,
    val gainGlide: Long = 0,

    /** Only for the log and the tests. */
    val notes: PlanNotes = PlanNotes(),
) {
    /** Frames in which both songs are heard. */
    val overlap: Long get() = leaveAt - enterAt

    /** Does it change any sample? */
    internal val touchesAudio: Boolean get() = overlap > 0 || fadeOutFrom < leaveAt || fadeIn > 0 || startGainDb != 0f

    /** One line for the log: "fade-out: 4.2 s together, 1.3 s of silence cut, ...". */
    override fun toString(): String = buildList {
        add("${reason.label}: ${seconds(overlap)} s together")
        if (notes.cutAtEnd > 0) add("${seconds(notes.cutAtEnd)} s cut at the end")
        if (skip > 0) add("${seconds(skip)} s cut at the start")
        if (notes.ending != null && notes.opening != null) add("first ${notes.ending.label}, second ${notes.opening.label}")
        if (notes.endingTempo != null && notes.nextTempo != null) {
            add(String.format(Locale.ROOT, "%.1f and %.1f beats a minute", notes.endingTempo, notes.nextTempo))
        }
        if (notes.beatShift != 0L) add("moved ${notes.beatShift * 1000 / sampleRate} ms onto the beat")
        if (bassSwap > 0) add("bass swapped")
        if (startGainDb != 0f) add(String.format(Locale.ROOT, "starts at %+.1f dB", startGainDb))
    }.joinToString(", ")

    private fun seconds(frames: Long) = String.format(Locale.ROOT, "%.2f", frames.toDouble() / sampleRate)
}

/** What the plan is based on. */
data class PlanNotes(
    val ending: EndingKind? = null,
    val opening: OpeningKind? = null,
    /** Frames of the ending song that are never played. */
    val cutAtEnd: Long = 0,
    /** Beats per minute, where a beat was clear enough. */
    val endingTempo: Double? = null,
    val nextTempo: Double? = null,
    /** How far the next song was moved to meet the beat, in frames. */
    val beatShift: Long = 0,
)
