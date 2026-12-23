package org.plsync.transitions.tools

import java.io.File
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.plsync.transitions.PcmEncoding
import org.plsync.transitions.PcmFormat
import org.plsync.transitions.STEREO
import org.plsync.transitions.Sound
import org.plsync.transitions.read

/** Reads a WAV file, or only the [seconds] at its start or end: whole songs would need a lot of memory. */
internal fun readWav(file: File, seconds: Int = Int.MAX_VALUE, fromEnd: Boolean = false): Sound =
    RandomAccessFile(file, "r").use { wav ->
        require(wav.name() == "RIFF") { "$file is not a WAV file" }
        wav.bytes(8)
        var format: PcmFormat? = null
        var part = wav.name()
        var size = wav.size()
        while (part != "data") {
            if (part == "fmt ") format = formatOf(wav.bytes(size.toInt())) else wav.seek(wav.filePointer + size + size % 2)
            part = wav.name()
            size = wav.size()
        }
        val known = requireNotNull(format) { "$file: sound before its format" }
        // a program that wrote into a pipe could not know the size
        val frames = minOf(size, wav.length() - wav.filePointer) / known.frameBytes
        val wanted = minOf(frames, seconds.toLong() * known.sampleRate).toInt()
        if (fromEnd) wav.seek(wav.filePointer + (frames - wanted) * known.frameBytes)
        val samples = FloatArray(wanted * STEREO)
        known.read(wav.bytes(wanted * known.frameBytes), wanted, samples)
        Sound(samples, known.sampleRate)
    }

private fun RandomAccessFile.bytes(count: Int): ByteBuffer =
    ByteBuffer.wrap(ByteArray(count).also(::readFully)).order(ByteOrder.LITTLE_ENDIAN)

private fun RandomAccessFile.name() = String(bytes(4).array(), Charsets.US_ASCII)

private fun RandomAccessFile.size() = bytes(4).getInt(0).toLong() and 0xffffffffL

private fun formatOf(bytes: ByteBuffer): PcmFormat {
    val kind = bytes.getShort(0).toInt() and 0xffff
    // "extensible" WAV files have the real kind further back
    val float = kind == 3 || kind == 0xfffe && bytes.getShort(24).toInt() == 3
    val encoding = when (val bits = bytes.getShort(14).toInt()) {
        8 -> PcmEncoding.BIT_8
        16 -> PcmEncoding.BIT_16
        24 -> PcmEncoding.BIT_24
        32 -> if (float) PcmEncoding.FLOAT else PcmEncoding.BIT_32
        else -> error("$bits bits are not supported")
    }
    return PcmFormat(encoding, bytes.getShort(2).toInt(), bytes.getInt(4))
}

/** Writes 32-bit float, so that nothing is lost or cut off. */
internal fun writeWav(file: File, sound: Sound) {
    val size = sound.samples.size * Float.SIZE_BYTES
    val bytes = ByteBuffer.allocate(44 + size).order(ByteOrder.LITTLE_ENDIAN)
    bytes.put("RIFF".toByteArray()).putInt(36 + size).put("WAVEfmt ".toByteArray()).putInt(16)
    bytes.putShort(3).putShort(2).putInt(sound.rate).putInt(sound.rate * 8).putShort(8).putShort(32)
    bytes.put("data".toByteArray()).putInt(size)
    bytes.asFloatBuffer().put(sound.samples)
    file.writeBytes(bytes.array())
}
