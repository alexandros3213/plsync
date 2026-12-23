package org.plsync.transitions

import kotlin.math.abs
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SongInputTest {
    @Test
    fun `every way to write a sample is read right`() {
        val song = band(0.2, 120.0)
        val steps = mapOf(
            PcmEncoding.BIT_8 to 128.0, PcmEncoding.BIT_16 to 32_768.0, PcmEncoding.BIT_16_BIG_ENDIAN to 32_768.0,
            PcmEncoding.BIT_24 to 8_388_608.0, PcmEncoding.BIT_24_BIG_ENDIAN to 8_388_608.0,
            PcmEncoding.BIT_32 to 1e9, PcmEncoding.BIT_32_BIG_ENDIAN to 1e9, PcmEncoding.FLOAT to 1e9,
        )
        for ((encoding, step) in steps) {
            val read = take(Song(song, PcmFormat(encoding, 2, 48_000)))
            assertEquals(song.samples.size, read.size)
            // half a step of rounding, and what a float can't hold
            for (i in read.indices) assertEquals("$encoding", song.samples[i].toDouble(), read[i].toDouble(), 0.51 / step + 6e-8)
        }
    }

    @Test
    fun `16-bit samples taken for floats are not played`() {
        // what a decoder of a Galaxy S24 did: it says float and writes this
        val song = band(1.0, 120.0)
        val written = Song(song, PcmFormat(PcmEncoding.BIT_16, 2, 48_000))
        val out = Collector()
        val input = SongInput(48_000, out)
        input.start(PcmFormat(PcmEncoding.FLOAT, 2, 48_000), 0, 0, seamless = false)
        for (frame in 0 until song.frames step written.bufferFrames) {
            val buffer = written.buffer(frame)!!
            while (buffer.remaining() >= input.frameBytes) input.read(buffer, buffer.remaining() / input.frameBytes)
        }
        input.finish()
        assertEquals("the time still goes on", song.frames / 2, out.frames)
        assertEquals(0f, peak(out.audio, out.frames), 0f)
    }

    @Test
    fun `very loud songs are left alone`() {
        val loud = Sound(FloatArray(9_600) { if (it % 2 == 0) 1.9f else -1.9f }, 48_000)
        assertArrayEquals(loud.samples, take(Song(loud)), 0f)
    }

    @Test
    fun `mono goes to both sides`() {
        val song = tone(440.0, 0.1)
        val read = take(Song(song, PcmFormat(PcmEncoding.BIT_16, 1, 48_000)))
        for (i in 0 until song.frames) {
            assertEquals(song.left(i), read[STEREO * i], 1f / 32_768)
            assertEquals(read[STEREO * i], read[STEREO * i + 1], 0f)
        }
    }

    @Test
    fun `what the encoder added is gone on both ends`() {
        val music = band(0.5, 120.0, level = 0.8)
        for (portion in listOf(100, 1152, 5000)) {
            val file = Sound(noise(1105.0 / 48_000).samples + music.samples + noise(1390.0 / 48_000).samples, 48_000)
            val read = take(Song(file, delay = 1105, padding = 1390, bufferFrames = portion))
            assertArrayEquals(music.samples, read, 0f)
        }
    }

    @Test
    fun `an album goes on without a seam at another rate too`() {
        val music = band(2.0, 120.0, rate = 44_100)
        val out = Collector()
        val input = SongInput(48_000, out)
        val pieces = listOf(music.cut(0.0, 0.7), music.cut(0.7, 1.3), music.cut(1.3, 2.0))
        for (piece in pieces) {
            input.start(PcmFormat(PcmEncoding.FLOAT, 2, 44_100), 0, 0, seamless = true)
            feed(input, Song(piece))
        }
        input.finish()
        assertArrayEquals(take(Song(music)), out.audio, 0f)
    }

    @Test
    fun `songs that don't belong together don't touch each other`() {
        val first = tone(300.0, 0.5, rate = 44_100)
        val second = tone(500.0, 0.5, rate = 44_100)
        val out = Collector()
        val input = SongInput(48_000, out)
        for (song in listOf(first, second)) {
            input.start(PcmFormat(PcmEncoding.FLOAT, 2, 44_100), 0, 0, seamless = false)
            feed(input, Song(song))
        }
        input.finish()
        assertArrayEquals(take(Song(first)) + take(Song(second)), out.audio, 0f)
    }

    @Test
    fun `a decoder may change its mind in the middle of a song`() {
        val out = Collector()
        val input = SongInput(48_000, out)
        input.start(PcmFormat(PcmEncoding.FLOAT, 2, 44_100), 0, 500, seamless = false)
        feed(input, Song(tone(440.0, 1.0, rate = 44_100)))
        input.change(PcmFormat(PcmEncoding.BIT_16, 1, 22_050), 100)
        feed(input, Song(tone(440.0, 1.0, rate = 22_050), PcmFormat(PcmEncoding.BIT_16, 1, 22_050)))
        assertEquals(96_000, input.position)
        input.finish()
        // only the padding at the very end is missing
        assertEquals(96_000.0 - 100 * 48_000 / 22_050, out.frames.toDouble(), 2.0)
        assertTrue(abs(rms(out.audio, 1_000, 40_000) - rms(out.audio, 50_000, 90_000)) < 0.001)
    }

    private fun take(song: Song): FloatArray {
        val out = Collector()
        val input = SongInput(48_000, out)
        input.start(song.format, song.delay, song.padding, seamless = false)
        feed(input, song)
        input.finish()
        return out.audio
    }

    private fun feed(input: SongInput, song: Song) {
        var frame = 0
        while (true) {
            val buffer = song.buffer(frame) ?: return
            while (buffer.hasRemaining()) input.read(buffer, buffer.remaining() / song.format.frameBytes)
            frame += song.bufferFrames
        }
    }
}
