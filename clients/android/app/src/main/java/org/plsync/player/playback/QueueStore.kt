package org.plsync.player.playback

import android.content.Context
import android.util.AtomicFile
import android.util.Log
import androidx.core.content.edit
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import org.plsync.core.Track
import org.plsync.player.data.TAG

/** A queue as it comes back from the phone's storage. */
class RestoredQueue(
    val entries: List<QueueEntry>,
    /** The play order while shuffle is on; null when it is off. */
    val order: IntArray?,
    val index: Int,
    val positionMs: Long,
    val repeat: Int,
    val from: PlaySource?,
) {
    val current: Track get() = entries[index].song
}

/**
 * What was playing, kept on the phone. It is why "play" goes on where you stopped: after a restart, from the
 * headphones or in the car, also when the app is closed.
 *
 * The songs are in a file that is written when the queue changes. The place in it changes all the time and is
 * a few numbers in the preferences.
 */
class QueueStore(app: Context, private val scope: CoroutineScope) {
    private val file = AtomicFile(File(app.filesDir, "queue.json"))
    private val place = app.getSharedPreferences("queue", Context.MODE_PRIVATE)
    private val oneAtATime = Dispatchers.IO.limitedParallelism(1)
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    /** Quick enough for the main thread: is there anything to go on with? */
    fun hasQueue(): Boolean = place.getInt(INDEX, -1) >= 0

    /** @param library which library the songs are from; another one can't play them */
    fun saveSongs(library: String, entries: List<QueueEntry>, order: IntArray?, from: PlaySource?) {
        scope.launch(oneAtATime) {
            val saved = SavedQueue(library, entries.map { SavedSong(it.song, it.queued) }, order?.toList(), from)
            try {
                val out = file.startWrite()
                try {
                    out.write(json.encodeToString(SavedQueue.serializer(), saved).toByteArray())
                    file.finishWrite(out)
                } catch (e: IOException) {
                    file.failWrite(out)
                    throw e
                }
            } catch (e: IOException) {
                Log.w(TAG, "queue not saved", e)
            }
        }
    }

    fun savePlace(index: Int, positionMs: Long, repeat: Int) = place.edit {
        putInt(INDEX, index)
        putLong(POSITION, positionMs)
        putInt(REPEAT, repeat)
    }

    suspend fun load(library: String): RestoredQueue? = withContext(oneAtATime) {
        if (!hasQueue()) return@withContext null
        val saved = try {
            json.decodeFromString(SavedQueue.serializer(), file.readFully().decodeToString())
        } catch (_: FileNotFoundException) {
            return@withContext null
        } catch (e: IOException) {
            Log.w(TAG, "queue not read", e)
            return@withContext null
        } catch (e: SerializationException) {
            Log.w(TAG, "queue not understood", e)
            return@withContext null
        }
        if (saved.library != library || saved.songs.isEmpty()) return@withContext null
        RestoredQueue(
            entries = saved.songs.map { QueueEntry(it.toTrack(), it.queued) },
            order = saved.order?.takeIf { it.sorted() == saved.songs.indices.toList() }?.toIntArray(),
            index = place.getInt(INDEX, 0).coerceIn(saved.songs.indices),
            positionMs = place.getLong(POSITION, 0).coerceAtLeast(0),
            repeat = place.getInt(REPEAT, 0),
            from = saved.from,
        )
    }

    fun clear() {
        place.edit { clear() }
        scope.launch(oneAtATime) { file.delete() }
    }

    private companion object {
        const val INDEX = "index"
        const val POSITION = "position"
        const val REPEAT = "repeat"
    }
}

@Serializable
private class SavedQueue(
    val library: String,
    val songs: List<SavedSong>,
    val order: List<Int>? = null,
    val from: PlaySource? = null,
)

/** [Track] comes from the Rust bridge and can't be written to a file by itself. */
@Serializable
private class SavedSong(
    val id: String,
    val title: String,
    val artist: String,
    val album: String,
    val albumId: String? = null,
    val artistId: String? = null,
    val coverArt: String? = null,
    val duration: UInt = 0u,
    val track: UInt? = null,
    val disc: UInt? = null,
    val year: UInt? = null,
    val genre: String? = null,
    val suffix: String? = null,
    val contentType: String? = null,
    val bitRate: UInt? = null,
    val bitDepth: UInt? = null,
    val samplingRate: UInt? = null,
    val size: ULong? = null,
    val path: String? = null,
    val mbid: String? = null,
    val starred: Boolean = false,
    val trackGain: Float? = null,
    val albumGain: Float? = null,
    val created: String? = null,
    val playCount: UInt? = null,
    val queued: Boolean = false,
) {
    constructor(t: Track, queued: Boolean) : this(
        t.id, t.title, t.artist, t.album, t.albumId, t.artistId, t.coverArt, t.duration, t.track, t.disc, t.year,
        t.genre, t.suffix, t.contentType, t.bitRate, t.bitDepth, t.samplingRate, t.size, t.path, t.mbid, t.starred,
        t.trackGain, t.albumGain, t.created, t.playCount, queued,
    )

    fun toTrack() = Track(
        id, title, artist, album, albumId, artistId, coverArt, duration, track, disc, year, genre, suffix, contentType,
        bitRate, bitDepth, samplingRate, size, path, mbid, starred, trackGain, albumGain, created, playCount,
    )
}
