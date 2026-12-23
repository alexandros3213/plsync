package org.plsync.transitions

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Where something new starts to sound (a drum, a chord, a word): one value about every 5 ms, high where many
 * frequencies get louder at once. Steady sounds give nothing, however loud they are.
 */
internal class Onsets(
    val values: FloatArray,
    /** Frames of the song from one value to the next. */
    val step: Int,
    /** The frame of the song the first value stands for. */
    val from: Long,
)

/** Looks at [frames] frames of a song from [from] on. [read] copies stereo frames out of the song. */
internal fun findOnsets(rate: Int, from: Long, frames: Int, read: (at: Long, to: FloatArray, count: Int) -> Unit): Onsets {
    // about 12 kHz mono is plenty for rhythm, and a quarter of the work
    val shrink = max(1, (rate / 12_000.0).roundToInt())
    val mono = shrinkToMono(from, frames / shrink, shrink, read)
    val count = max(0, (mono.size - WINDOW) / HOP + 1)
    val values = FloatArray(count)
    val spectra = Array(4) { FloatArray(WINDOW / 2) }
    val fourier = Fourier(WINDOW)
    val shape = FloatArray(WINDOW) { (0.5 - 0.5 * cos(2 * PI * (it + 0.5) / WINDOW)).toFloat() }
    val a = FloatArray(WINDOW)
    val b = FloatArray(WINDOW)
    for (i in 0 until count step 2) {
        // two windows at once: one as the real part, the next one as the imaginary part
        for (k in 0 until WINDOW) {
            a[k] = mono[i * HOP + k] * shape[k]
            b[k] = if (i + 1 < count) mono[(i + 1) * HOP + k] * shape[k] else 0f
        }
        fourier.transform(a, b)
        val first = spectra[i % 4]
        val second = spectra[(i + 1) % 4]
        for (k in 1 until WINDOW / 2) {
            val m = WINDOW - k
            first[k] = loudness(a[k] + a[m], b[k] - b[m])
            second[k] = loudness(b[k] + b[m], a[m] - a[k])
        }
        // compared with two steps ago: one step is too short for a soft start to show
        if (i >= 2) values[i] = rise(spectra[(i + 2) % 4], first)
        if (i >= 2 && i + 1 < count) values[i + 1] = rise(spectra[(i + 3) % 4], second)
    }
    return Onsets(aboveAverage(values), HOP * shrink, from + (WINDOW / 2 + SEEN_AT) * shrink)
}

private fun rise(before: FloatArray, now: FloatArray): Float {
    var sum = 0f
    for (k in 1 until now.size) sum += max(0f, now[k] - before[k])
    return sum
}

/**
 * How loud a frequency is, on a logarithmic scale: a start in quiet music counts as much as one in loud music.
 * The bits of a float already are a logarithm, near enough for this and much faster than the real one.
 */
private fun loudness(real: Float, imaginary: Float): Float =
    (1 + SCALE * (real * real + imaginary * imaginary)).toRawBits() * (1f / (1 shl 23))

private fun shrinkToMono(from: Long, count: Int, shrink: Int, read: (Long, FloatArray, Int) -> Unit): FloatArray {
    val mono = FloatArray(count)
    val part = FloatArray(PART * shrink * STEREO)
    var done = 0
    var power = 0.0
    while (done < count) {
        val n = min(PART, count - done)
        read(from + done.toLong() * shrink, part, n * shrink)
        for (i in 0 until n) {
            var sum = 0f
            for (k in i * shrink * STEREO until (i + 1) * shrink * STEREO) sum += part[k]
            mono[done + i] = sum
            power += sum * sum
        }
        done += n
    }
    // all songs at the same loudness, so that one scale fits them
    val average = sqrt(power / max(1, count)).toFloat()
    if (average > 0) for (i in mono.indices) mono[i] /= average
    return mono
}

/** What stands out of its surroundings (half a second). */
private fun aboveAverage(values: FloatArray): FloatArray {
    val sums = DoubleArray(values.size + 1)
    for (i in values.indices) sums[i + 1] = sums[i] + values[i]
    return FloatArray(values.size) {
        val start = max(0, it - AROUND)
        val end = min(values.size, it + AROUND + 1)
        max(0f, values[it] - ((sums[end] - sums[start]) / (end - start)).toFloat())
    }
}

private const val WINDOW = 256
private const val HOP = 64
private const val PART = 1024
private const val AROUND = 47

/** Frequencies more than 40 dB below the average sound hardly count: they are noise. */
private const val SCALE = (100f * 2 / WINDOW) * (100f * 2 / WINDOW)

/** The curve peaks when a new sound has reached this far into the window, counted from the middle. */
private const val SEEN_AT = 24

/** The fast Fourier transform for one length, a power of two. */
internal class Fourier(private val size: Int) {
    private val bits = Integer.numberOfTrailingZeros(size)
    private val cosines = FloatArray(size / 2) { cos(2 * PI * it / size).toFloat() }
    private val sines = FloatArray(size / 2) { -sin(2 * PI * it / size).toFloat() }

    init {
        require(size == 1 shl bits) { "$size is not a power of two" }
    }

    fun transform(real: FloatArray, imaginary: FloatArray) {
        for (i in 0 until size) {
            val j = Integer.reverse(i) ushr (32 - bits)
            if (j > i) {
                real[i] = real[j].also { real[j] = real[i] }
                imaginary[i] = imaginary[j].also { imaginary[j] = imaginary[i] }
            }
        }
        var half = 1
        while (half < size) {
            val turn = size / (2 * half)
            var group = 0
            while (group < size) {
                for (k in 0 until half) {
                    val a = group + k
                    val b = a + half
                    val c = cosines[k * turn]
                    val s = sines[k * turn]
                    val re = real[b] * c - imaginary[b] * s
                    val im = real[b] * s + imaginary[b] * c
                    real[b] = real[a] - re
                    imaginary[b] = imaginary[a] - im
                    real[a] += re
                    imaginary[a] += im
                }
                group += 2 * half
            }
            half *= 2
        }
    }
}
