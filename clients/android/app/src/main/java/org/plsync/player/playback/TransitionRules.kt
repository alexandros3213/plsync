package org.plsync.player.playback

import androidx.media3.common.MediaItem
import org.plsync.transitions.SongPair
import org.plsync.transitions.TransitionPlan
import org.plsync.transitions.TransitionSettings

/** What [TransitionAudioSink] asks the app. The player's own thread asks, so answers come at once and from safe places. */
interface TransitionRules {
    val settings: TransitionSettings

    fun between(ending: MediaItem, next: MediaItem): SongPair

    /** For the log: what was decided for two songs, some seconds before you hear it. */
    fun planned(plan: TransitionPlan) = Unit
}
