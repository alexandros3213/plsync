package org.plsync.player.playback

import android.content.Context
import android.media.AudioManager
import android.media.AudioTrack
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.Timeline
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.AudioSink.AudioSinkConfig
import androidx.media3.exoplayer.audio.AudioSink.SINK_FORMAT_SUPPORTED_WITH_TRANSCODING
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.audio.ForwardingAudioSink
import java.nio.ByteBuffer
import kotlin.math.max
import kotlin.math.min
import org.plsync.transitions.PcmEncoding
import org.plsync.transitions.PcmFormat
import org.plsync.transitions.SongInfo
import org.plsync.transitions.SongPair
import org.plsync.transitions.TimeMap
import org.plsync.transitions.TransitionEngine
import org.plsync.transitions.TransitionMode
import org.plsync.transitions.TransitionOutput
import org.plsync.transitions.TransitionRule

/**
 * Connects the player to the [TransitionEngine]: sits between the player and the phone's audio output, takes the
 * decoded songs from the one and hands the joined music to the other. All thinking is done in the engine; here is
 * only what Media3 calls when.
 *
 * With transitions off, or for audio the engine can't take (more than two channels, not PCM), everything goes
 * straight through, untouched. The way is chosen when playing starts, after a seek or skip, and between two songs.
 *
 * [sampleRate] should be what the phone's audio output runs at, so that nothing is resampled a second time.
 */
@OptIn(UnstableApi::class)
class TransitionAudioSink(
    private val output: AudioSink,
    private val sampleRate: Int,
    private val rules: TransitionRules,
) : ForwardingAudioSink(output) {
    private enum class Way { ENGINE, DIRECT }

    private val times = TimeMap()
    private val speaker = object : TransitionOutput {
        override fun offer(audio: ByteBuffer, timeUs: Long): Boolean = output.handleBuffer(audio, timeUs, 1)
    }
    private val engine = TransitionEngine(sampleRate, speaker, times, { rules.settings }, { rules.planned(it) })

    /** How the audio goes at the moment; null after a seek, until audio comes again. */
    private var way: Way? = null

    /** What the player announced last, and the player's time at which that song begins. */
    private var announced: AudioSinkConfig? = null
    private var songStartUs = 0L

    /** [songStartUs] of the song that is coming in: every song in the queue has another one. */
    private var songUs = C.TIME_UNSET

    /** The next song can't go through the engine. It waits until all audio in there is on its way. */
    private var waitsForEngine = false
    private var outputIsOurs = false
    private var tunneling = false
    private var lastOutputUs = 0L

    /** The output can fail while the player asks something harmless. Then it hears of it on the next occasion. */
    private var failure: Exception? = null

    // -- audio comes in ----------------------------------------------------------------------------

    /**
     * If floats could be played directly, Media3 would ask every decoder for them, and not every decoder does what it
     * is asked for. Who writes floats is up to [SongRenderer]; those are welcome here.
     */
    override fun getFormatSupport(format: Format): Int {
        val support = super.getFormatSupport(format)
        return if (format.pcmEncoding == C.ENCODING_PCM_FLOAT) min(support, SINK_FORMAT_SUPPORTED_WITH_TRANSCODING) else support
    }

    override fun setOutputStreamOffsetUs(outputStreamOffsetUs: Long) {
        songStartUs = outputStreamOffsetUs
        super.setOutputStreamOffsetUs(outputStreamOffsetUs)
    }

    /** Called for every song, and again when a decoder finds out more about the song it is in. */
    override fun configure(audioSinkConfig: AudioSinkConfig) {
        val before = announced
        val sameSong = songUs == songStartUs
        announced = audioSinkConfig
        songUs = songStartUs
        val pcm = pcmOf(audioSinkConfig)
        when {
            way == null -> startWay(audioSinkConfig, pcm)
            way == Way.ENGINE && pcm != null && !waitsForEngine ->
                if (sameSong) engine.changeFormat(pcm, audioSinkConfig.format.encoderPadding)
                else engine.startSong(songOf(audioSinkConfig, pcm, pairOf(before, audioSinkConfig)))
            way == Way.ENGINE -> {
                engine.finish()
                waitsForEngine = true
            }
            // coming from the direct way costs a new audio track, a tiny gap: not in the middle of an album
            pcm != null && !sameSong && rules.settings.mode != TransitionMode.OFF &&
                pairOf(before, audioSinkConfig).rule == TransitionRule.ALLOWED -> startWay(audioSinkConfig, pcm)
            else -> configureDirect(audioSinkConfig)
        }
    }

    override fun handleBuffer(buffer: ByteBuffer, presentationTimeUs: Long, encodedAccessUnitCount: Int): Boolean {
        reportFailure()
        if (way == null) restart()
        if (way == Way.ENGINE && !waitsForEngine) return engine.offer(buffer, presentationTimeUs)
        if (waitsForEngine) {
            engine.pump()
            if (engine.hasAudio) return false
            // the output's clock goes on where the engine's audio ends
            engine.stepAside()?.let { times.add(it, presentationTimeUs) }
            waitsForEngine = false
            asWriteError { configureDirect(checkNotNull(announced)) }
        }
        return output.handleBuffer(buffer, times.toOutput(presentationTimeUs), encodedAccessUnitCount)
    }

    override fun handleDiscontinuity() {
        if (way == Way.ENGINE) engine.discontinuity() else super.handleDiscontinuity()
    }

    override fun playToEndOfStream() {
        asWriteError { reportFailure() }
        if (way == Way.ENGINE) {
            engine.finish()
            asWriteError { engine.pump() }
            if (engine.hasAudio) return
        }
        super.playToEndOfStream()
    }

    // -- the player asks. It does so in every round, so this is also when the engine gets to work ------

    override fun hasPendingData(): Boolean {
        work()
        return engine.hasAudio || super.hasPendingData()
    }

    override fun getCurrentPositionUs(sourceEnded: Boolean): Long {
        work()
        val outputUs = super.getCurrentPositionUs(sourceEnded)
        if (outputUs == AudioSink.CURRENT_POSITION_NOT_SET) return outputUs
        lastOutputUs = outputUs
        return times.toPlayer(outputUs)
    }

    override fun isEnded(): Boolean = !engine.hasAudio && super.isEnded()

    /**
     * The player sleeps for up to half of this before it comes back. It has to come soon while the engine still
     * collects audio, and in time for the next song, or the title would change late.
     */
    override fun getAudioTrackBufferSizeUs(): Long {
        val real = super.getAudioTrackBufferSizeUs()
        if (way != Way.ENGINE || real == C.TIME_UNSET) return real
        if (engine.isFilling) return min(real, SOON_US)
        val untilNextSong = times.untilJump(lastOutputUs) ?: return real
        return min(real, max(2 * untilNextSong, SOON_US))
    }

    // -- starting over -----------------------------------------------------------------------------

    override fun flush() {
        engine.flush()
        way = null
        waitsForEngine = false
        failure = null
        super.flush()
    }

    override fun reset() {
        engine.release()
        way = null
        waitsForEngine = false
        failure = null
        announced = null
        songUs = C.TIME_UNSET
        outputIsOurs = false
        super.reset()
    }

    override fun release() {
        engine.release()
        super.release()
    }

    override fun enableTunnelingV21() {
        tunneling = true
        super.enableTunnelingV21()
    }

    override fun disableTunneling() {
        tunneling = false
        super.disableTunneling()
    }

    // ----------------------------------------------------------------------------------------------

    private fun startWay(config: AudioSinkConfig, pcm: PcmFormat?) {
        if (pcm == null || rules.settings.mode == TransitionMode.OFF) return configureDirect(config)
        if (!outputIsOurs) super.configure(AudioSinkConfig.Builder(engineFormat()).build())
        outputIsOurs = true
        way = Way.ENGINE
        engine.startSong(songOf(config, pcm, SongPair(TransitionRule.AS_IS)))
    }

    private fun configureDirect(config: AudioSinkConfig) {
        super.configure(config)
        outputIsOurs = false
        way = Way.DIRECT
    }

    /** After a seek inside a song the player goes on without announcing it again. */
    private fun restart() = asWriteError {
        val config = checkNotNull(announced) { "audio before its format" }
        startWay(config, pcmOf(config))
    }

    private fun work() {
        engine.nextRound()
        if (way != Way.ENGINE || failure != null) return
        try {
            engine.pump()
        } catch (e: AudioSink.WriteException) {
            failure = e
        } catch (e: AudioSink.InitializationException) {
            failure = e
        }
    }

    private fun reportFailure() {
        val error = failure ?: return
        failure = null
        throw error
    }

    /** Where the player only expects a [AudioSink.WriteException], every failure has to be one. */
    private inline fun asWriteError(block: () -> Unit) {
        try {
            block()
        } catch (e: AudioSink.InitializationException) {
            throw AudioSink.WriteException(e.audioTrackState, e.format, e.isRecoverable).initCause(e)
        } catch (e: AudioSink.ConfigurationException) {
            throw AudioSink.WriteException(AudioTrack.ERROR, e.format, /* isRecoverable = */ false).initCause(e)
        }
    }

    private fun engineFormat() = Format.Builder()
        .setSampleMimeType(MimeTypes.AUDIO_RAW)
        .setPcmEncoding(C.ENCODING_PCM_FLOAT)
        .setChannelCount(2)
        .setSampleRate(sampleRate)
        .build()

    private fun songOf(config: AudioSinkConfig, pcm: PcmFormat, pair: SongPair) = SongInfo(
        format = pcm,
        encoderDelay = max(0, config.format.encoderDelay),
        encoderPadding = max(0, config.format.encoderPadding),
        startsAtUs = songStartUs,
        durationUs = periodOf(config)?.durationUs?.takeIf { it != C.TIME_UNSET },
        pair = pair,
    )

    private fun pairOf(before: AudioSinkConfig?, next: AudioSinkConfig): SongPair {
        val ending = before?.let(::periodOf)
        val starting = periodOf(next)
        // the same place in the queue again: one song on repeat
        if (ending == null || starting == null || ending.uid == starting.uid) return SongPair(TransitionRule.AS_IS)
        return rules.between(itemOf(before, ending), itemOf(next, starting))
    }

    private fun periodOf(config: AudioSinkConfig): Timeline.Period? {
        val uid = config.mediaPeriodId?.periodUid ?: return null
        if (config.timeline.getIndexOfPeriod(uid) == C.INDEX_UNSET) return null
        return config.timeline.getPeriodByUid(uid, Timeline.Period())
    }

    private fun itemOf(config: AudioSinkConfig, period: Timeline.Period): MediaItem =
        config.timeline.getWindow(period.windowIndex, Timeline.Window()).mediaItem

    /** What the engine can take: mono or stereo PCM. */
    private fun pcmOf(config: AudioSinkConfig): PcmFormat? {
        val format = config.format
        if (tunneling || format.sampleMimeType != MimeTypes.AUDIO_RAW || config.outputChannelMapping != null) return null
        if (format.channelCount !in 1..2 || format.sampleRate <= 0) return null
        val encoding = when (format.pcmEncoding) {
            C.ENCODING_PCM_8BIT -> PcmEncoding.BIT_8
            C.ENCODING_PCM_16BIT -> PcmEncoding.BIT_16
            C.ENCODING_PCM_16BIT_BIG_ENDIAN -> PcmEncoding.BIT_16_BIG_ENDIAN
            C.ENCODING_PCM_24BIT -> PcmEncoding.BIT_24
            C.ENCODING_PCM_24BIT_BIG_ENDIAN -> PcmEncoding.BIT_24_BIG_ENDIAN
            C.ENCODING_PCM_32BIT -> PcmEncoding.BIT_32
            C.ENCODING_PCM_32BIT_BIG_ENDIAN -> PcmEncoding.BIT_32_BIG_ENDIAN
            C.ENCODING_PCM_FLOAT -> PcmEncoding.FLOAT
            else -> return null
        }
        return PcmFormat(encoding, format.channelCount, format.sampleRate)
    }

    companion object {
        private const val SOON_US = 20_000L

        /** With the phone's own audio output, at the rate it runs at anyway. */
        fun of(context: Context, rules: TransitionRules): TransitionAudioSink {
            val rate = context.getSystemService(AudioManager::class.java)
                .getProperty(AudioManager.PROPERTY_OUTPUT_SAMPLE_RATE)?.toIntOrNull() ?: 48_000
            // The engine hands over floats. Don't turn on playback parameters of the audio output: they make its
            // buffer four seconds long, and a transition has to be decided before it goes in there.
            val output = DefaultAudioSink.Builder(context).setEnableFloatOutput(true).build()
            return TransitionAudioSink(output, rate, rules)
        }
    }
}
