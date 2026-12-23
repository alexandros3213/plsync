package org.plsync.transitions

import java.util.Random
import kotlin.math.abs
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What goes into the engine comes out right, whatever the player and the audio output do. */
class EngineTest {
    private val asIs = SongPair(TransitionRule.AS_IS)
    private val album = band(60.0, 120.0)

    @Test
    fun `an album comes out sample for sample`() {
        val rig = Rig()
        val heard = rig.play(Song(album.cut(0.0, 20.0)), Song(album.cut(20.0, 41.3), pair = asIs), Song(album.cut(41.3, 60.0), pair = asIs))
        assertArrayEquals(album.samples, heard, 0f)
        assertEquals(listOf(TransitionReason.AS_IS, TransitionReason.AS_IS), rig.plans.map { it.reason })
        assertEquals(0L, rig.output.starved)
        // the player shows the next song exactly when it is heard (it looks every 10 ms)
        assertEquals(3, rig.shown.size)
        rig.shown.zip(listOf(0.0, 20.0, 41.3)) { shown, start ->
            assertEquals(start, shown.outputFrame / 48_000.0, 0.011)
            assertEquals(0.0, shown.seconds, 0.011)
        }
    }

    @Test
    fun `an album at another rate has no seams either`() {
        val album = band(40.0, 120.0, rate = 44_100)
        val pieces = arrayOf(Song(album.cut(0.0, 15.0)), Song(album.cut(15.0, 28.0), pair = asIs), Song(album.cut(28.0, 40.0), pair = asIs))
        val heard = Rig().play(*pieces)
        assertArrayEquals(Rig().play(Song(album)), heard, 0f)
        assertEquals(40 * 48_000, heard.size / STEREO)
    }

    @Test
    fun `with transitions off, songs just follow each other`() {
        val songs = listOf(chord(14.0).then(2.0), band(15.0, 100.0), silence(1.0).then(tone(500.0, 13.0)))
        val rig = Rig(settings = TransitionSettings(TransitionMode.OFF))
        val heard = rig.play(*songs.map { Song(it) }.toTypedArray())
        assertArrayEquals(songs[0].samples + songs[1].samples + songs[2].samples, heard, 0f)
        assertTrue(rig.plans.all { it.reason == TransitionReason.OFF })
    }

    @Test
    fun `gapless information is respected`() {
        val whole = band(30.0, 120.0, level = 0.9)
        val delay = noise(1105.0 / 48_000)
        val padding = noise(900.0 / 48_000)
        val songs = listOf(whole.cut(0.0, 16.0), whole.cut(16.0, 30.0)).mapIndexed { i, part ->
            Song(delay.then(part).then(padding), delay = 1105, padding = 900, pair = if (i == 0) SongPair(TransitionRule.ALLOWED) else asIs)
        }
        assertArrayEquals(whole.samples, Rig().play(*songs.toTypedArray()), 0f)
    }

    @Test
    fun `an output that takes little, or nothing for a while, changes nothing`() {
        val songs = { arrayOf(Song(band(25.0, 120.0).fadedOut(6.0)), Song(band(20.0, 98.0, root = 147.0)), Song(chord(14.0), pair = asIs)) }
        val calm = Rig().play(*songs())
        val random = Random(3)
        val moods = listOf<(Rig) -> () -> Int>(
            { { random.nextInt(700) } },
            { { 1 + random.nextInt(3) * 400 } },
            { rig -> { if ((rig.output.written / 9_600) % 7 == 3 && random.nextInt(40) > 0) 0 else 960 } },
        )
        for (mood in moods) {
            val rig = Rig()
            rig.output.mood = mood(rig)
            val heard = rig.play(*songs())
            // the plan is made at another moment, but from the same music, so the result is the same
            assertArrayEquals(calm, heard, 0f)
        }
    }

    @Test
    fun `slow rounds of the player are no problem`() {
        val songs = { arrayOf(Song(band(25.0, 120.0).fadedOut(6.0)), Song(band(20.0, 98.0, root = 147.0))) }
        val rig = Rig().apply { roundMs = 250 }
        assertArrayEquals(Rig().play(*songs()), rig.play(*songs()), 0f)
        assertEquals(0L, rig.output.starved)
    }

    @Test
    fun `the start is not held up by looking ahead`() {
        val rig = Rig()
        rig.begin(listOf(Song(band(60.0, 120.0))))
        rig.round()
        assertTrue("only ${rig.output.written} frames after the first round", rig.output.written > 9_600)
        assertTrue(rig.engine.isFilling)
        repeat(100) { rig.round() }
        assertFalse(rig.engine.isFilling)
    }

    @Test
    fun `if the next song comes late, the first plays on and nothing hangs`() {
        val first = band(30.0, 120.0).fadedOut(8.0)
        val second = band(25.0, 90.0, root = 147.0)
        for (delay in listOf(0.0, 3.0, 6.0, 8.5, 9.5, 12.0)) {
            val rig = Rig()
            rig.delays = { if (it == 1) delay else 0.0 }
            val heard = rig.play(Song(first), Song(second))
            val plan = rig.plans.single()
            assertEquals("$delay s late", (plan.enterAt + second.frames - plan.skip).toInt(), heard.size / STEREO)
            // it can only be silent for as long as the song really was missing
            assertTrue(rig.output.starved / 48_000.0 <= maxOf(0.0, delay - 9.0))
            assertEndsLike(second, heard)
        }
    }

    @Test
    fun `a slow network leaves less overlap, not a hole`() {
        val rig = Rig().apply { speed = 1.6 }
        rig.play(Song(band(30.0, 120.0).fadedOut(8.0)), Song(band(25.0, 90.0, root = 147.0)))
        assertEquals(0L, rig.output.starved)
        assertTrue("${rig.plans.single()}", rig.plans.single().overlap > 24_000)
    }

    @Test
    fun `a seek forgets everything, also in the middle of an overlap`() {
        val first = band(30.0, 120.0).fadedOut(8.0)
        val second = band(25.0, 90.0, root = 147.0)
        val rig = Rig()
        rig.begin(listOf(Song(first), Song(second)))
        while (rig.position()?.first != 1) rig.round()
        repeat(50) { rig.round() }
        rig.seek(0, 12.0)
        while (!rig.isOver()) rig.round()
        assertEquals(2, rig.plans.size)
        assertEquals("the same way as the first time", rig.plans[0].enterAt - 12 * 48_000, rig.plans[1].enterAt, 4_800)
        val from = (12.0 * 48_000).toInt() / 1_152 * 1_152
        assertArrayEquals(
            first.samples.copyOfRange(from * STEREO, (from + 240_000) * STEREO), rig.output.audio.copyOf(240_000 * STEREO), 0f,
        )
        assertEndsLike(second, rig.output.audio)
    }

    @Test
    fun `one song on repeat has no seam`() {
        val loop = band(16.0, 120.0)
        val rig = Rig()
        assertArrayEquals(loop.samples + loop.samples + loop.samples, rig.play(Song(loop), Song(loop, pair = asIs), Song(loop, pair = asIs)), 0f)
    }

    @Test
    fun `jingles and very short songs are left alone`() {
        val songs = listOf(band(20.0, 120.0), tone(700.0, 0.4), tone(500.0, 0.003), band(5.0, 90.0), chord(3.0), band(18.0, 100.0))
        val rig = Rig()
        val heard = rig.play(*songs.map { Song(it) }.toTypedArray())
        assertArrayEquals(songs.fold(FloatArray(0)) { all, song -> all + song.samples }, heard, 0f)
        assertEquals(songs.indices.toList(), rig.shown.map { it.song }.distinct().let { if (2 in it) it else it.toMutableList().apply { add(2, 2) } })
        assertEquals(0L, rig.output.starved)
    }

    @Test
    fun `songs of all kinds can follow each other`() {
        val kinds = listOf(
            PcmFormat(PcmEncoding.BIT_16, 2, 44_100), PcmFormat(PcmEncoding.BIT_24, 2, 96_000), PcmFormat(PcmEncoding.FLOAT, 2, 48_000),
            PcmFormat(PcmEncoding.BIT_16, 1, 22_050), PcmFormat(PcmEncoding.BIT_32, 2, 88_200),
        )
        val rig = Rig()
        val heard = rig.play(*kinds.map { Song(band(16.0, 120.0, level = 0.7, rate = it.sampleRate).fadedOut(5.0), it) }.toTypedArray())
        assertEquals(List(4) { TransitionReason.FADE_OUT }, rig.plans.map { it.reason })
        val expected = rig.plans.sumOf { it.enterAt } + 16 * 48_000
        assertEquals(expected, heard.size / STEREO.toLong(), 5)
        assertEquals(0L, rig.output.starved)
        assertTrue(largest(heard) <= 1f)
    }

    @Test
    fun `a file that is longer or shorter than it says does not confuse the clock`() {
        for (says in listOf(24.0, 26.0)) {
            val rig = Rig()
            rig.play(Song(band(25.0, 120.0), saysSeconds = says), Song(band(20.0, 90.0), pair = asIs), Song(chord(13.0), pair = asIs))
            assertEquals("the title changes when the next song is heard", 25.0, rig.shown[1].outputFrame / 48_000.0, 0.02)
            assertEquals(0.0, rig.shown[1].seconds, 0.02)
        }
    }

    @Test
    fun `the last song plays to its very end`() {
        val song = band(14.0, 120.0).then(3.0)
        assertArrayEquals(song.samples, Rig().play(Song(song)), 0f)
    }

    private fun assertEndsLike(song: Sound, heard: FloatArray) {
        val tail = 10 * 48_000 * STEREO
        assertArrayEquals(song.samples.copyOfRange(song.samples.size - tail, song.samples.size), heard.copyOfRange(heard.size - tail, heard.size), 0f)
    }

    private fun assertEquals(message: String, expected: Long, actual: Long, tolerance: Int) =
        assertTrue("$message: $expected, but $actual", abs(expected - actual) <= tolerance)

    private fun assertEquals(expected: Long, actual: Long, tolerance: Int) = assertEquals("", expected, actual, tolerance)
}
