package org.plsync.transitions.tools

import java.awt.Color
import java.awt.Graphics2D
import java.awt.RenderingHints
import java.awt.image.BufferedImage
import java.io.File
import javax.imageio.ImageIO
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.log10
import kotlin.math.pow
import kotlin.math.sqrt
import org.plsync.transitions.Fourier
import org.plsync.transitions.STEREO
import org.plsync.transitions.Sound
import org.plsync.transitions.TransitionPlan
import org.plsync.transitions.rms

/**
 * A transition from eight seconds before to eight seconds after it. Above: how loud the ending song (orange), the next
 * one (blue) and the mix (white) are. Below: the frequencies in the mix.
 */
internal class TransitionPicture(
    private val ending: Sound,
    private val next: Sound,
    private val mix: Sound,
    /** Place of both songs' first frames in the mix. */
    private val endingStart: Long,
    private val nextStart: Long,
    private val plan: TransitionPlan,
) {
    private val enter = (endingStart + plan.enterAt) / mix.rate.toDouble()
    private val leave = (endingStart + plan.leaveAt) / mix.rate.toDouble()
    private val from = enter - 8
    private val until = leave + 8

    fun save(file: File) {
        val image = BufferedImage(WIDTH, TOP + LEVELS + GAP + SOUND, BufferedImage.TYPE_INT_RGB)
        val g = image.createGraphics()
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
        g.color = Color(0x15161c)
        g.fillRect(0, 0, image.width, image.height)
        spectrogram(image)
        grid(g)
        levels(g, ending, endingStart, Color(0xf5a04a))
        levels(g, next, nextStart, Color(0x5aa9f0))
        levels(g, mix, 0, Color.WHITE)
        g.color = Color.WHITE
        g.drawString(plan.toString(), 8, 18)
        ImageIO.write(image, "png", file)
    }

    private fun x(seconds: Double) = ((seconds - from) / (until - from) * WIDTH).toInt()
    private fun y(db: Double) = TOP + (-db.coerceIn(-60.0, 0.0) / 60 * LEVELS).toInt()

    private fun grid(g: Graphics2D) {
        for (db in 0 downTo -60 step 12) {
            g.color = Color(0x34363f)
            g.drawLine(0, y(db.toDouble()), WIDTH, y(db.toDouble()))
            g.color = Color(0x9a9ca6)
            g.drawString("$db dB", 4, y(db.toDouble()) - 3)
        }
        for (second in from.toInt()..until.toInt()) g.drawLine(x(second.toDouble()), TOP + LEVELS, x(second.toDouble()), TOP + LEVELS + 4)
        g.color = Color(0x6fd08c)
        for (time in listOf(enter, leave)) g.drawLine(x(time), TOP, x(time), TOP + LEVELS + GAP + SOUND)
        g.color = Color(0x9a9ca6)
        for (hz in listOf(100, 1000, 10_000)) g.drawString("$hz Hz", 4, TOP + LEVELS + GAP + SOUND - (place(hz.toDouble()) * SOUND).toInt())
    }

    /** Loudness in steps of 50 ms. */
    private fun levels(g: Graphics2D, sound: Sound, start: Long, color: Color) {
        g.color = color
        var lastX = -1
        var lastY = 0
        var time = from
        while (time < until) {
            val at = ((time - start.toDouble() / mix.rate) * sound.rate).toInt()
            val length = sound.rate / 20
            if (at >= 0 && at + length <= sound.frames) {
                val y = y(20 * log10(rms(sound.samples, at, at + length) + 1e-9))
                if (lastX >= 0) g.drawLine(lastX, lastY, x(time), y)
                lastX = x(time)
                lastY = y
            }
            time += 0.05
        }
    }

    private fun spectrogram(image: BufferedImage) {
        val fourier = Fourier(WINDOW)
        for (x in 0 until WIDTH) {
            val at = ((from + x.toDouble() / WIDTH * (until - from)) * mix.rate).toInt() - WINDOW / 2
            if (at < 0 || at + WINDOW > mix.frames) continue
            val real = FloatArray(WINDOW) {
                val sum = mix.samples[STEREO * (at + it)] + mix.samples[STEREO * (at + it) + 1]
                (sum * (0.5 - 0.5 * cos(2 * PI * it / WINDOW))).toFloat()
            }
            val imaginary = FloatArray(WINDOW)
            fourier.transform(real, imaginary)
            for (y in 0 until SOUND) {
                val hz = LOWEST * (HIGHEST / LOWEST).pow(y.toDouble() / SOUND)
                val bin = (hz * WINDOW / mix.rate).toInt()
                val size = sqrt((real[bin] * real[bin] + imaginary[bin] * imaginary[bin]).toDouble()) / (WINDOW / 2)
                val heat = ((20 * log10(size + 1e-9) + 80) / 70).coerceIn(0.0, 1.0)
                image.setRGB(x, TOP + LEVELS + GAP + SOUND - 1 - y, color(heat))
            }
        }
    }

    /** Height of a frequency in the lower picture, from 0 to 1. */
    private fun place(hz: Double) = log10(hz / LOWEST) / log10(HIGHEST / LOWEST)

    /** Dark blue, violet, orange, light yellow. */
    private fun color(heat: Double): Int {
        val step = (heat * (COLORS.size - 1)).toInt().coerceAtMost(COLORS.size - 2)
        val part = heat * (COLORS.size - 1) - step
        fun mix(shift: Int): Int {
            val a = COLORS[step] shr shift and 255
            val b = COLORS[step + 1] shr shift and 255
            return (a + part * (b - a)).toInt() shl shift
        }
        return mix(16) or mix(8) or mix(0)
    }

    private companion object {
        const val WIDTH = 1200
        const val TOP = 40
        const val LEVELS = 260
        const val GAP = 14
        const val SOUND = 300
        const val WINDOW = 4096
        const val LOWEST = 40.0
        const val HIGHEST = 16_000.0
        val COLORS = listOf(0x0d0e14, 0x3b1f63, 0xb8405e, 0xf59b42, 0xfff3c4)
    }
}
