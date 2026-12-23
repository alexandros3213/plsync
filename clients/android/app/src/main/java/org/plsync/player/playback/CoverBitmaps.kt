package org.plsync.player.playback

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.annotation.OptIn
import androidx.core.graphics.drawable.toBitmap
import androidx.media3.common.util.BitmapLoader
import androidx.media3.common.util.UnstableApi
import coil3.asDrawable
import coil3.imageLoader
import coil3.request.ErrorResult
import coil3.request.ImageRequest
import coil3.request.SuccessResult
import coil3.request.allowHardware
import com.google.common.util.concurrent.ListenableFuture
import java.io.ByteArrayOutputStream
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.guava.future
import org.plsync.player.data.CoverRef

/** Hands the notification, the lock screen and the car's display the cover for `plsync:cover/<id>`. */
@OptIn(UnstableApi::class)
class CoverBitmaps(private val app: Context, private val scope: CoroutineScope) : BitmapLoader {
    override fun supportsMimeType(mimeType: String) = mimeType.startsWith("image/")

    override fun decodeBitmap(data: ByteArray): ListenableFuture<Bitmap> = scope.future(Dispatchers.Default) {
        BitmapFactory.decodeByteArray(data, 0, data.size) ?: throw IOException("not a picture")
    }

    override fun loadBitmap(uri: Uri): ListenableFuture<Bitmap> = scope.future {
        load(SongUris.coverId(uri) ?: throw IOException("not a cover: $uri"), CoverRef.Size.MEDIUM)
    }

    /** A small one as JPEG, for the card the system shows while the app isn't running. */
    suspend fun jpeg(coverId: String): ByteArray? = try {
        val bitmap = load(coverId, CoverRef.Size.MEDIUM)
        ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.JPEG, 85, it) }.toByteArray()
    } catch (_: IOException) {
        null
    }

    private suspend fun load(coverId: String, size: CoverRef.Size): Bitmap {
        val request = ImageRequest.Builder(app).data(CoverRef(coverId, size)).allowHardware(false).build()
        return when (val result = app.imageLoader.execute(request)) {
            is SuccessResult -> result.image.asDrawable(app.resources).toBitmap()
            is ErrorResult -> throw IOException("no cover", result.throwable)
        }
    }
}
