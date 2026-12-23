package org.plsync.player.ui.song

import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import org.plsync.core.Track
import org.plsync.player.playback.PlaySource

val LocalSongSheets = staticCompositionLocalOf<SongSheets> { error("only inside AppShell") }

/** What is open about a song. */
sealed interface SongSheet {
    /**
     * Everything that can be done with it.
     * @property from the list it was tapped in; [place] is where it stands there, for "Remove from this playlist"
     */
    data class Menu(val song: Track, val from: PlaySource?, val place: Int?) : SongSheet
    data class AddToPlaylist(val songs: List<Track>) : SongSheet
    /** A name for a new playlist; [songs] may be empty. */
    data class NewPlaylist(val songs: List<Track>) : SongSheet
    data class WrongSong(val song: Track) : SongSheet
    data class Details(val song: Track) : SongSheet
}

/** Any screen opens a song's sheet with this; AppShell shows it (see SongSheetHost). */
@Stable
class SongSheets {
    var open by mutableStateOf<SongSheet?>(null)
        private set

    /** @param place where the song stands in its playlist's own order, counted from 0 */
    fun menu(song: Track, from: PlaySource? = null, place: Int? = null) {
        open = SongSheet.Menu(song, from, place)
    }

    fun addToPlaylist(songs: List<Track>) {
        open = SongSheet.AddToPlaylist(songs)
    }

    fun newPlaylist(songs: List<Track> = emptyList()) {
        open = SongSheet.NewPlaylist(songs)
    }

    fun wrongSong(song: Track) {
        open = SongSheet.WrongSong(song)
    }

    fun details(song: Track) {
        open = SongSheet.Details(song)
    }

    /** Only closes [sheet]: another one may have been opened from it already. */
    fun close(sheet: SongSheet) {
        if (open == sheet) open = null
    }
}
