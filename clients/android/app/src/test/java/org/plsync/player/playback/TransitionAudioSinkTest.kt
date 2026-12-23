package org.plsync.player.playback

import android.app.Application
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.Timeline
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.AudioSink.AudioSinkConfig
import androidx.media3.exoplayer.source.MediaSource.MediaPeriodId
import java.nio.ByteBuffer
import kotlin.math.min
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.plsync.transitions.SongPair
import org.plsync.transitions.TransitionMode
import org.plsync.transitions.TransitionPlan
import org.plsync.transitions.TransitionReason
import org.plsync.transitions.TransitionRule
import org.plsync.transitions.TransitionSettings
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Is the engine connected to the player in the right way? What the engine does with the audio has its own tests. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [35])
class TransitionAudioSinkTest {
    private val rules = object : TransitionRules {
        override var settings = TransitionSettings(TransitionMode.FADE, 4f)
        var rule = TransitionRule.ALLOWED
        val asked = mutableListOf<String>()
        val plans = mutableListOf<TransitionPlan>()

        override fun between(ending: MediaItem, next: MediaItem): SongPair {
            asked += ending.mediaId + next.mediaId
            return SongPair(rule)
        }

        override fun planned(plan: TransitionPlan) {
            plans += plan
        }
    }
    private val speaker = FakeSpeaker()
    private val sink = TransitionAudioSink(speaker, 48_000, rules)
    private val player = FakePlayer(sink, speaker)

    @Test
    fun `two songs flow into each other and the player follows`() {
        player.play(Tune("a", 30.0), Tune("b", 25.0))
        assertEquals(listOf("ab"), rules.asked)
        assertEquals(TransitionReason.FIXED_FADE, rules.plans.single().reason)
        assertEquals("one audio track for both", listOf("audio/raw 4 2 48000"), speaker.formats)
        assertEquals(30 + 25 - 4.0, speaker.seconds, 0.01)
        assertEquals("the title changes when the next song sets in", 26.0, player.changes.single(), 0.021)
        assertEquals("told once that there is no more", 1, speaker.ends)
    }

    @Test
    fun `songs of an album follow each other without a gap`() {
        rules.rule = TransitionRule.AS_IS
        player.play(Tune("a", 20.0), Tune("b", 20.0))
        assertEquals(40.0, speaker.seconds, 0.0)
        assertEquals(20.0, player.changes.single(), 0.021)
        assertEquals("no frame is missing or doubled", 0.0, speaker.worstError(), 1e-6)
    }

    @Test
    fun `a song on repeat is not a pair of songs`() {
        val tune = Tune("a", 20.0)
        player.play(tune, tune)
        assertEquals(emptyList<String>(), rules.asked)
        assertEquals(40.0, speaker.seconds, 0.0)
    }

    @Test
    fun `switched off, the audio goes straight through`() {
        rules.settings = TransitionSettings(TransitionMode.OFF)
        val high = Tune("b", 15.0, rate = 96_000)
        player.play(Tune("a", 15.0, C.ENCODING_PCM_16BIT, rate = 44_100), high)
        assertEquals(listOf("audio/raw 2 2 44100", "audio/raw 4 2 96000"), speaker.formats)
        assertTrue("the very same buffers", speaker.onlyFrom(player.handed))
        assertEquals("and times", 0L, speaker.firstUs - player.startUs)
        assertEquals(emptyList<String>(), rules.asked)
    }

    @Test
    fun `surround sound waits its turn and then goes straight through`() {
        player.play(Tune("a", 20.0), Tune("b", 15.0, channels = 6), Tune("c", 20.0), Tune("d", 20.0))
        val engine = "audio/raw 4 2 48000"
        assertEquals(listOf(engine, "audio/raw 4 6 48000", engine), speaker.formats)
        assertEquals("only the last two can be mixed", listOf(TransitionReason.FIXED_FADE), rules.plans.map { it.reason })
        assertEquals(20 + 15 + 20 + 20 - 4.0, speaker.seconds, 0.02)
        assertEquals(listOf(20.0, 35.0, 51.0), player.changes.map { Math.round(it * 10) / 10.0 })
    }

    @Test
    fun `after a seek it goes on from there`() {
        player.start(Tune("a", 60.0), Tune("b", 25.0))
        repeat(500) { player.round() }
        player.seek(45.0)
        assertEquals(AudioSink.CURRENT_POSITION_NOT_SET, sink.getCurrentPositionUs(false))
        repeat(10) { player.round() }
        assertEquals(45.1, player.seconds(), 0.03)
        player.playOn()
        assertEquals(15 + 25 - 4.0, speaker.seconds, 0.03)
        assertEquals(TransitionReason.FIXED_FADE, rules.plans.single().reason)
    }

    @Test
    fun `switching the transitions off counts from the next song on, without a hole`() {
        player.start(Tune("a", 30.0), Tune("b", 25.0))
        repeat(500) { player.round() }
        rules.settings = TransitionSettings(TransitionMode.OFF)
        player.playOn()
        assertEquals(55.0, speaker.seconds, 0.0)
        assertEquals(1, speaker.formats.size)
        // and from the next seek or skip on, the engine is out of the way
        player.start(Tune("c", 20.0))
        player.playOn()
        assertTrue(speaker.onlyFrom(player.handed))
    }

    @Test
    fun `the player comes back in time for the next song`() {
        player.start(Tune("a", 30.0), Tune("b", 25.0))
        assertEquals("while it collects audio", 20_000L, sink.run { player.round(); audioTrackBufferSizeUs })
        while (player.changes.isEmpty()) {
            val sleepUs = sink.audioTrackBufferSizeUs / 2
            // the position it slept on is one round old
            val left = 26.01 - speaker.playedSeconds
            assertTrue("sleeps $sleepUs us, $left s before the change", sleepUs <= maxOf(left * 1e6, 10_000.0) + 1)
            player.round()
        }
        repeat(100) { player.round() }
        assertEquals("the rest of the time it may sleep", 500_000L, sink.audioTrackBufferSizeUs)
    }

    @Test
    fun `when the output fails the player hears of it where it expects to`() {
        player.start(Tune("a", 30.0))
        repeat(50) { player.round() }
        speaker.failure = AudioSink.WriteException(-6, Tune("a", 1.0).format, true)
        speaker.play(4_800)
        assertTrue(sink.hasPendingData())
        assertThrows(AudioSink.WriteException::class.java) { sink.handleBuffer(ByteBuffer.allocateDirect(0), 0, 1) }
        speaker.failure = AudioSink.InitializationException("broken", 0, Tune("a", 1.0).format, false, null)
        assertTrue(sink.hasPendingData())
        assertThrows(AudioSink.WriteException::class.java) { sink.playToEndOfStream() }
        speaker.failure = null
        player.playOn()
        assertEquals("nothing is lost", 0.0, speaker.worstError(), 1e-6)
    }

    @Test
    fun `it takes floats but nobody is asked for them`() {
        val floats = Tune("a", 1.0).format
        assertTrue(sink.supportsFormat(floats))
        assertEquals(AudioSink.SINK_FORMAT_SUPPORTED_WITH_TRANSCODING, sink.getFormatSupport(floats))
        assertEquals(AudioSink.SINK_FORMAT_SUPPORTED_DIRECTLY, sink.getFormatSupport(Tune("b", 1.0, C.ENCODING_PCM_16BIT).format))
    }

    @Test
    fun `after a reset everything starts from the beginning`() {
        player.start(Tune("a", 30.0), Tune("b", 25.0))
        repeat(500) { player.round() }
        sink.reset()
        speaker.formats.clear()
        player.play(Tune("c", 20.0), Tune("d", 20.0))
        assertEquals(1, speaker.formats.size)
        assertEquals(listOf("cd"), rules.asked)
        assertEquals(36.0, speaker.seconds, 0.01)
        sink.release()
        assertTrue(speaker.released)
    }
}

/** Calls the sink like Media3's player and audio renderer do, one round every ten milliseconds. */
private class FakePlayer(private val sink: AudioSink, private val speaker: FakeSpeaker) {
    val startUs = 1_000_000_000_000L
    val handed = mutableListOf<ByteBuffer>()

    /** Seconds of sound that were heard when the player went on to the next song. */
    val changes = mutableListOf<Double>()

    private var tunes = emptyList<Tune>()
    private var timeline: Timeline = Queue(emptyList())
    private var playing = 0
    private var reading = 0
    private var frame = 0
    private var announced = false
    private var waiting: ByteBuffer? = null
    private var waitingUs = 0L
    private var lastUs = 0L

    fun play(vararg list: Tune) {
        start(*list)
        playOn()
    }

    fun start(vararg list: Tune) {
        tunes = list.toList()
        timeline = Queue(tunes.distinct())
        changes.clear()
        playing = 0
        seek(0.0)
        sink.play()
    }

    /** Within the playing song: the renderer flushes, and does not announce the format again if it was reading that song. */
    fun seek(seconds: Double) {
        sink.flush()
        handed.clear()
        if (reading != playing) announced = false
        reading = playing
        if (seconds == 0.0) announced = false
        frame = (seconds * tunes[playing].rate).toInt()
        waiting = null
        lastUs = 0
    }

    fun playOn() {
        var rounds = 0
        while (!(reading == tunes.size && sink.isEnded)) {
            round()
            check(rounds++ < 20_000) { "it hangs" }
        }
        round()
    }

    fun seconds() = (lastUs - offset(playing)) / 1e6

    fun round() {
        sink.hasPendingData()
        position()
        render()
        sink.hasPendingData()
        speaker.play(speaker.rate / 100)
    }

    private fun offset(index: Int) = startUs + tunes.take(index).sumOf { it.durationUs }

    private fun position() {
        val timeUs = sink.getCurrentPositionUs(sink.isEnded)
        if (timeUs == AudioSink.CURRENT_POSITION_NOT_SET) return
        check(timeUs >= lastUs) { "back from $lastUs to $timeUs" }
        lastUs = timeUs
        while (playing < tunes.size - 1 && timeUs >= offset(playing + 1)) {
            playing++
            changes += speaker.playedSeconds
        }
    }

    private fun render() {
        while (reading < tunes.size) {
            val tune = tunes[reading]
            if (!announced) {
                // the next song is opened ten seconds before the end of this one
                if (reading > playing + 1 || reading == playing + 1 && offset(reading) - lastUs > 10_000_000) return
                sink.setOutputStreamOffsetUs(offset(reading))
                if (reading != playing) sink.handleDiscontinuity()
                val id = MediaPeriodId(timeline.getUidOfPeriod(tunes.distinct().indexOf(tune)), reading.toLong())
                sink.configure(AudioSinkConfig.Builder(tune.format).setTimeline(timeline).setMediaPeriodId(id).build())
                announced = true
            }
            if (waiting == null && frame < tune.frames) {
                val count = min(4_096, tune.frames - frame)
                waiting = tune.buffer(frame, count).also { handed += it }
                waitingUs = offset(reading) + frame * 1_000_000L / tune.rate
                frame += count
            }
            val buffer = waiting
            if (buffer != null) {
                if (!sink.handleBuffer(buffer, waitingUs, 1)) return
                check(!buffer.hasRemaining()) { "taken, but not all of it" }
                waiting = null
                continue
            }
            reading++
            frame = 0
            announced = false
        }
        sink.playToEndOfStream()
    }
}

/** A queue of songs, as the player tells the sink about it. */
private class Queue(private val tunes: List<Tune>) : Timeline() {
    override fun getWindowCount() = tunes.size
    override fun getPeriodCount() = tunes.size
    override fun getIndexOfPeriod(uid: Any) = tunes.indexOfFirst { it.id == uid }
    override fun getUidOfPeriod(periodIndex: Int): Any = tunes[periodIndex].id

    override fun getPeriod(periodIndex: Int, period: Period, setIds: Boolean): Period {
        val id = tunes[periodIndex].id
        return period.set(id, id, periodIndex, tunes[periodIndex].durationUs, 0)
    }

    override fun getWindow(windowIndex: Int, window: Window, defaultPositionProjectionUs: Long): Window {
        val tune = tunes[windowIndex]
        val item = MediaItem.Builder().setMediaId(tune.id).build()
        return window.set(
            tune.id, item, null, 0, 0, 0, true, false, null, 0, tune.durationUs, windowIndex, windowIndex, 0,
        )
    }
}
