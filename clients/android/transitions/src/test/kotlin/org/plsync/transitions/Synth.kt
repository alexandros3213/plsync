package org.plsync.transitions

import java.util.Random
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin

/** Made-up music for the tests: stereo floats, and small functions that change them. */
internal class Sound(val samples: FloatArray, val rate: Int) {
    val frames: Int get() = samples.size / STEREO
    val seconds: Double get() = frames.toDouble() / rate

    fun left(frame: Int): Float = samples[STEREO * frame]

    /** Multiplies by a gain that depends on the time in seconds. */
    fun shaped(gain: (Double) -> Double) = Sound(
        FloatArray(samples.size) { (samples[it] * gain((it / STEREO).toDouble() / rate)).toFloat() }, rate,
    )

    fun fadedOut(seconds: Double): Sound {
        val start = this.seconds - seconds
        return shaped { if (it < start) 1.0 else 1 - (it - start) / seconds }
    }

    fun fadedIn(seconds: Double): Sound = shaped { min(1.0, it / seconds) }

    operator fun plus(other: Sound): Sound {
        val longer = if (samples.size >= other.samples.size) samples else other.samples
        return Sound(FloatArray(longer.size) { samples.getOrElse(it) { 0f } + other.samples.getOrElse(it) { 0f } }, rate)
    }

    infix fun then(other: Sound) = Sound(samples + other.samples, rate)

    fun then(silence: Double) = then(silence(silence, rate))

    fun cut(from: Double, to: Double) =
        Sound(samples.copyOfRange((from * rate).toInt() * STEREO, (to * rate).toInt() * STEREO), rate)

    operator fun times(gain: Double) = shaped { gain }
}

internal fun silence(seconds: Double, rate: Int = 48_000) = Sound(FloatArray((seconds * rate).toInt() * STEREO), rate)

internal fun tone(hz: Double, seconds: Double, level: Double = 0.3, rate: Int = 48_000) =
    sound(seconds, rate) { (level * sin(2 * PI * hz * it)).toFloat() }

/** A held chord with some overtones, a little different on both sides. */
internal fun chord(seconds: Double, root: Double = 220.0, level: Double = 0.25, rate: Int = 48_000): Sound {
    val notes = listOf(1.0, 1.26, 1.5, 2.0, 3.0)
    val left = sound(seconds, rate) { t -> notes.sumOf { sin(2 * PI * root * it * t) }.toFloat() / 5 * level.toFloat() }
    val right = sound(seconds, rate) { t -> notes.sumOf { sin(2 * PI * root * it * 1.003 * t + it) }.toFloat() / 5 * level.toFloat() }
    return Sound(FloatArray(left.samples.size) { if (it % 2 == 0) left.samples[it] else right.samples[it] }, rate)
}

internal fun noise(seconds: Double, level: Double = 0.2, rate: Int = 48_000, seed: Long = 1): Sound {
    val random = Random(seed)
    return Sound(FloatArray((seconds * rate).toInt() * STEREO) { (random.nextGaussian() * level).toFloat() }, rate)
}

/** Kick on every beat, snare on every second, hi-hats in between, bass and chords: enough of a band to test with. */
internal fun band(seconds: Double, tempo: Double, firstBeat: Double = 0.0, level: Double = 1.0, rate: Int = 48_000, root: Double = 110.0): Sound {
    val beat = 60 / tempo
    val random = Random(7)
    val hiss = FloatArray(rate) { (random.nextGaussian()).toFloat() }
    val chords = listOf(1.0, 1.335, 1.498, 0.891)
    return sound(seconds, rate) { t ->
        val since = t - firstBeat
        if (since < 0) return@sound 0f
        val number = (since / beat).toInt()
        val x = since - number * beat
        val kick = 0.5 * sin(2 * PI * (48 * x + 9 * (1 - exp(-x * 30)))) * exp(-x * 9)
        val snare = if (number % 2 == 1) 0.25 * hiss[(x * rate).toInt() % rate] * exp(-x * 16) else 0.0
        val half = since % (beat / 2)
        val hat = 0.08 * hiss[((half * rate).toInt() * 7 + 11) % rate] * exp(-half * 60)
        val note = root * chords[(number / 4) % 4]
        val bass = 0.16 * sin(2 * PI * note / 2 * since)
        val pad = 0.05 * (sin(2 * PI * note * 2 * since) + sin(2 * PI * note * 2.52 * since) + sin(2 * PI * note * 3 * since))
        ((kick + snare + hat + bass + pad) * level * 0.8).toFloat()
    }
}

internal fun sound(seconds: Double, rate: Int, sample: (Double) -> Float): Sound {
    val frames = (seconds * rate).toInt()
    val samples = FloatArray(frames * STEREO)
    for (i in 0 until frames) {
        val value = sample(i.toDouble() / rate)
        samples[STEREO * i] = value
        samples[STEREO * i + 1] = value
    }
    return Sound(samples, rate)
}

/** Dies away by 60 dB in [seconds]. */
internal fun decay(seconds: Double): (Double) -> Double = { 10.0.pow(-3 * it / seconds) }

internal fun rms(samples: FloatArray, from: Int = 0, until: Int = samples.size / STEREO): Double {
    var sum = 0.0
    for (i in from * STEREO until until * STEREO) sum += samples[i].toDouble() * samples[i]
    return kotlin.math.sqrt(sum / max(1, (until - from) * STEREO))
}

internal fun largest(samples: FloatArray): Float = samples.maxOf { abs(it) }
