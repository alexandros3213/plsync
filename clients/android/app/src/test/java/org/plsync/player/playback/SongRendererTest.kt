package org.plsync.player.playback

import android.app.Application
import android.media.MediaCodecInfo.CodecCapabilities
import android.media.MediaCrypto
import android.media.MediaFormat
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Surface
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.Clock
import androidx.media3.common.util.Util
import androidx.media3.decoder.DecoderInputBuffer
import androidx.media3.exoplayer.FormatHolder
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.RendererConfiguration
import androidx.media3.exoplayer.analytics.PlayerId
import androidx.media3.exoplayer.audio.AudioRendererEventListener
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil
import androidx.media3.exoplayer.source.MediaSource.MediaPeriodId
import androidx.media3.exoplayer.source.SampleStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.roundToInt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.plsync.transitions.SongPair
import org.plsync.transitions.TransitionRule
import org.plsync.transitions.TransitionSettings
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.MediaCodecInfoBuilder
import org.robolectric.shadows.MediaCodecInfoBuilder.CodecCapabilitiesBuilder
import org.robolectric.shadows.ShadowMediaCodec
import org.robolectric.shadows.ShadowMediaCodec.CodecConfig
import org.robolectric.shadows.ShadowMediaCodecList

/**
 * From the file to the audio output, with decoders that behave like those on real phones. The first one here is that
 * of a Galaxy S24: asked for floats, it says yes and writes 16-bit numbers. Taken for floats they are noise at full
 * volume, and that is what the app once played.
 */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [35])
class SongRendererTest {
    private val speaker = FakeSpeaker()
    private val used = mutableListOf<String>()
    private var heard = emptyList<Float>()

    @Before
    fun setUpDecoders() {
        MediaCodecUtil.clearDecoderInfoCache()
        // the phone's list starts with the ones of its maker, too
        install("c2.sec.flac.decoder", MimeTypes.AUDIO_FLAC) { asked, bits -> if (bits == 16) C.ENCODING_PCM_16BIT else asked }
        install("c2.android.flac.decoder", MimeTypes.AUDIO_FLAC) { asked, _ -> asked }
        install("c2.sec.mp3.decoder", MimeTypes.AUDIO_MPEG) { _, _ -> C.ENCODING_PCM_16BIT }
    }

    @Test
    fun `a decoder that promises floats and writes something else does no harm`() {
        play(song(MimeTypes.AUDIO_FLAC, bits = 16))
        assertHeard(bits = 16)
    }

    @Test
    fun `a song with 24 bits keeps them all`() {
        play(song(MimeTypes.AUDIO_FLAC, bits = 24))
        assertHeard(bits = 24)
        assertEquals("the same decoder on every phone", listOf("c2.android.flac.decoder"), used)
    }

    @Test
    fun `an MP3 is none of our business`() {
        play(song(MimeTypes.AUDIO_MPEG))
        assertHeard(bits = 16)
    }

    @Test
    fun `songs of every kind can follow each other`() {
        val songs = listOf(24, 16, 24, 16).map { song(MimeTypes.AUDIO_FLAC, it) } + song(MimeTypes.AUDIO_MPEG)
        play(*songs.toTypedArray())
        assertHeard(bits = 16, songs = 5)
    }

    private fun song(type: String, bits: Int? = null): Format = Format.Builder().setSampleMimeType(type)
        .setChannelCount(2).setSampleRate(RATE).setMaxInputSize(PACKET_BYTES)
        .setPcmEncoding(bits?.let(Util::getPcmEncoding) ?: Format.NO_VALUE)
        .build()

    /** Does what the player does with its audio renderer, until everything was heard. */
    private fun play(vararg songs: Format) {
        val rules = object : TransitionRules {
            override val settings = TransitionSettings()
            override fun between(ending: MediaItem, next: MediaItem) = SongPair(TransitionRule.AS_IS)
        }
        val events = object : AudioRendererEventListener {
            override fun onAudioDecoderInitialized(decoderName: String, initializedTimestampMs: Long, initializationDurationMs: Long) {
                used += decoderName
            }
        }
        val sink = TransitionAudioSink(speaker, RATE, rules)
        val renderer = SongRenderer(RuntimeEnvironment.getApplication(), Handler(Looper.getMainLooper()), events, sink)
        renderer.init(0, PlayerId.UNSET, Clock.DEFAULT)
        val seconds = PACKETS * PACKET_FRAMES * 1_000_000L / RATE
        songs.forEachIndexed { index, format ->
            val startUs = index * seconds
            val id = MediaPeriodId(index)
            if (index == 0) {
                renderer.enable(RendererConfiguration.DEFAULT, arrayOf(format), Packets(format, startUs), 0, false, true, startUs, startUs, id)
                renderer.start()
            } else {
                renderer.replaceStream(arrayOf(format), Packets(format, startUs), startUs, startUs, id)
            }
            if (index == songs.lastIndex) renderer.setCurrentStreamFinal()
            rounds(renderer) { renderer.hasReadStreamToEnd() }
        }
        rounds(renderer) { renderer.isEnded }
        heard = speaker.heard.toList()
        renderer.stop()
        renderer.disable()
        renderer.release()
    }

    /** This takes 50 to 800 rounds. The limit counts them, not seconds: a busy computer may need long for one. */
    private fun rounds(renderer: Renderer, until: () -> Boolean) {
        var rounds = 0
        do {
            renderer.render(renderer.mediaClock!!.positionUs, SystemClock.elapsedRealtime() * 1000)
            renderer.isReady
            speaker.play(RATE / 100)
            shadowOf(Looper.getMainLooper()).idle()
            Thread.sleep(1) // the decoder answers on a thread of its own
            check(++rounds < 10_000) { "it hangs" }
        } while (!until())
    }

    private fun assertHeard(bits: Int, songs: Int = 1) {
        val frames = PACKETS * PACKET_FRAMES
        assertEquals("every frame, and none twice", songs * frames, heard.size)
        val worst = heard.withIndex().maxOf { (i, value) ->
            val error = abs(value.toDouble() - Tune.sample(i % frames))
            if (error.isNaN()) Double.MAX_VALUE else error
        }
        assertTrue("$worst away from the song", worst <= 0.51 / (1 shl (bits - 1)))
    }

    /** [writes] says how samples come out: what was asked for, and how many bits the song has, in; the truth out. */
    private fun install(name: String, type: String, writes: (asked: Int, bits: Int) -> Int) {
        val format = MediaFormat.createAudioFormat(type, RATE, 2)
        val capabilities: CodecCapabilities = CodecCapabilitiesBuilder.newBuilder().setMediaFormat(format).build()
        ShadowMediaCodecList.addCodec(
            MediaCodecInfoBuilder.newBuilder().setName(name).setIsVendor("android" !in name).setCapabilities(capabilities).build(),
        )
        ShadowMediaCodec.addDecoder(name, CodecConfig(PACKET_BYTES, PACKET_FRAMES * 2 * 4, FakeDecoder(writes)))
    }

    private companion object {
        const val RATE = 48_000
        const val PACKETS = 24
        const val PACKET_FRAMES = 4096
        const val PACKET_BYTES = 8
    }

    /** A song as it comes out of a file. There is nothing in the packets but the number of their first frame, and the bits. */
    private class Packets(private val format: Format, private val startUs: Long) : SampleStream {
        private var next = -1

        override fun isReady() = true
        override fun maybeThrowError() = Unit
        override fun skipData(positionUs: Long) = 0

        override fun readData(formatHolder: FormatHolder, buffer: DecoderInputBuffer, readFlags: Int): Int {
            if (next < 0 || readFlags and SampleStream.FLAG_REQUIRE_FORMAT != 0) {
                formatHolder.format = format
                next = maxOf(next, 0)
                return C.RESULT_FORMAT_READ
            }
            if (next == PACKETS) {
                buffer.setFlags(C.BUFFER_FLAG_END_OF_STREAM)
                return C.RESULT_BUFFER_READ
            }
            buffer.setFlags(C.BUFFER_FLAG_KEY_FRAME)
            buffer.timeUs = startUs + next * PACKET_FRAMES * 1_000_000L / RATE
            if (readFlags and SampleStream.FLAG_OMIT_SAMPLE_DATA == 0) {
                buffer.ensureSpaceForWrite(PACKET_BYTES)
                buffer.data!!.putInt(next * PACKET_FRAMES).putInt(if (format.pcmEncoding == C.ENCODING_PCM_24BIT) 24 else 16)
            }
            if (readFlags and SampleStream.FLAG_PEEK == 0) next++
            return C.RESULT_BUFFER_READ
        }
    }

    /** Like Android's, it always says that it writes what it was asked for. */
    private class FakeDecoder(private val writes: (asked: Int, bits: Int) -> Int) : CodecConfig.Codec {
        private var asked = C.ENCODING_PCM_16BIT

        override fun onConfigured(format: MediaFormat, surface: Surface?, crypto: MediaCrypto?, flags: Int) {
            asked = format.getInteger(MediaFormat.KEY_PCM_ENCODING, C.ENCODING_PCM_16BIT)
        }

        override fun process(packet: ByteBuffer, out: ByteBuffer) {
            if (!packet.hasRemaining()) return
            val first = packet.getInt()
            val bits = packet.getInt()
            val steps = 1 shl (bits - 1)
            out.order(ByteOrder.LITTLE_ENDIAN)
            for (frame in first until first + PACKET_FRAMES) repeat(2) {
                val sample = (Tune.sample(frame) * steps).roundToInt()
                when (writes(asked, bits)) {
                    C.ENCODING_PCM_FLOAT -> out.putFloat(sample.toFloat() / steps)
                    else -> out.putShort((sample shr (bits - 16)).toShort())
                }
            }
        }
    }
}
