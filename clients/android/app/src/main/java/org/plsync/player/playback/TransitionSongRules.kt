package org.plsync.player.playback

import android.util.Log
import androidx.media3.common.MediaItem
import org.plsync.core.Track
import org.plsync.player.AppGraph
import org.plsync.player.BuildConfig
import org.plsync.player.data.TransitionMode as Choice
import org.plsync.transitions.SongPair
import org.plsync.transitions.TransitionMode
import org.plsync.transitions.TransitionPlan
import org.plsync.transitions.TransitionRule
import org.plsync.transitions.TransitionSettings

/** What the app tells [TransitionAudioSink]: the choice in the settings, and which songs belong together. */
class TransitionSongRules(private val graph: AppGraph) : TransitionRules {
    override val settings: TransitionSettings
        get() = TransitionSettings(
            mode = when (graph.settings.transition.value) {
                Choice.SMART -> TransitionMode.SMART
                Choice.FADE -> TransitionMode.FADE
                Choice.OFF -> TransitionMode.OFF
            },
            fadeSeconds = graph.settings.fadeSeconds.value.toFloat(),
        )

    /** An album plays the way it was made, and so do two songs in a playlist that follow each other on their album. */
    override fun between(ending: MediaItem, next: MediaItem): SongPair {
        val first = ending.song ?: return SongPair(TransitionRule.ALLOWED)
        val second = next.song ?: return SongPair(TransitionRule.ALLOWED)
        // files without tags are all on one "unknown album", so the album alone says little
        val sameAlbum = first.albumId != null && first.albumId == second.albumId
        if (sameAlbum && (albumInOrder() || followsOnAlbum(first, second))) return SongPair(TransitionRule.AS_IS)
        return SongPair(TransitionRule.ALLOWED, first.trackGain, second.trackGain)
    }

    private fun albumInOrder() = graph.player.from?.kind == PlaySource.Kind.ALBUM && !graph.player.shuffle.value

    override fun planned(plan: TransitionPlan) {
        if (BuildConfig.DEBUG) Log.d(TAG, "transition: $plan")
    }

    private companion object {
        const val TAG = "plsync"
    }
}

/** Is [next] the song after [ending] on their album? */
internal fun followsOnAlbum(ending: Track, next: Track): Boolean {
    val number = ending.track ?: return false
    val disc = ending.disc ?: 1u
    val nextDisc = next.disc ?: 1u
    return if (nextDisc == disc) next.track == number + 1u else nextDisc == disc + 1u && next.track == 1u
}
