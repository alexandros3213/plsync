package org.plsync.transitions

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs

/** Everything inside this module is stereo: left, right, left, right... */
internal const val STEREO = 2

/** How a decoder writes one sample. */
enum class PcmEncoding(val bytes: Int, internal val order: ByteOrder = ByteOrder.LITTLE_ENDIAN) {
    BIT_8(1),
    BIT_16(2),
    BIT_16_BIG_ENDIAN(2, ByteOrder.BIG_ENDIAN),
    BIT_24(3),
    BIT_24_BIG_ENDIAN(3, ByteOrder.BIG_ENDIAN),
    BIT_32(4),
    BIT_32_BIG_ENDIAN(4, ByteOrder.BIG_ENDIAN),
    FLOAT(4),
}

/** Mono or stereo PCM. */
data class PcmFormat(val encoding: PcmEncoding, val channels: Int, val sampleRate: Int) {
    init {
        require(channels in 1..STEREO) { "$channels channels" }
        require(sampleRate > 0) { "$sampleRate Hz" }
    }

    val frameBytes: Int get() = encoding.bytes * channels
}

/** Takes stereo frames from the front of an array. The array is only lent for the call. */
internal fun interface FrameSink {
    fun put(frames: FloatArray, count: Int)
}

/** Moves [frames] frames out of [from] into [to] as stereo floats. Mono goes to both sides. */
internal fun PcmFormat.read(from: ByteBuffer, frames: Int, to: FloatArray) {
    val bytes = from.duplicate().order(encoding.order)
    when (encoding) {
        PcmEncoding.BIT_8 -> each(from, frames, to) { ((bytes.get(it).toInt() and 0xff) - 128) / 128f }
        PcmEncoding.BIT_16, PcmEncoding.BIT_16_BIG_ENDIAN -> each(from, frames, to) { bytes.getShort(it) / 32_768f }
        PcmEncoding.BIT_24 -> each(from, frames, to) {
            (bytes.get(it + 2).toInt() shl 16 or (bytes.getShort(it).toInt() and 0xffff)) / 8_388_608f
        }
        PcmEncoding.BIT_24_BIG_ENDIAN -> each(from, frames, to) {
            (bytes.get(it).toInt() shl 16 or (bytes.getShort(it + 1).toInt() and 0xffff)) / 8_388_608f
        }
        PcmEncoding.BIT_32, PcmEncoding.BIT_32_BIG_ENDIAN -> each(from, frames, to) { bytes.getInt(it) / 2_147_483_648f }
        PcmEncoding.FLOAT -> each(from, frames, to) { bytes.getFloat(it) }
    }
}

/**
 * Samples lie between -1 and 1, and very loud ones a little outside. Numbers far beyond that, or none at all, are
 * something else that was taken for floats. Played, it would be noise at full volume, so better nothing is heard.
 */
internal fun isMusic(frames: FloatArray, count: Int): Boolean {
    // written so that it is also false for "not a number"
    for (i in 0 until count * STEREO) if (!(abs(frames[i]) < FAR_TOO_LOUD)) return false
    return true
}

private const val FAR_TOO_LOUD = 8f

private inline fun PcmFormat.each(from: ByteBuffer, frames: Int, to: FloatArray, sample: (Int) -> Float) {
    var at = from.position()
    val step = encoding.bytes
    if (channels == 1) {
        for (i in 0 until frames) {
            val value = sample(at)
            to[2 * i] = value
            to[2 * i + 1] = value
            at += step
        }
    } else {
        for (i in 0 until frames * STEREO) {
            to[i] = sample(at)
            at += step
        }
    }
    from.position(at)
}
