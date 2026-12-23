package org.plsync.player.playback

import androidx.media3.common.AudioAttributes
import androidx.media3.common.AuxEffectInfo
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackParameters
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.AudioSink.AudioSinkConfig
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.IdentityHashMap
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.min
import kotlin.math.sin

/** A song of the queue: a quiet tone that never repeats itself exactly, so that missing or doubled frames show. */
internal class Tune(
    val id: String,
    val seconds: Double,
    private val encoding: Int = C.ENCODING_PCM_FLOAT,
    private val channels: Int = 2,
    val rate: Int = 48_000,
) {
    val format: Format = Format.Builder().setSampleMimeType(MimeTypes.AUDIO_RAW).setPcmEncoding(encoding)
        .setChannelCount(channels).setSampleRate(rate).build()
    val frames = (seconds * rate).toInt()
    val durationUs = (seconds * 1_000_000).toLong()

    fun buffer(from: Int, count: Int): ByteBuffer {
        val size = if (encoding == C.ENCODING_PCM_FLOAT) 4 else 2
        val buffer = ByteBuffer.allocateDirect(count * channels * size).order(ByteOrder.nativeOrder())
        for (i in from until from + count) repeat(channels) {
            if (size == 4) buffer.putFloat(sample(i)) else buffer.putShort((sample(i) * 32_767).toInt().toShort())
        }
        buffer.flip()
        return buffer
    }

    companion object {
        fun sample(frame: Int) = (0.1 * sin(2 * PI * 0.0091 * frame) + 0.05 * sin(2 * PI * 0.000013 * frame)).toFloat()
    }
}

/** An audio output that holds half a second and keeps what it was given. */
internal class FakeSpeaker : AudioSink {
    val formats = mutableListOf<String>()
    var rate = 48_000
        private set
    var firstUs = 0L
        private set
    var ends = 0
        private set
    var released = false
        private set
    var failure: Exception? = null
    val seconds: Double get() = writtenUs / 1e6
    val playedSeconds: Double get() = playedUs / 1e6

    /** The left side of everything, if it came as stereo floats. */
    var heard = ArrayList<Float>()
        private set

    private var frameBytes = 8
    private var buffers = IdentityHashMap<ByteBuffer, Boolean>()
    private var empty = true
    private var writtenUs = 0.0
    private var playedUs = 0.0

    fun play(frames: Int) {
        playedUs = min(writtenUs, playedUs + frames * 1e6 / rate)
    }

    fun onlyFrom(handed: List<ByteBuffer>) = buffers.size == handed.size && handed.all { it in buffers }

    /** Largest difference to the tune, which starts anew where a song does. */
    fun worstError(): Double {
        var frame = 0
        var worst = 0.0
        for (value in heard) {
            if (abs(value - Tune.sample(frame)) > 1e-6 && abs(value - Tune.sample(0)) < 1e-6) frame = 0
            worst = maxOf(worst, abs(value - Tune.sample(frame)).toDouble())
            frame++
        }
        return worst
    }

    override fun configure(audioSinkConfig: AudioSinkConfig) {
        val format = audioSinkConfig.format
        formats += "${format.sampleMimeType} ${format.pcmEncoding} ${format.channelCount} ${format.sampleRate}"
        rate = format.sampleRate
        frameBytes = format.channelCount * if (format.pcmEncoding == C.ENCODING_PCM_FLOAT) 4 else 2
    }

    override fun handleBuffer(buffer: ByteBuffer, presentationTimeUs: Long, encodedAccessUnitCount: Int): Boolean {
        failure?.let { throw it }
        check(formats.isNotEmpty())
        if (empty) firstUs = presentationTimeUs
        empty = false
        if (buffer !in buffers) {
            val expected = firstUs + writtenUs
            check(abs(presentationTimeUs - expected) < 50) { "the clock jumps from $expected to $presentationTimeUs" }
        }
        buffers[buffer] = true
        val room = ((500_000 - (writtenUs - playedUs)) * rate / 1e6).toInt()
        val frames = min(room, buffer.remaining() / frameBytes)
        for (i in 0 until frames) if (frameBytes == 8) heard.add(buffer.getFloat(buffer.position() + i * frameBytes))
        buffer.position(buffer.position() + frames * frameBytes)
        writtenUs += frames * 1e6 / rate
        return !buffer.hasRemaining()
    }

    override fun getCurrentPositionUs(sourceEnded: Boolean) =
        if (empty) AudioSink.CURRENT_POSITION_NOT_SET else firstUs + playedUs.toLong()

    override fun playToEndOfStream() {
        if (ends++ > 0) ends = 1
    }

    override fun isEnded() = empty || ends > 0 && !hasPendingData()
    override fun hasPendingData() = writtenUs > playedUs

    override fun flush() {
        empty = true
        ends = 0
        writtenUs = 0.0
        playedUs = 0.0
        heard = ArrayList()
        buffers = IdentityHashMap()
    }

    override fun reset() = flush()

    override fun release() {
        released = true
    }

    override fun getAudioTrackBufferSizeUs() = 500_000L
    override fun setListener(listener: AudioSink.Listener) = Unit
    override fun supportsFormat(format: Format) = format.sampleMimeType == MimeTypes.AUDIO_RAW
    override fun getFormatSupport(format: Format) =
        if (supportsFormat(format)) AudioSink.SINK_FORMAT_SUPPORTED_DIRECTLY else AudioSink.SINK_FORMAT_UNSUPPORTED
    override fun play() = Unit
    override fun pause() = Unit
    override fun handleDiscontinuity() = Unit
    override fun setPlaybackParameters(playbackParameters: PlaybackParameters) = Unit
    override fun getPlaybackParameters(): PlaybackParameters = PlaybackParameters.DEFAULT
    override fun setSkipSilenceEnabled(skipSilenceEnabled: Boolean) = Unit
    override fun getSkipSilenceEnabled() = false
    override fun setAudioAttributes(audioAttributes: AudioAttributes) = Unit
    override fun getAudioAttributes(): AudioAttributes? = null
    override fun setAudioSessionId(audioSessionId: Int) = Unit
    override fun setAuxEffectInfo(auxEffectInfo: AuxEffectInfo) = Unit
    override fun enableTunnelingV21() = Unit
    override fun disableTunneling() = Unit
    override fun setVolume(volume: Float) = Unit
}
