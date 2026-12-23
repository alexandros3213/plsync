package org.plsync.player.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Rect
import androidx.core.graphics.createBitmap
import coil3.ImageLoader
import coil3.decode.DataSource
import coil3.decode.ImageSource
import coil3.disk.DiskCache
import coil3.fetch.FetchResult
import coil3.fetch.Fetcher
import coil3.fetch.SourceFetchResult
import coil3.key.Keyer
import coil3.memory.MemoryCache
import coil3.request.Options
import coil3.request.crossfade
import java.io.ByteArrayOutputStream
import kotlinx.coroutines.Dispatchers
import okio.Buffer
import okio.FileSystem
import okio.Path.Companion.toOkioPath
import org.plsync.core.Client
import org.plsync.core.CoreException

/** A cover by its Navidrome id. Three sizes, so that one download serves many places. */
data class CoverRef(val id: String, val size: Size) {
    enum class Size(val px: Int) { SMALL(160), MEDIUM(480), LARGE(1000) }
}

/** Loads covers through the session, keeps them on the phone, and draws the picture for playlists that have none. */
object Covers {
    fun imageLoader(app: Context, session: Session): ImageLoader = ImageLoader.Builder(app)
        .components {
            add(Keyer<CoverRef> { ref, _ -> key(session, ref) })
            add(Fetcher.Factory<CoverRef> { ref, options, loader -> CoverFetcher(ref, options, loader, session) })
        }
        .memoryCache { MemoryCache.Builder().maxSizePercent(app, 0.2).build() }
        .diskCache {
            DiskCache.Builder().directory(app.cacheDir.resolve("covers").toOkioPath()).maxSizeBytes(192L * 1024 * 1024).build()
        }
        // a Raspberry Pi has to shrink these pictures: don't ask for a whole screen of them at once
        .fetcherCoroutineContext(Dispatchers.IO.limitedParallelism(6))
        .crossfade(180)
        .build()

    fun key(session: Session, ref: CoverRef) = "${session.libraryKey}/${ref.id}/${ref.size.px}"
}

private class CoverFetcher(
    private val ref: CoverRef,
    private val options: Options,
    private val loader: ImageLoader,
    private val session: Session,
) : Fetcher {
    override suspend fun fetch(): FetchResult {
        val key = Covers.key(session, ref)
        val disk = loader.diskCache
        disk?.openSnapshot(key)?.let { saved ->
            return SourceFetchResult(ImageSource(saved.data, disk.fileSystem, key, saved), null, DataSource.DISK)
        }
        val bytes = session.call { client -> load(client) }
        disk?.openEditor(key)?.let { editor ->
            try {
                disk.fileSystem.write(editor.data) { write(bytes) }
                editor.commit()
            } catch (_: okio.IOException) {
                editor.abort()
            }
        }
        return SourceFetchResult(ImageSource(Buffer().write(bytes), FileSystem.SYSTEM), null, DataSource.NETWORK)
    }

    private fun load(client: Client): ByteArray = try {
        client.fetch(client.coverUrl(ref.id, ref.size.px.toUInt()))
    } catch (e: CoreException) {
        if (ref.id.startsWith("pl-")) mosaic(client) ?: throw e else throw e
    }

    /** Four covers from the playlist in one square, for servers that don't make one. */
    private fun mosaic(client: Client): ByteArray? {
        val id = ref.id.removePrefix("pl-").substringBefore('_')
        val playlist = client.cachedPlaylist(id)?.takeIf { it.songs.isNotEmpty() } ?: client.playlist(id, null)
        val covers = playlist.songs.mapNotNull { it.coverArt }.distinct().take(4)
        val pictures = (if (covers.size < 4) covers.take(1) else covers).mapNotNull { cover ->
            val bytes = client.fetch(client.coverUrl(cover, ref.size.px.toUInt()))
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        }
        if (pictures.isEmpty()) return null
        val side = ref.size.px
        val perRow = if (pictures.size == 4) 2 else 1
        val tile = side / perRow
        val square = createBitmap(side, side)
        val canvas = Canvas(square)
        val paint = Paint(Paint.FILTER_BITMAP_FLAG)
        pictures.take(perRow * perRow).forEachIndexed { i, picture ->
            val left = i % perRow * tile
            val top = i / perRow * tile
            canvas.drawBitmap(picture, null, Rect(left, top, left + tile, top + tile), paint)
        }
        return ByteArrayOutputStream().also { square.compress(Bitmap.CompressFormat.JPEG, 90, it) }.toByteArray()
    }
}
