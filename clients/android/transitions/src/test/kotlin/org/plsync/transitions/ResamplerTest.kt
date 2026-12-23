package org.plsync.transitions

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.log10
import kotlin.math.sin
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ResamplerTest {
    private val pairs = listOf(
        44_100 to 48_000, 48_000 to 44_100, 96_000 to 48_000, 88_200 to 48_000, 192_000 to 48_000, 22_050 to 48_000,
        32_000 to 48_000, 44_100 to 96_000, 44_056 to 48_000,
    )

    @Test
    fun `a tone stays a clean tone`() {
        for ((from, to) in pairs) {
            for (hz in listOf(50.0, 997.0, 5_003.0, 0.4 * minOf(from, to))) {
                val clean = cleanness(resample(tone(hz, 0.5, 0.5, from), to), hz, to)
                println("$from -> $to, ${hz.toInt()} Hz: noise at ${-clean.toInt()} dB")
                assertTrue("$from -> $to at $hz Hz: only $clean dB clean", clean > 85)
            }
        }
    }

    @Test
    fun `a sweep through all that can be heard keeps its level`() {
        val seconds = 2.0
        val top = 19_000.0
        val from = sound(seconds, 44_100) { t -> (0.5 * sin(2 * PI * top * t * t / (2 * seconds))).toFloat() }
        val wanted = sound(seconds, 48_000) { t -> (0.5 * sin(2 * PI * top * t * t / (2 * seconds))).toFloat() }
        val heard = resample(from, 48_000)
        var error = 0.0
        // the abrupt start and end of the sweep are no fair test
        for (i in 2_000 until wanted.frames - 2_000) error += (heard[STEREO * i] - wanted.left(i)).toDouble().let { it * it }
        val clean = 10 * log10(0.125 * (wanted.frames - 4_000) / error)
        println("sweep 44100 -> 48000: error at ${-clean.toInt()} dB")
        assertTrue("only $clean dB", clean > 80)
    }

    @Test
    fun `what the new rate cannot hold is gone instead of folded back`() {
        for (hz in listOf(24_500.0, 30_000.0, 47_000.0)) {
            val left = resample(tone(hz, 0.5, 0.5, 96_000), 48_000)
            val level = 20 * log10(rms(left, 500, left.size / 2 - 500) / (0.5 / 1.414))
            println("$hz Hz in 96000 -> 48000: $level dB")
            assertTrue("$hz Hz is still there at $level dB", level < -80)
        }
    }

    @Test
    fun `nothing gets longer, shorter or later`() {
        for ((from, to) in pairs) for (frames in listOf(1, 2, 63, 64, 1000, 44_100, 50_001)) {
            val heard = resample(Sound(FloatArray(frames * STEREO) { 0.25f }, from), to)
            assertEquals(ceil(frames.toDouble() * to / from).toInt(), heard.size / STEREO)
        }
        // a click comes out where it went in
        for ((from, to) in pairs) {
            val click = FloatArray(from * STEREO).also { it[from] = 1f } // left side, in the middle
            val heard = resample(Sound(click, from), to)
            val at = (0 until to).maxBy { abs(heard[STEREO * it]) }
            assertEquals("$from -> $to", 0.5, at.toDouble() / to, 0.6 / minOf(from, to))
            assertEquals("the right side stays silent", 0f, (0 until to).maxOf { abs(heard[STEREO * it + 1]) }, 0f)
        }
    }

    @Test
    fun `it does not matter in which portions the audio comes`() {
        val song = band(2.0, 120.0, rate = 44_100)
        val whole = resample(song, 48_000)
        for (portion in listOf(1, 7, 500, 1152, 4096)) assertArrayEquals(whole, resample(song, 48_000, portion), 0f)
    }

    @Test
    fun `it knows how many frames are still to come`() {
        val out = Collector()
        val resampler = Resampler(44_100, 48_000, out)
        val song = noise(1.0, rate = 44_100)
        for (count in listOf(10, 100, 777, 1024)) {
            resampler.put(song.samples, count)
            val owed = resampler.owed
            val before = out.frames
            resampler.finish()
            assertEquals(owed, out.frames - before)
        }
    }

    private fun resample(sound: Sound, to: Int, portion: Int = 1024): FloatArray {
        val out = Collector()
        val resampler = Resampler(sound.rate, to, out)
        var at = 0
        while (at < sound.frames) {
            val count = minOf(portion, sound.frames - at)
            resampler.put(sound.samples.copyOfRange(at * STEREO, (at + count) * STEREO), count)
            at += count
        }
        resampler.finish()
        return out.audio
    }

    /** How far below a tone of this pitch everything else is, in dB. */
    private fun cleanness(audio: FloatArray, hz: Double, rate: Int): Double {
        val from = rate / 50
        val until = audio.size / STEREO - rate / 50
        var ss = 0.0
        var cc = 0.0
        var sc = 0.0
        var xs = 0.0
        var xc = 0.0
        for (i in from until until) {
            val s = sin(2 * PI * hz * i / rate)
            val c = cos(2 * PI * hz * i / rate)
            ss += s * s; cc += c * c; sc += s * c
            xs += s * audio[STEREO * i]; xc += c * audio[STEREO * i]
        }
        val a = (xs * cc - xc * sc) / (ss * cc - sc * sc)
        val b = (xc * ss - xs * sc) / (ss * cc - sc * sc)
        assertEquals("the level changed", 0.5, kotlin.math.hypot(a, b), 0.001)
        var rest = 0.0
        for (i in from until until) {
            val tone = a * sin(2 * PI * hz * i / rate) + b * cos(2 * PI * hz * i / rate)
            rest += (audio[STEREO * i] - tone).let { it * it }
        }
        return 10 * log10((a * a + b * b) / 2 * (until - from) / rest)
    }
}

/** Keeps what it is given. */
internal class Collector : FrameSink {
    private var kept = FloatArray(1 shl 16)
    var frames = 0
        private set
    val audio: FloatArray get() = kept.copyOf(frames * STEREO)

    override fun put(frames: FloatArray, count: Int) {
        while (kept.size < (this.frames + count) * STEREO) kept = kept.copyOf(2 * kept.size)
        System.arraycopy(frames, 0, kept, this.frames * STEREO, count * STEREO)
        this.frames += count
    }
}
