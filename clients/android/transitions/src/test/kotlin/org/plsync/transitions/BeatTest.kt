package org.plsync.transitions

import java.util.Random
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.sin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class BeatTest {
    @Test
    fun `drums are found to a few milliseconds, at any tempo`() {
        for (tempo in listOf(72.0, 90.0, 100.0, 120.0, 128.3, 140.0, 174.0)) for (first in listOf(0.1, 0.333)) {
            check("band $tempo", band(12.0, tempo, first), tempo, first)
        }
    }

    @Test
    fun `a fade-out, some noise and a human drummer don't matter`() {
        for (tempo in listOf(90.0, 128.0)) {
            check("faded $tempo", band(12.0, tempo, 0.1).fadedOut(10.0), tempo, 0.1)
            check("noisy $tempo", band(12.0, tempo, 0.1, 0.5) + noise(12.0, 0.1), tempo, 0.1)
        }
        for (seed in 1L..4L) {
            val random = Random(seed)
            check("human", hits(List(24) { 0.1 + it * 0.5 + 0.010 * random.nextGaussian() }), 120.0, 0.1)
        }
    }

    @Test
    fun `where nobody counts, no beat is made up`() {
        for (seed in 1L..6L) {
            val random = Random(seed)
            assertNull("noise", find(noise(12.0, seed = seed)))
            assertNull("random hits", find(hits(List(24) { random.nextDouble() * 12 })))
            var at = 0.0
            assertNull("a loose rhythm", find(hits(List(20) { at += 0.6 * (1 + 0.25 * random.nextGaussian()); at })))
        }
        for (root in listOf(110.0, 220.0, 331.0)) assertNull("a chord", find(chord(12.0, root)))
        assertNull("a slow swell", find(chord(12.0).shaped { 0.6 + 0.4 * sin(2 * PI * 1.7 * it) }))
        assertNull("it gets faster", find(hits(generateSequence(0.0) { it + 0.62 - 0.025 * it }.takeWhile { it < 12 }.toList())))
        assertNull("silence", find(silence(12.0)))
        assertNull("too short", find(band(3.0, 120.0)))
    }

    private fun check(name: String, song: Sound, tempo: Double, first: Double) {
        val beat = find(song)
        assertNotNull(name, beat)
        val ratio = beat!!.perMinute / tempo
        assertEquals("$name: ${beat.perMinute} beats a minute", 1.0, if (ratio > 1.5) ratio / 2 else ratio, 0.002)
        val wanted = (first + 10 * 60 / tempo) * song.rate
        assertEquals("$name: the beat is off (in ms)", 0.0, abs(beat.closestTo(wanted) - wanted) / song.rate * 1000, 6.0)
    }

    private fun find(song: Sound): Beat? = findBeat(
        findOnsets(song.rate, 0, song.frames) { at, to, count ->
            System.arraycopy(song.samples, at.toInt() * STEREO, to, 0, count * STEREO)
        },
        song.rate,
    )

    private fun hits(times: List<Double>) = sound(12.0, 48_000) { t ->
        times.sumOf { if (t < it) 0.0 else 0.3 * sin(2500 * (t - it)) * exp(-(t - it) * 12) }.toFloat()
    }
}
