package org.plsync.transitions

import kotlin.math.min

/**
 * The audio that is decoded but not played yet. Frames are counted from the last seek on and never renumbered, so
 * "frame 480000" stays the same frame while older ones are given up and their place is used again.
 */
internal class FrameRing(val capacity: Int) {
    private val data = FloatArray(capacity * STEREO)

    /** The oldest frame that is still there, and the one after the newest. */
    var start = 0L
        private set
    var end = 0L
        private set

    val free: Int get() = capacity - (end - start).toInt()

    fun append(frames: FloatArray, count: Int) {
        check(count <= free) { "$count frames for $free places" }
        copyIn(end, frames, 0, count)
        end += count
    }

    /** Copies frames out. What lies outside the ring is silence. */
    fun read(at: Long, to: FloatArray, count: Int) {
        var done = 0
        while (done < count) {
            val frame = at + done
            val run = when {
                frame < start -> min(start - frame, (count - done).toLong()).toInt()
                frame >= end -> count - done
                else -> min(min(count - done, untilWrap(frame)).toLong(), end - frame).toInt()
            }
            if (frame < start || frame >= end) to.fill(0f, done * STEREO, (done + run) * STEREO)
            else System.arraycopy(data, place(frame), to, done * STEREO, run * STEREO)
            done += run
        }
    }

    /** Replaces frames that are in the ring. */
    fun write(at: Long, from: FloatArray, count: Int) {
        check(at >= start && at + count <= end) { "$at..${at + count} is not in $start..$end" }
        copyIn(at, from, 0, count)
    }

    fun dropBefore(frame: Long) {
        if (frame > start) start = min(frame, end)
    }

    fun clear() {
        start = 0
        end = 0
    }

    private fun copyIn(at: Long, from: FloatArray, offset: Int, count: Int) {
        var done = 0
        while (done < count) {
            val run = min(count - done, untilWrap(at + done))
            System.arraycopy(from, (offset + done) * STEREO, data, place(at + done), run * STEREO)
            done += run
        }
    }

    private fun untilWrap(frame: Long): Int = capacity - (frame % capacity).toInt()

    private fun place(frame: Long): Int = (frame % capacity).toInt() * STEREO
}
