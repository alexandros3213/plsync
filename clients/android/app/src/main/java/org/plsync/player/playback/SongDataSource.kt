package org.plsync.player.playback

import android.content.Context
import android.net.Uri
import androidx.annotation.OptIn
import androidx.core.net.toUri
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.datasource.ByteArrayDataSource
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.TransferListener
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor
import androidx.media3.datasource.cache.SimpleCache
import java.io.File
import java.io.IOException
import kotlinx.coroutines.runBlocking
import org.plsync.core.CoreException
import org.plsync.player.data.Session

/**
 * Songs heard lately stay on the phone, so playing them again, or going back in a song, needs no connection.
 * One per process: the cache's folder can only be open once.
 */
@OptIn(UnstableApi::class)
class SongCache(private val app: Context, private val session: Session) {
    private val cache by lazy {
        SimpleCache(File(app.cacheDir, "songs"), LeastRecentlyUsedCacheEvictor(MAX_BYTES), StandaloneDatabaseProvider(app))
    }

    /** What the player reads from. The demo library makes its songs itself, those are not worth keeping. */
    val source = DataSource.Factory {
        val songs = SongDataSource(session)
        if (session.client.value?.isDemo() != false) return@Factory songs
        CacheDataSource.Factory()
            .setCache(cache)
            .setUpstreamDataSourceFactory { songs }
            .setCacheKeyFactory { it.uri.toString() }
            .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)
            .createDataSource()
    }

    private companion object {
        const val MAX_BYTES = 768L * 1024 * 1024
    }
}

/** Opens `plsync:song/<id>` (see [SongUris]): asks the session for the real address, or the demo library for the sound. */
@OptIn(UnstableApi::class)
class SongDataSource(private val session: Session) : DataSource {
    private val http = DefaultHttpDataSource.Factory()
        .setUserAgent("plsync-player")
        .setAllowCrossProtocolRedirects(true)
        .setConnectTimeoutMs(10_000)
        .setReadTimeoutMs(15_000)
        .createDataSource()
    private val listeners = mutableListOf<TransferListener>()
    private var current: DataSource? = null
    private var asked: Uri? = null

    override fun addTransferListener(transferListener: TransferListener) {
        http.addTransferListener(transferListener)
        listeners += transferListener
    }

    /** Runs on the player's loading thread, where waiting is fine. */
    override fun open(dataSpec: DataSpec): Long {
        val id = SongUris.songId(dataSpec.uri) ?: throw IOException("not a song: ${dataSpec.uri}")
        asked = dataSpec.uri
        val (source, spec) = try {
            val client = runBlocking { session.start() }
            val url = client.streamUrl(id, null)
            if (client.isDemo()) {
                ByteArrayDataSource(client.fetch(url)).also { listeners.forEach(it::addTransferListener) } to dataSpec
            } else {
                http to dataSpec.withUri(url.toUri())
            }
        } catch (e: CoreException) {
            throw IOException(e.message, e)
        }
        current = source
        return source.open(spec)
    }

    override fun read(buffer: ByteArray, offset: Int, length: Int): Int =
        current?.read(buffer, offset, length) ?: C.RESULT_END_OF_INPUT

    /** Our own address again, never the real one: this ends up in logs and in the cache. */
    override fun getUri(): Uri? = asked.takeIf { current != null }

    override fun getResponseHeaders(): Map<String, List<String>> = current?.responseHeaders.orEmpty()

    override fun close() {
        try {
            current?.close()
        } finally {
            current = null
        }
    }
}
