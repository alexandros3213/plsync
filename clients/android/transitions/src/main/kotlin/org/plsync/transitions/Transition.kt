package org.plsync.transitions

/** How one song turns into the next: what the listener chose. */
enum class TransitionMode {
    /** Listens to how a song ends and how the next one starts, and picks what fits. */
    SMART,

    /** Every song fades into the next over the same number of seconds. */
    FADE,

    /** One song after the other, as the files are. */
    OFF,
}

data class TransitionSettings(
    val mode: TransitionMode = TransitionMode.SMART,
    /** Length of the fade in [TransitionMode.FADE], 1 to 12. */
    val fadeSeconds: Float = 6f,
)

/** Whether the change between two songs may be touched at all. */
enum class TransitionRule {
    /** Album tracks in their order, or one song on repeat: not a single sample is cut or mixed. */
    AS_IS,
    ALLOWED,
}

/** What the app knows about two songs that follow each other. */
data class SongPair(
    val rule: TransitionRule,
    /** ReplayGain of the song that ends and of the one that starts, in dB. Without both, loudness is measured. */
    val endingGainDb: Float? = null,
    val startingGainDb: Float? = null,
)

/** What is known about a song when its first audio arrives. */
data class SongInfo(
    val format: PcmFormat,
    /** Frames the encoder added in front and behind (gapless information). They are never played. */
    val encoderDelay: Int = 0,
    val encoderPadding: Int = 0,
    /** The player's time of the song's very beginning. */
    val startsAtUs: Long = 0,
    val durationUs: Long? = null,
    /** How it relates to the song before it. */
    val pair: SongPair = SongPair(TransitionRule.AS_IS),
)
