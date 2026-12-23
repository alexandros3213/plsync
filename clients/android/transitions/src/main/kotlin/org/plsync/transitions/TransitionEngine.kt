package org.plsync.transitions

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** Where the engine's audio goes: the phone's audio output, or a pretended one in the tests. */
interface TransitionOutput {
    /**
     * Offers [audio]: stereo, 32-bit float, little endian, at the engine's rate. Its first frame belongs to the time
     * [timeUs] of the output's own clock. True when all of it was taken. If not, the same buffer comes again later.
     */
    fun offer(audio: ByteBuffer, timeUs: Long): Boolean
}

/**
 * Plays songs one after the other and shapes the way from each one to the next.
 *
 * The decoder is much faster than the music, so the engine lets it run some seconds ahead. That is why it knows how
 * a song ends and how the next one starts long before you hear it. It never waits for anything: audio goes to the
 * output as soon as that has room, and if the next song comes late, there is simply less time left for a transition.
 *
 * How it is used: [startSong], then [offer] with the decoded audio, for every song; [finish] after the last one;
 * [flush] on a seek or skip. [pump] has to be called often, because it moves the audio on. One thread only.
 */
class TransitionEngine(
    val sampleRate: Int,
    private val output: TransitionOutput,
    /** Shared with whoever asks the output for its position. */
    private val times: TimeMap,
    private val settings: () -> TransitionSettings,
    private val onPlan: (TransitionPlan) -> Unit = {},
) {
    private val lookAhead = LOOK_AHEAD_SECONDS * sampleRate
    private val planner = TransitionPlanner(sampleRate)
    private val input = SongInput(sampleRate, ::store)

    /** Eleven megabytes, so it only exists while it is needed. */
    private var ring: FrameRing? = null

    /** The song that plays, and behind it the ones that already arrive. */
    private val songs = ArrayDeque<BufferedSong>()

    /** The next frame to play, as a place in the ring. */
    private var readAt = 0L

    /** Where the playing song hands over to the next one, once that is decided, and where the next one goes on. */
    private var handOverAt = UNKNOWN
    private var goOnAt = 0L

    private val chunkFrames = sampleRate / 50
    private val samples = FloatArray(chunkFrames * STEREO)
    private val chunk = ByteBuffer.allocateDirect(samples.size * Float.SIZE_BYTES).order(ByteOrder.LITTLE_ENDIAN)
    private var chunkTimeUs = 0L
    private var chunkWaits = false

    /** The output's clock at the first frame, and the frames since then. */
    private var startUs = 0L
    private var handed = 0L

    /** What the newest segment of [times] is about. */
    private var shownSong: BufferedSong? = null
    private var shownAnchor: BufferedSong.Anchor? = null

    private var finished = false
    private var insideBuffer = false
    private var timeIsNew = false

    /** Frames that may still come in before the output gets its turn. */
    private var allowance = sampleRate

    /** Is there audio that the output does not have yet? */
    val hasAudio: Boolean get() = chunkWaits || readAt < (ring?.end ?: 0)

    /** Would it like to have a lot more audio soon? */
    val isFilling: Boolean get() = !finished && songs.isNotEmpty() && roomFor(songs.last()) > sampleRate / 2

    /** The next song begins: all that comes from now on belongs to it, and the one before it is complete. */
    fun startSong(info: SongInfo) {
        val ring = ring ?: FrameRing(2 * lookAhead + 2 * sampleRate).also { ring = it }
        input.start(info.format, info.encoderDelay, info.encoderPadding, seamless = info.pair.rule == TransitionRule.AS_IS)
        val before = songs.lastOrNull()
        if (before != null && !before.isComplete) before.complete(ring.end + input.owed)
        if (before != null) {
            before.untilUs = info.startsAtUs
            if (before === shownSong) times.limit(info.startsAtUs)
        }
        songs.addLast(BufferedSong(info, before?.end ?: ring.end, sampleRate))
        finished = false
        insideBuffer = false
        timeIsNew = false
    }

    /** The song that comes in goes on in another format. */
    fun changeFormat(format: PcmFormat, encoderPadding: Int) {
        input.change(format, encoderPadding)
    }

    /** The next buffer's time is right even if it does not fit the audio before it. */
    fun discontinuity() {
        timeIsNew = true
    }

    /** Takes as much of [audio] as there is room for. True when that was all of it; if not, the rest has to come again. */
    fun offer(audio: ByteBuffer, timeUs: Long): Boolean {
        val song = songs.last()
        val frameBytes = input.frameBytes
        while (audio.remaining() >= frameBytes) {
            val frames = min(audio.remaining() / frameBytes, input.framesFor(min(roomFor(song), allowance)))
            if (frames <= 0) break
            if (!insideBuffer) setTime(song, timeUs)
            insideBuffer = true
            allowance -= input.read(audio, frames)
        }
        val done = audio.remaining() < frameBytes
        if (done) {
            audio.position(audio.limit())
            insideBuffer = false
        }
        pump()
        return done
    }

    /** No more songs: the last one plays to its very end. */
    fun finish() {
        if (finished || songs.isEmpty()) return
        finished = true
        input.finish()
        songs.last().complete(checkNotNull(ring).end)
    }

    /** The player starts another round: the decoder may go on for a while. */
    fun nextRound() {
        allowance = sampleRate
    }

    /** Hands audio over for as long as the output takes it. */
    fun pump() {
        while (true) {
            if (chunkWaits && !output.offer(chunk, chunkTimeUs)) {
                // the output has all it can hold, so nothing is heard if the next step takes a while
                think()
                return
            }
            chunkWaits = false
            if (!fillChunk()) return
            chunkWaits = true
        }
    }

    /** Forgets all audio, as after a seek. [startSong] has to come next. */
    fun flush() {
        times.clear()
        forget()
    }

    /**
     * The output goes on with audio from somewhere else. All of ours is there already ([hasAudio] is false).
     * Returns the output's time after it, or null if there never was any.
     */
    fun stepAside(): Long? {
        val end = if (handed == 0L) null else startUs + handed * 1_000_000 / sampleRate
        forget()
        return end
    }

    /** Gives the memory back. The engine can still be used afterwards. */
    fun release() {
        flush()
        ring = null
    }

    private fun forget() {
        ring?.clear()
        songs.clear()
        planner.forget()
        input.reset()
        readAt = 0
        handOverAt = UNKNOWN
        chunkWaits = false
        handed = 0
        shownSong = null
        shownAnchor = null
        finished = false
        insideBuffer = false
        timeIsNew = false
        nextRound()
    }

    // -- audio comes in -----------------------------------------------------------------------------

    private fun store(frames: FloatArray, count: Int) {
        val ring = checkNotNull(ring)
        val song = songs.last()
        // in a seamless join the first few frames still belong to the song before
        val early = (song.start - ring.end).coerceIn(0, count.toLong()).toInt()
        ring.append(frames, count)
        song.levels.add(frames, early, count - early)
    }

    /** Frames that may still wait in the ring, at the output's rate. */
    private fun roomFor(song: BufferedSong): Int {
        val ring = checkNotNull(ring)
        val waiting = ring.end - max(song.start, readAt)
        return min(lookAhead - waiting, (ring.free - SPARE).toLong()).toInt()
    }

    private fun setTime(song: BufferedSong, timeUs: Long) {
        val expected = song.timeOf(input.position)
        if (expected == null) {
            // what the encoder adds is only there at the song's beginning
            if (abs(timeUs - song.info.startsAtUs) > 10_000) input.startsInside()
            song.setTime(0, timeUs)
        } else if (timeUs - expected > if (timeIsNew) 1_000 else 200_000) {
            // Some audio is missing in the file. The time goes on with the audio, but it never goes back.
            song.setTime(input.position, timeUs)
        }
        timeIsNew = false
    }

    // -- audio goes out -----------------------------------------------------------------------------

    private fun fillChunk(): Boolean {
        val ring = ring ?: return false
        if (songs.isEmpty()) return false
        if (readAt == songs.first().end) think()
        if (readAt == handOverAt) handOver(ring)
        val song = songs.first()
        val at = readAt - song.start
        val there = minOf(handOverAt, song.end, ring.end) - readAt
        val frames = minOf(chunkFrames.toLong(), there, song.anchorAfter(at) - at).toInt()
        if (frames <= 0) return false

        ring.read(readAt, samples, frames)
        val glide = song.glide
        if (glide != null && at >= song.glideFrom) {
            val heard = at - song.startedAt
            ramp(samples, frames, glide.at(heard), glide.at(heard + frames))
        }
        chunk.clear()
        chunk.asFloatBuffer().put(samples, 0, frames * STEREO)
        chunk.limit(frames * STEREO * Float.SIZE_BYTES)
        stampChunk(song, at)
        handed += frames
        readAt += frames
        ring.dropBefore(readAt)
        return true
    }

    private fun stampChunk(song: BufferedSong, at: Long) {
        val timeUs = checkNotNull(song.timeOf(at))
        if (handed == 0L) startUs = times.toOutput(timeUs)
        chunkTimeUs = startUs + handed * 1_000_000 / sampleRate
        val anchor = song.anchor(at)
        if (anchor !== shownAnchor) {
            times.add(chunkTimeUs, timeUs, song.untilUs)
            shownSong = song
            shownAnchor = anchor
        }
    }

    private fun handOver(ring: FrameRing) {
        songs.removeFirst()
        readAt = goOnAt
        ring.dropBefore(readAt)
        handOverAt = UNKNOWN
    }

    /** Makes the plan for the next transition as soon as enough of the next song is there. */
    private fun think() {
        val ring = ring ?: return
        if (songs.size < 2 || handOverAt != UNKNOWN) return
        val ending = songs[0]
        val next = songs[1]
        val nextFrames = next.framesIn(ring.end)
        val settings = settings()
        val plan = when {
            next.info.pair.rule == TransitionRule.AS_IS -> plainPlan(TransitionReason.AS_IS, sampleRate, ending.end - ending.start)
            settings.mode == TransitionMode.OFF -> plainPlan(TransitionReason.OFF, sampleRate, ending.end - ending.start)
            isEnough(ending, next, nextFrames) -> planner.plan(ring, ending, next, readAt, settings)
            readAt < ending.end -> {
                if (settings.mode == TransitionMode.SMART) planner.listenToEnd(ring, ending)
                return
            }
            // nothing left to play, and the next song has only just begun to arrive
            nextFrames > 0 -> plainPlan(TransitionReason.TOO_LATE, sampleRate, ending.end - ending.start)
            else -> return
        }
        next.startedAt = plan.skip
        if (plan.touchesAudio) {
            val glide = GainGlide(plan.startGainDb, plan.gainGlide)
            next.glideFrom = Blender(ring, sampleRate).blend(ending.start, next.start, next.start + nextFrames, plan, glide)
            next.glide = glide.takeIf { plan.startGainDb != 0f }
        }
        handOverAt = ending.start + plan.enterAt
        goOnAt = next.start + plan.skip
        onPlan(plan)
    }

    /**
     * The more of the next song is known, the better the plan. But once there is enough of it to cover all that is left
     * of the ending song, waiting longer only makes the overlap shorter.
     */
    private fun isEnough(ending: BufferedSong, next: BufferedSong, nextFrames: Long): Boolean {
        if (next.isComplete || nextFrames >= lookAhead - sampleRate) return true
        val wanted = max(0, ending.start + ending.ending.audibleEnd - readAt) + sampleRate
        if (nextFrames < wanted) return false
        // silence at its start is going to be cut, so it doesn't count
        val opening = findOpening(next.levels)
        return opening.kind != OpeningKind.SILENT && nextFrames - opening.firstSound >= wanted
    }

    private companion object {
        const val UNKNOWN = BufferedSong.UNKNOWN

        /** How far the decoder may be ahead, for the playing song and again for the next one. */
        const val LOOK_AHEAD_SECONDS = 13

        /** Places in the ring that stay free: a song's last frames come out of the filters without asking for room. */
        const val SPARE = 32_768
    }
}
