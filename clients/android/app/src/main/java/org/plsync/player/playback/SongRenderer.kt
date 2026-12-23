package org.plsync.player.playback

import android.content.Context
import android.media.MediaCrypto
import android.media.MediaFormat
import android.os.Handler
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import androidx.media3.exoplayer.audio.AudioRendererEventListener
import androidx.media3.exoplayer.audio.MediaCodecAudioRenderer
import androidx.media3.exoplayer.mediacodec.MediaCodecAdapter
import androidx.media3.exoplayer.mediacodec.MediaCodecInfo
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector

/**
 * Has the songs decoded, and decides what the decoder writes: 16-bit numbers or 32-bit floats.
 *
 * Not every decoder that says it writes floats does. Samsung's FLAC decoder agrees to it and then writes 16-bit
 * numbers, and those, taken for floats, are noise at full volume. So nobody is asked for floats, with one exception:
 * a song with more than 16 bits would lose the rest of them. It goes to Android's own decoder, which is the same on
 * every phone and keeps its word.
 */
@OptIn(UnstableApi::class)
class SongRenderer(context: Context, handler: Handler, listener: AudioRendererEventListener, sink: TransitionAudioSink) :
    MediaCodecAudioRenderer(context, MediaCodecSelector.DEFAULT, handler, listener, sink) {

    /** The first one in the list gets the song. */
    override fun getDecoderInfos(
        mediaCodecSelector: MediaCodecSelector, format: Format, requiresSecureDecoder: Boolean,
    ): List<MediaCodecInfo> {
        val decoders = super.getDecoderInfos(mediaCodecSelector, format, requiresSecureDecoder)
        return if (hasMoreThan16Bits(format)) decoders.sortedBy { it.vendor } else decoders
    }

    override fun getMediaCodecConfiguration(
        codecInfo: MediaCodecInfo, format: Format, crypto: MediaCrypto?, codecOperatingRate: Float,
    ): MediaCodecAdapter.Configuration {
        val configuration = super.getMediaCodecConfiguration(codecInfo, format, crypto, codecOperatingRate)
        if (hasMoreThan16Bits(format) && !codecInfo.vendor) {
            configuration.mediaFormat.setInteger(MediaFormat.KEY_PCM_ENCODING, C.ENCODING_PCM_FLOAT)
        }
        return configuration
    }

    private fun hasMoreThan16Bits(format: Format) = Util.isEncodingHighResolutionPcm(format.pcmEncoding)
}
