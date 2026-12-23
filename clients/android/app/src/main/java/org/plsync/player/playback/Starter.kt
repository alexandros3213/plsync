package org.plsync.player.playback

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.plsync.core.ArtistPage
import org.plsync.core.CoreException
import org.plsync.core.PlaylistInfo
import org.plsync.core.Track
import org.plsync.player.data.Library
import org.plsync.player.data.Messages
import org.plsync.player.data.Session

/** Plays what has to be fetched first: a playlist from Home, everything by an artist, a mix of the whole library. */
class Starter(
    private val session: Session,
    private val library: Library,
    private val player: PlayerConnection,
    private val messages: Messages,
    private val scope: CoroutineScope,
) {
    private val _fetching = MutableStateFlow<PlaySource?>(null)

    /** What was asked for and is still on its way, so that its button can show it. */
    val fetching: StateFlow<PlaySource?> = _fetching.asStateFlow()

    fun playlist(playlist: PlaylistInfo, shuffled: Boolean = false) =
        start(PlaySource(PlaySource.Kind.PLAYLIST, playlist.id, playlist.name), shuffled) {
            library.playlist(playlist.id).data?.songs ?: session.call { it.playlist(playlist.id, null) }.songs
        }

    /** The best known songs first, then album by album; shuffled, all of them mixed. */
    fun artist(page: ArtistPage, shuffled: Boolean) =
        start(PlaySource(PlaySource.Kind.ARTIST, page.artist.id, page.artist.name), shuffled) {
            val albums = coroutineScope {
                page.albums.map { album -> async { session.callOrNull { it.album(album.id) } } }.awaitAll()
            }
            (page.topSongs + albums.flatMap { it?.songs.orEmpty() }).distinctBy { it.id }
        }

    /** Songs from all over the library. */
    fun everything() = start(EVERYTHING, shuffled = true) { session.call { it.randomSongs(MIX) } }

    private fun start(from: PlaySource, shuffled: Boolean, fetch: suspend () -> List<Track>) {
        if (_fetching.value == from) return
        _fetching.value = from
        scope.launch {
            try {
                val songs = fetch()
                when {
                    songs.isEmpty() -> messages.say("There are no songs in here yet.")
                    _fetching.value != from -> {} // something else was asked for in the meantime
                    shuffled -> player.playShuffled(songs, from)
                    else -> player.play(songs, 0, from)
                }
            } catch (e: CoreException) {
                messages.say(e.message ?: "That didn't load.")
            } finally {
                if (_fetching.value == from) _fetching.value = null
            }
        }
    }

    companion object {
        val EVERYTHING = PlaySource(PlaySource.Kind.MIX, "", "Everything, shuffled")
        private val MIX = 300u
    }
}
