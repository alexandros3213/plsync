package org.plsync.transitions

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.min
import kotlin.math.roundToInt

/** A song as the decoder would hand it over. */
internal class Song(
    val sound: Sound,
    val format: PcmFormat = PcmFormat(PcmEncoding.FLOAT, 2, sound.rate),
    val delay: Int = 0,
    val padding: Int = 0,
    val pair: SongPair = SongPair(TransitionRule.ALLOWED),
    val bufferFrames: Int = 1152,
    /** How long the file says it is, if that is not the truth. */
    val saysSeconds: Double = sound.seconds - (delay + padding).toDouble() / sound.rate,
) {
    val durationUs: Long get() = (saysSeconds * 1_000_000).toLong()

    /** The buffer that starts at [frame], or null after the end. */
    fun buffer(frame: Int): ByteBuffer? {
        if (frame >= sound.frames) return null
        val count = min(bufferFrames, sound.frames - frame)
        return encode(sound.samples, frame, count, format)
    }
}

internal fun encode(samples: FloatArray, frame: Int, count: Int, format: PcmFormat): ByteBuffer {
    val bytes = ByteBuffer.allocateDirect(count * format.frameBytes).order(format.encoding.order)
    for (i in frame until frame + count) for (side in 0 until format.channels) {
        val value = samples[STEREO * i + side]
        when (format.encoding) {
            PcmEncoding.BIT_8 -> bytes.put((value * 128 + 128).roundToInt().coerceIn(0, 255).toByte())
            PcmEncoding.BIT_16, PcmEncoding.BIT_16_BIG_ENDIAN -> bytes.putShort((value * 32_768).roundToInt().coerceIn(-32_768, 32_767).toShort())
            PcmEncoding.BIT_24 -> {
                val whole = (value * 8_388_608).roundToInt().coerceIn(-8_388_608, 8_388_607)
                bytes.put(whole.toByte()).put((whole shr 8).toByte()).put((whole shr 16).toByte())
            }
            PcmEncoding.BIT_24_BIG_ENDIAN -> {
                val whole = (value * 8_388_608).roundToInt().coerceIn(-8_388_608, 8_388_607)
                bytes.put((whole shr 16).toByte()).put((whole shr 8).toByte()).put(whole.toByte())
            }
            PcmEncoding.BIT_32, PcmEncoding.BIT_32_BIG_ENDIAN -> bytes.putInt((value.toDouble() * 2_147_483_648.0).coerceIn(-2_147_483_648.0, 2_147_483_647.0).toInt())
            PcmEncoding.FLOAT -> bytes.putFloat(value)
        }
    }
    bytes.flip()
    return bytes.order(ByteOrder.LITTLE_ENDIAN)
}

/** An audio output with a small buffer that plays in pretended time and keeps everything it was given. */
internal class FakeOutput(private val rate: Int, private val buffer: Int = rate / 2) : TransitionOutput {
    private var kept = FloatArray(1 shl 20)
    var written = 0
        private set
    var played = 0L
        private set

    /** Frames in which it had nothing to play although more came later: a hole in the music. */
    var starved = 0L
        private set
    private var idle = 0L

    /** How many frames it takes at once at most; a test can make this as nasty as it likes. */
    var mood: () -> Int = { Int.MAX_VALUE }

    private var firstUs = 0L
    private var refused: ByteBuffer? = null

    val audio: FloatArray get() = kept.copyOf(written * STEREO)

    override fun offer(audio: ByteBuffer, timeUs: Long): Boolean {
        check(audio.order() == ByteOrder.LITTLE_ENDIAN)
        check(refused == null || refused === audio) { "another buffer although the last one was not finished" }
        if (written == 0) firstUs = timeUs
        else if (refused == null) {
            val expected = firstUs + written * 1_000_000L / rate
            check(abs(timeUs - expected) <= 2) { "the output's clock jumps from $expected to $timeUs" }
        }
        val room = (buffer - (written - played)).toInt()
        val frames = minOf(room, audio.remaining() / (STEREO * Float.SIZE_BYTES), mood())
        if (frames > 0) {
            starved += idle
            idle = 0
            while (kept.size < (written + frames) * STEREO) kept = kept.copyOf(kept.size * 2)
            audio.asFloatBuffer().get(kept, written * STEREO, frames * STEREO)
            audio.position(audio.position() + frames * STEREO * Float.SIZE_BYTES)
            written += frames
        }
        refused = audio.takeIf { it.hasRemaining() }
        return !audio.hasRemaining()
    }

    fun play(frames: Int) {
        if (written == 0) return
        val now = min(frames.toLong(), written - played)
        played += now
        idle += frames - now
    }

    fun positionUs(): Long? = if (written == 0) null else firstUs + played * 1_000_000 / rate

    fun flush() {
        written = 0
        played = 0
        idle = 0
        refused = null
    }
}

/**
 * Plays songs through the engine the way the phone's player does, in pretended time: the decoder is fast but not
 * endlessly so, and the next song is only opened ten seconds before the end of the one before it.
 */
internal class Rig(
    val rate: Int = 48_000,
    var settings: TransitionSettings = TransitionSettings(),
    val output: FakeOutput = FakeOutput(rate),
) {
    val times = TimeMap()
    val plans = mutableListOf<TransitionPlan>()
    val engine = TransitionEngine(rate, output, times, { settings }, { plans += it })

    /** What the player showed: which song, from when on (in frames of the output) and at what time of that song. */
    class Shown(val song: Int, val outputFrame: Long, val seconds: Double)

    val shown = mutableListOf<Shown>()

    /** Milliseconds from one round of the player to the next. */
    var roundMs = 10

    /** How much faster than the music the decoder is. */
    var speed = 60.0

    /** The next song's data only come this many seconds after they are asked for. */
    var delays: (song: Int) -> Double = { 0.0 }

    /** Called before every round, with the seconds that have passed. */
    var everyRound: (Double) -> Unit = {}

    private var songs = emptyList<Song>()
    private var starts = emptyList<Long>()
    private var reading = 0
    private var frame = 0
    private var started = false
    private var waiting: ByteBuffer? = null
    private var waitingUs = 0L
    private var openAt = 0.0
    private var lastTimeUs = Long.MIN_VALUE
    private var now = 0.0
    private var credit = 0.0

    /** Plays everything, and returns all that was heard. */
    fun play(vararg list: Song): FloatArray {
        begin(list.toList())
        while (!isOver()) round()
        check(times.toPlayer(checkNotNull(output.positionUs())) >= lastTimeUs)
        return output.audio
    }

    fun begin(list: List<Song>, at: Int = 0, seconds: Double = 0.0) {
        songs = list
        // the player gives every song its place on one long time line
        starts = list.runningFold(1_000_000_000_000L) { start, song -> start + song.durationUs }
        seek(at, seconds)
    }

    fun seek(song: Int, seconds: Double) {
        engine.flush()
        output.flush()
        reading = song
        frame = ((seconds * songs[song].sound.rate).toInt() / songs[song].bufferFrames) * songs[song].bufferFrames
        started = false
        waiting = null
        lastTimeUs = Long.MIN_VALUE
        openAt = now + delays(song)
    }

    fun isOver() = reading == songs.size && !engine.hasAudio && output.played == output.written.toLong()

    fun round() {
        everyRound(now)
        engine.nextRound()
        engine.pump()
        look()
        decode()
        output.play(rate * roundMs / 1000)
        now += roundMs / 1000.0
        check(now < 3600) { "it hangs" }
    }

    /** The song that is heard now, and where in it. */
    fun position(): Pair<Int, Double>? {
        val timeUs = times.toPlayer(output.positionUs() ?: return null)
        val song = (starts.indexOfLast { it <= timeUs }).coerceIn(0, songs.size - 1)
        return song to (timeUs - starts[song]) / 1e6
    }

    private fun look() {
        val timeUs = times.toPlayer(output.positionUs() ?: return)
        check(timeUs >= lastTimeUs) { "the time runs backwards: $lastTimeUs, then $timeUs" }
        lastTimeUs = timeUs
        val (song, seconds) = checkNotNull(position())
        if (shown.lastOrNull()?.song != song) shown += Shown(song, output.played, seconds)
    }

    private fun decode() {
        credit = min(credit + speed * roundMs / 1000, speed)
        while (reading < songs.size) {
            if (!started) {
                if (!mayOpen()) return
                start(songs[reading])
            }
            val song = songs[reading]
            if (waiting == null) {
                if (credit < 0) return
                waiting = song.buffer(frame)
                // a decoder's times count what the encoder added
                waitingUs = starts[reading] + frame * 1_000_000L / song.sound.rate
            }
            val buffer = waiting
            if (buffer != null) {
                val taken = engine.offer(buffer, waitingUs)
                if (!taken) return
                waiting = null
                credit -= song.bufferFrames.toDouble() / song.sound.rate
                frame += song.bufferFrames
                continue
            }
            reading++
            frame = 0
            started = false
            openAt = Double.MAX_VALUE
            if (reading == songs.size) engine.finish()
        }
    }

    private fun mayOpen(): Boolean {
        if (reading > 0 && openAt == Double.MAX_VALUE) {
            val timeUs = output.positionUs()?.let(times::toPlayer) ?: return false
            if (starts[reading] - timeUs > 10_000_000) return false
            openAt = now + delays(reading)
        }
        return now >= openAt
    }

    private fun start(song: Song) {
        engine.startSong(SongInfo(song.format, song.delay, song.padding, starts[reading], song.durationUs, song.pair))
        started = true
    }
}
