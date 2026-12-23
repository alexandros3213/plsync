package org.plsync.transitions

import kotlin.math.max
import kotlin.math.min

/**
 * Translates the clock of the audio output into the player's time.
 *
 * The output simply plays on; it knows nothing about songs. The player has a time for every song. Where the audio
 * jumps (from one song to the next, over a cut silence) a new segment starts here, so the player sees the jump at
 * the moment it is heard. Without segments both clocks are the same.
 */
class TimeMap {
    private class Segment(val outputUs: Long, val playerUs: Long, var untilUs: Long)

    private val segments = ArrayList<Segment>()

    val isEmpty: Boolean get() = segments.isEmpty()

    fun clear() = segments.clear()

    /** From [outputUs] on, the output plays what the player knows as [playerUs]. Its time stays below [untilUs]. */
    fun add(outputUs: Long, playerUs: Long, untilUs: Long = Long.MAX_VALUE) {
        segments.add(Segment(outputUs, playerUs, untilUs))
    }

    /**
     * Keeps the time of the newest segment below [untilUs]. A file can be longer than it said; without this the player
     * would think the next song has started.
     */
    fun limit(untilUs: Long) {
        segments.lastOrNull()?.untilUs = untilUs
    }

    fun toPlayer(outputUs: Long): Long {
        // the player may ask for a time a little earlier than the last one, so older segments stay for a while
        while (segments.size > 1 && segments[1].outputUs < outputUs - 1_000_000) segments.removeAt(0)
        val segment = segments.lastOrNull { it.outputUs <= outputUs } ?: segments.firstOrNull() ?: return outputUs
        val time = segment.playerUs + (outputUs - segment.outputUs)
        return min(time, max(segment.playerUs, segment.untilUs - 1))
    }

    /** Where the player's time [playerUs] lies on the output's clock if the newest segment goes on. */
    fun toOutput(playerUs: Long): Long {
        val segment = segments.lastOrNull() ?: return playerUs
        return segment.outputUs + (playerUs - segment.playerUs)
    }

    /** How long the output still plays from [outputUs] on until the player's time jumps; null if no jump is known. */
    fun untilJump(outputUs: Long): Long? = segments.firstOrNull { it.outputUs > outputUs }?.let { it.outputUs - outputUs }
}
