package org.plsync.transitions

import java.nio.ByteBuffer
import kotlin.math.min

/**
 * Turns what the decoder hands over into stereo frames at one fixed rate: converts the samples, drops what the
 * encoder added at both ends, and changes the sample rate where it has to.
 */
internal class SongInput(private val outRate: Int, private val out: FrameSink) {
    private var format: PcmFormat? = null
    private var delayLeft = 0

    /** Null while the song already has the right rate. */
    private var resampler: Resampler? = null
    private var lastResampler: Resampler? = null
    private val held = HeldBack { frames, count -> resampler?.put(frames, count) ?: out.put(frames, count) }
    private val scratch = FloatArray(MAX_READ * STEREO)

    // frames since the last start or change, at the song's own rate, and where that was
    private var framesIn = 0L
    private var changedAt = 0L

    /** How far into the song the audio so far reaches, in frames at the output's rate. */
    val position: Long get() = changedAt + framesIn * outRate / (format?.sampleRate ?: outRate)

    /** Frames that belong to the audio so far, but only come out together with the audio after it. */
    val owed: Int get() = resampler?.owed ?: 0

    /**
     * Starts the next song. With [seamless], the last one goes on without a seam: the filter looks across the border,
     * as if both files were one. Otherwise the last song gets its proper end first.
     */
    fun start(next: PcmFormat, delay: Int, padding: Int, seamless: Boolean) {
        held.drop()
        if (!seamless || format?.sampleRate != next.sampleRate) useRate(next.sampleRate)
        format = next
        delayLeft = delay
        held.frames = believable(padding, next)
        framesIn = 0
        changedAt = 0
    }

    /** The first audio is from somewhere inside the song (after a seek), so there is nothing to drop in front. */
    fun startsInside() {
        delayLeft = 0
    }

    /** The same song goes on in another format (some decoders only find out after a while). */
    fun change(next: PcmFormat, padding: Int) {
        changedAt = position
        held.letGo()
        if (format?.sampleRate != next.sampleRate) useRate(next.sampleRate)
        format = next
        held.frames = believable(padding, next)
        framesIn = 0
    }

    val frameBytes: Int get() = checkNotNull(format) { "no song yet" }.frameBytes

    /** How many frames of the song may come in if there is room for [room] frames at the output's rate. */
    fun framesFor(room: Int): Int {
        val rate = checkNotNull(format).sampleRate
        return if (rate == outRate) room else (room.toLong() * rate / outRate).toInt()
    }

    /** Takes up to [frames] frames out of [buffer]. Returns how many places they need at the output's rate. */
    fun read(buffer: ByteBuffer, frames: Int): Int {
        val format = checkNotNull(format)
        val before = position
        if (delayLeft > 0) {
            val skipped = min(delayLeft, frames)
            buffer.position(buffer.position() + skipped * format.frameBytes)
            delayLeft -= skipped
            return 0
        }
        val count = min(frames, MAX_READ)
        format.read(buffer, count, scratch)
        if (!isMusic(scratch, count)) scratch.fill(0f, 0, count * STEREO)
        framesIn += count
        held.put(scratch, count)
        return (position - before).toInt()
    }

    /** The song is over. What was held back is the encoder's padding, so it is dropped. */
    fun finish() {
        held.drop()
        resampler?.finish()
    }

    fun reset() {
        held.drop()
        resampler?.reset()
        format = null
    }

    /** Encoders add a tenth of a second at most. More than that is a broken file, not padding. */
    private fun believable(padding: Int, format: PcmFormat): Int = if (padding in 0..format.sampleRate / 4) padding else 0

    private fun useRate(rate: Int) {
        resampler?.finish()
        resampler = when (rate) {
            outRate -> null
            // the filter's table takes some milliseconds to compute: one is kept
            lastResampler?.inRate -> lastResampler
            else -> Resampler(rate, outRate, out).also { lastResampler = it }
        }
    }

    private companion object {
        const val MAX_READ = 2048
    }
}

/**
 * Keeps the newest [frames] frames back until more follow. Only at the end of a song it is clear which frames
 * were the last ones, and those are the encoder's padding.
 */
private class HeldBack(private val out: FrameSink) {
    var frames = 0
        set(value) {
            check(count == 0) { "$count frames are still held back" }
            field = value
        }
    private var kept = FloatArray(0)
    private var count = 0

    fun put(more: FloatArray, n: Int) {
        if (frames == 0) return out.put(more, n)
        val all = count + n
        if (kept.size < all * STEREO) kept = kept.copyOf(all * STEREO)
        System.arraycopy(more, 0, kept, count * STEREO, n * STEREO)
        count = all
        val free = all - frames
        if (free <= 0) return
        out.put(kept, free)
        System.arraycopy(kept, free * STEREO, kept, 0, frames * STEREO)
        count = frames
    }

    fun drop() {
        count = 0
    }

    fun letGo() {
        if (count > 0) out.put(kept, count)
        count = 0
    }
}
