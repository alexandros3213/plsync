package org.plsync.player.playback

import android.net.Uri
import androidx.core.net.toUri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import java.util.concurrent.atomic.AtomicLong
import kotlinx.serialization.Serializable
import org.plsync.core.Track

/** Where the queue came from: shown on top of the player, and it knows which playlist a song can be removed from. */
@Serializable
data class PlaySource(val kind: Kind, val id: String, val title: String) {
    enum class Kind { PLAYLIST, ALBUM, ARTIST, LOVED, SEARCH, MIX }
}

/**
 * A song's place in the queue. The same song can be in there twice, so each place has its own [key].
 * [queued]: you put it there with "Play next" or "Add to queue", it is not from the playlist.
 */
class QueueEntry(val song: Track, val queued: Boolean = false) {
    val key: Long = nextKey.getAndIncrement()

    private companion object {
        val nextKey = AtomicLong()
    }
}

/** The queue entry travels with the player's item (inside this process only). */
val MediaItem.entry: QueueEntry? get() = localConfiguration?.tag as? QueueEntry
val MediaItem.song: Track? get() = entry?.song

/**
 * Songs and covers have addresses of our own, `plsync:song/<id>` and `plsync:cover/<id>`. The real ones
 * carry the sign-in token, and what is in the queue is also shown to the system and to other apps.
 * [SongDataSource] and [CoverBitmaps] know what they stand for.
 */
object SongUris {
    private const val SONG = "plsync:song/"
    private const val COVER = "plsync:cover/"

    /** The size is part of it: after "wrong song" the same id can bring a different file, and the cache must notice. */
    fun song(song: Track): Uri = "$SONG${Uri.encode(song.id)}?size=${song.size ?: 0u}".toUri()

    fun cover(coverId: String): Uri = "$COVER${Uri.encode(coverId)}".toUri()

    fun songId(uri: Uri): String? = idAfter(SONG, uri)

    fun coverId(uri: Uri): String? = idAfter(COVER, uri)

    private fun idAfter(prefix: String, uri: Uri): String? =
        uri.toString().takeIf { it.startsWith(prefix) }?.removePrefix(prefix)?.substringBefore('?')?.let(Uri::decode)
}

fun QueueEntry.toMediaItem(): MediaItem = MediaItem.Builder()
    .setMediaId(song.id)
    .setUri(SongUris.song(song))
    .setTag(this)
    .setMediaMetadata(
        MediaMetadata.Builder()
            .setTitle(song.title)
            .setArtist(song.artist)
            .setAlbumTitle(song.album)
            .setDurationMs(song.duration.toLong().takeIf { it > 0 }?.times(1000))
            .setArtworkUri(song.coverArt?.let(SongUris::cover))
            .setIsPlayable(true)
            .setIsBrowsable(false)
            .setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC)
            .build(),
    )
    .build()
