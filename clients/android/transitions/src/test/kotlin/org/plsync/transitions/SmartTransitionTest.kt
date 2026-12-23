package org.plsync.transitions

import kotlin.math.abs
import kotlin.math.log10
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Every kind of ending meets every kind of start: is the decision a sensible one, and does it sound right? */
class SmartTransitionTest {
    private val rate = 48_000

    // -- endings
    private val fadesOut = band(30.0, 120.0).fadedOut(9.0).then(1.5)
    private val ringsOut = band(24.0, 120.0).then(chord(5.0, level = 0.9).shaped(decay(5.0))).then(1.0)
    private val stops = band(25.0, 120.0).then(chord(0.4, level = 0.9).shaped(decay(0.4))).then(2.0)
    private val runs = band(25.0, 120.0)

    // -- starts, some with dead air in front
    private val straight = silence(0.7).then(band(25.0, 98.0, root = 147.0))
    private val sameBeat = silence(0.3).then(band(25.0, 120.4, root = 147.0))
    private val slow = silence(0.5).then(chord(4.0, 330.0, 0.05).fadedIn(2.0)).then(band(22.0, 98.0, root = 147.0))

    @Test
    fun `under a fade-out the next song starts when the first is 8 to 12 dB down`() {
        val (plan, heard) = join(fadesOut, straight)
        assertEquals("$plan", TransitionReason.FADE_OUT, plan.reason)
        assertDepthAtStart(plan, fadesOut, -12.5, -7.5)
        assertSeconds(1.5, 8.0, plan.overlap)
        // the first song keeps its own fade until then
        assertArrayEquals(fadesOut.samples.copyOf((plan.enterAt.toInt() - rate) * STEREO), heard.copyOf((plan.enterAt.toInt() - rate) * STEREO), 0f)
    }

    @Test
    fun `a last chord may ring before the next song comes`() {
        val (plan, _) = join(ringsOut, straight)
        assertEquals("$plan", TransitionReason.RINGING_OUT, plan.reason)
        val sinceChord = (plan.enterAt + firstSound(plan)) / rate.toDouble() - 24
        assertTrue("$plan: $sinceChord s after the chord", sinceChord in 0.4..1.5)
    }

    @Test
    fun `a sudden stop is followed by a short breath`() {
        val (plan, heard) = join(stops, straight)
        assertEquals("$plan", TransitionReason.SUDDEN_STOP, plan.reason)
        assertEquals(0, plan.overlap)
        val quiet = longestSilence(heard, 24 * rate, 27 * rate)
        assertTrue("$quiet s of silence", quiet in 0.02..0.2)
    }

    @Test
    fun `a song that is cut off steps back, and the first beat of the next one is heard`() {
        val (plan, heard) = join(runs, straight)
        assertEquals("$plan", TransitionReason.STEP_BACK, plan.reason)
        // when the first beat comes, the ending song is at least 7 dB down
        val beat = (plan.enterAt + firstSound(plan)).toInt()
        val left = rms(heard, beat - rate / 4, beat) / rms(runs.samples, beat - rate / 4, beat)
        assertTrue("$plan: still at ${20 * log10(left)} dB", 20 * log10(left) in -14.0..-6.5)
        assertSeconds(1.0, 3.0, plan.overlap)
    }

    @Test
    fun `two running songs with the same beat are mixed beat on beat`() {
        val (plan, _) = join(runs, sameBeat)
        assertEquals("$plan", TransitionReason.SAME_BEAT, plan.reason)
        assertSeconds(2.0, 5.0, plan.overlap)
        assertBeatsMeet(plan, 0.5, 0.3, 60 / 120.4)
        assertTrue(plan.bassSwap > 0 && plan.nextBassWaits)
    }

    @Test
    fun `in a fade-out the beats meet as well`() {
        for (offset in listOf(0.0, 0.11, 0.23, 0.37)) {
            val (plan, _) = join(fadesOut, silence(0.4 + offset).then(band(25.0, 123.0, root = 147.0)))
            assertEquals("$plan", TransitionReason.FADE_OUT, plan.reason)
            assertTrue("$plan", abs(plan.notes.beatShift) <= rate / 4 + 480)
            assertBeatsMeet(plan, 0.5, 0.4 + offset, 60 / 123.0, early = true)
        }
    }

    @Test
    fun `a quiet intro may lie under the end, but its first loud moment never meets a loud song`() {
        for (ending in listOf(fadesOut, ringsOut, stops, runs)) {
            val (plan, heard) = join(ending, slow)
            assertEquals("$plan", OpeningKind.SLOW, plan.notes.opening)
            assertSeconds(0.5, 8.0, plan.overlap)
            // 4.5 s into the next song its drums start
            val loud = plan.enterAt + (4.5 * rate).toLong() - plan.skip
            assertTrue("$plan", loud > plan.leaveAt || depth(ending, loud) < -8)
            assertTrue(largest(heard) <= 1f)
        }
    }

    @Test
    fun `a song of four minutes is judged like a short one`() {
        val music = band(20.0, 120.0)
        val end = fadesOut.cut(10.0, fadesOut.seconds)
        val (short, long) = listOf(1, 12).map { times ->
            val levels = LevelTrack(rate)
            repeat(times) { levels.add(music.samples, 0, music.frames) }
            levels.add(end.samples, 0, end.frames)
            levels.finish()
            times * music.frames to findEnding(levels, times.toLong() * music.frames + end.frames)
        }
        assertEquals(EndingKind.FADE_OUT, long.second.kind)
        assertEquals(short.second.loudness, long.second.loudness, 0.5f)
        for (db in listOf(3f, 10f, 20f)) {
            val places = listOf(short, long).map { (before, ending) -> (ending.below(db) - before) / rate.toDouble() }
            assertEquals("$db dB down", places[0], places[1], 0.15)
        }
        assertEquals((short.second.audibleEnd - short.first) / 480, (long.second.audibleEnd - long.first) / 480)
    }

    @Test
    fun `dead air is cut, but never music`() {
        val (plan, _) = join(silence(1.0).then(chord(20.0)).then(chord(2.0, level = 0.5).shaped(decay(2.0))).then(6.0), silence(3.0).then(band(20.0, 100.0)))
        assertSeconds(4.5, 6.5, plan.notes.cutAtEnd)
        assertSeconds(2.9, 2.96, plan.skip)
        // quiet music is not dead air: 25 dB below the rest is still far above the limit
        val (quiet, _) = join(chord(20.0).then(chord(6.0) * 0.05), chord(5.0, 330.0) * 0.05 then band(20.0, 100.0))
        assertTrue("$quiet", quiet.notes.cutAtEnd < rate / 10 && quiet.skip == 0L)
    }

    @Test
    fun `after the overlap the next song is untouched`() {
        for (ending in listOf(fadesOut, ringsOut, stops, runs)) for (next in listOf(straight, sameBeat, slow)) {
            val (plan, heard) = join(ending, next)
            // the limiter gets 0.17 s to let go, if it had something to do at all
            val clear = plan.leaveAt.toInt() + rate / 5
            val inNext = (clear - plan.enterAt + plan.skip).toInt()
            assertArrayEquals("$plan", next.samples.copyOfRange(inNext * STEREO, next.samples.size), heard.copyOfRange(clear * STEREO, heard.size), 0f)
            assertEquals("$plan", plan.enterAt + next.frames - plan.skip, heard.size / STEREO.toLong())
            assertSeconds(0.0, 8.0, plan.overlap)
        }
    }

    @Test
    fun `two songs at full level together never clip`() {
        val loud = band(25.0, 120.0, level = 1.35)
        val (plan, heard) = join(loud, silence(0.2).then(band(25.0, 120.0, root = 147.0, level = 1.35)))
        assertTrue("$plan", plan.overlap > rate)
        // each song alone may do what it likes; the mix must not go beyond
        assertTrue("${largest(heard)}", largest(heard) <= maxOf(1f, largest(loud.samples)))
        val songs = arrayOf(Song(loud), Song(band(25.0, 90.0, root = 147.0, level = 1.35)))
        val fade = Rig(settings = TransitionSettings(TransitionMode.FADE, 6f)).play(*songs)
        assertTrue(largest(fade) <= maxOf(1f, largest(loud.samples)))
        assertNoClicks(fade)
    }

    @Test
    fun `a much louder song starts softer and comes back to its own level`() {
        val (plan, heard) = join(fadesOut * 0.3, straight)
        assertEquals("$plan", -5f, plan.startGainDb, 0.01f)
        val at = { seconds: Double ->
            val out = (plan.enterAt + seconds * rate).toInt()
            val own = (plan.skip + seconds * rate).toInt()
            20 * log10(rms(heard, out, out + rate / 2) / rms(straight.samples, own, own + rate / 2))
        }
        assertEquals(-5.0 * (1 - 3.25 / 8), at(3.0), 0.25)
        assertEquals(-5.0 * (1 - 6.25 / 8), at(6.0), 0.1)
        assertEquals(0.0, at(8.5), 0.0)
        val (up, louder) = join(fadesOut, straight * 0.3)
        assertTrue("$up", up.startGainDb in 1f..5f)
        assertTrue(largest(louder) <= 1f)
        // ReplayGain knows better than a few seconds of music
        val (told, _) = join(fadesOut, straight * 0.5, SongPair(TransitionRule.ALLOWED, endingGainDb = -9f, startingGainDb = -4f))
        assertEquals(2f, told.startGainDb, 0.01f)
    }

    @Test
    fun `a fixed fade is as long as you want it and keeps the loudness`() {
        for (seconds in listOf(1f, 4f, 8f, 12f)) {
            val rig = Rig(settings = TransitionSettings(TransitionMode.FADE, seconds))
            val heard = rig.play(Song(noise(60.0, 0.1).then(3.0)), Song(silence(2.0).then(noise(60.0, 0.1, seed = 5))))
            val plan = rig.plans.single()
            // The player opens the next song ten seconds before the end. Three of them are silent here, and half a
            // second is on its way to the speaker already: there is no room for longer fades.
            val possible = minOf(seconds.toDouble(), 6.2)
            assertEquals("$plan", possible, plan.overlap / rate.toDouble(), 0.35)
            for (part in 1..9) {
                val at = (plan.enterAt + plan.overlap * part / 10).toInt()
                assertEquals("$plan at $part/10", 0.0, 20 * log10(rms(heard, at - 2_400, at + 2_400) / 0.1), 0.5)
            }
        }
    }

    @Test
    fun `looking at two songs and mixing them is quick`() {
        val songs = arrayOf(Song(runs), Song(sameBeat))
        val times = (1..6).map {
            val rig = Rig()
            var worst = 0L
            var last = System.nanoTime()
            var before = 0
            rig.everyRound = {
                val now = System.nanoTime()
                if (rig.plans.size > before) worst = now - last
                before = rig.plans.size
                last = now
            }
            rig.play(*songs)
            worst / 1e6
        }
        println("the round with the plan took ${times.map { Math.round(it) }} ms")
        assertTrue("$times", times.drop(1).min() < 100)
    }

    // -- helpers ------------------------------------------------------------------------------------

    private fun join(first: Sound, second: Sound, pair: SongPair = SongPair(TransitionRule.ALLOWED)): Pair<TransitionPlan, FloatArray> {
        val rig = Rig()
        val heard = rig.play(Song(first), Song(second, pair = pair))
        assertEquals("no hole", 0L, rig.output.starved)
        val plan = rig.plans.single()
        assertNoClicks(heard)
        // the player changes to the next song in the moment it sets in
        val shown = rig.shown.single { it.song == 1 }
        assertEquals(plan.enterAt / rate.toDouble(), shown.outputFrame / rate.toDouble(), 0.011)
        assertEquals(plan.skip / rate.toDouble(), shown.seconds, 0.011)
        assertNotNull(plan.notes.ending)
        return plan to heard
    }

    private fun assertSeconds(from: Double, to: Double, frames: Long) =
        assertTrue("${frames.toDouble() / rate} s is not in $from..$to", frames in (from * rate).toLong()..(to * rate).toLong())

    /** From the first frame of the next song that is played to its first sound. */
    private fun firstSound(plan: TransitionPlan): Long = if (plan.skip > 0) (KEPT_SILENCE * rate).toLong() else 0

    /** How far a song is below its full level at a frame, in dB. */
    private fun depth(song: Sound, frame: Long): Double {
        val level = rms(song.samples, frame.toInt() - rate / 2, frame.toInt() + rate / 2)
        return 20 * log10(level / rms(song.samples, 10 * rate, 20 * rate))
    }

    private fun assertDepthAtStart(plan: TransitionPlan, song: Sound, from: Double, to: Double) {
        val depth = depth(song, plan.enterAt + firstSound(plan))
        assertTrue("$plan: at $depth dB", depth in from..to)
    }

    private fun assertBeatsMeet(plan: TransitionPlan, beat: Double, nextFirst: Double, nextBeat: Double, early: Boolean = false) {
        // where the beats of the next song fall on the clock of the ending one
        val shift = (plan.enterAt - plan.skip) / rate.toDouble() + nextFirst
        val count = if (early) 1 else (plan.overlap / rate.toDouble() / nextBeat / 2).toInt()
        val at = shift + count * nextBeat
        val off = at / beat - Math.rint(at / beat)
        assertEquals("$plan: the beats are apart (in ms)", 0.0, off * beat * 1000, 25.0)
    }

    private fun longestSilence(audio: FloatArray, from: Int, until: Int): Double {
        var longest = 0
        var start = from
        for (i in from until until) if (abs(audio[STEREO * i]) > 0.01) {
            longest = maxOf(longest, i - start)
            start = i
        }
        return longest / rate.toDouble()
    }

    /** No sample may jump further than drums do. */
    private fun assertNoClicks(audio: FloatArray) {
        var worst = 0f
        for (i in STEREO until audio.size) worst = maxOf(worst, abs(audio[i] - audio[i - STEREO]))
        assertTrue("a jump of $worst", worst < 1.2f)
    }
}
