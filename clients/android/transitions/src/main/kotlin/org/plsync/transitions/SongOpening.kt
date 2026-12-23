package org.plsync.transitions

import kotlin.math.max

/** How a song starts. */
enum class OpeningKind(val label: String) {
    /** At full level within 300 ms. */
    STRAIGHT("starts straight in"),

    /** A quiet intro first. */
    SLOW("builds up slowly"),
    SILENT("starts with silence"),
}

/** The first seconds of a song, found from their levels alone. All positions are frames of the song. */
internal class SongOpening(
    val kind: OpeningKind,
    /** Where the first sound starts; before it there is only dead air. */
    val firstSound: Long,
    /** Where the song is at full level for the first time. */
    val fullAt: Long,
    /** Loudness of these seconds, in dB. */
    val loudness: Float,
)

/** [wholeSong]: loudness of the whole song in dB, if the file says so. */
internal fun findOpening(levels: LevelTrack, wholeSong: Float? = null): SongOpening {
    val loudness = levels.loudness(0, levels.size)
    val quiet = silenceBelow(max(loudness, wholeSong ?: loudness))
    var sound = 0
    while (sound < levels.size && levels.level(sound, sound + 1) < quiet) sound++
    if (loudness <= NOTHING_DB || sound >= levels.size) {
        return SongOpening(OpeningKind.SILENT, 0, levels.size.toLong() * levels.block, loudness)
    }

    // full level: what the louder tenth of these seconds reaches
    val steady = (sound until levels.size step 5).map { levels.levelAround(it, 40) }.sorted()
    val full = steady[(steady.size - 1) * 9 / 10]
    var at = sound
    while (at < levels.size && levels.level(at, at + 10) < full - 8) at++
    val onlyIntro = wholeSong != null && full < wholeSong - 10 // everything heard so far is still quiet
    val kind = if (at - sound <= 30 && !onlyIntro) OpeningKind.STRAIGHT else OpeningKind.SLOW
    val fullAt = if (onlyIntro) levels.size else at
    return SongOpening(kind, sound.toLong() * levels.block, fullAt.toLong() * levels.block, loudness)
}
