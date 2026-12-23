package org.plsync.player.data

import android.util.Log
import kotlin.time.Duration.Companion.seconds
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.launch
import org.plsync.core.Client
import org.plsync.core.CoreException
import org.plsync.core.SaveTargetInfo
import org.plsync.core.Track
import org.plsync.core.WrongKind

/**
 * Every change to playlists: add, remove, new, keep, wrong song. A change is on screen at once and goes to
 * the server in the background, also when the screen that asked for it is gone. How it ended is said in a
 * short message.
 */
class PlaylistEdits(
    private val session: Session,
    private val library: Library,
    private val marks: Marks,
    private val messages: Messages,
    private val scope: CoroutineScope,
) {
    private val _done = MutableSharedFlow<Unit>(extraBufferCapacity = 4)

    /** Something worked out (C-90 is happy about it). */
    val done: SharedFlow<Unit> = _done.asSharedFlow()

    /** All playlists for the "Add to playlist" sheet, with the ones that already have the song marked. */
    suspend fun targets(song: Track): List<SaveTargetInfo> = session.call { it.saveTargets(song) }

    fun add(songs: List<Track>, target: SaveTargetInfo) = act {
        val result = it.addToPlaylist(target.playlistId, songs)
        Outcome(result.message, listOf(target.playlistId), result.reloadAfterS.toInt())
    }

    /** Takes one song out. [place] says which copy, counted from 0 in the playlist's own order. */
    fun remove(playlistId: String, playlistName: String, song: Track, place: Int) {
        library.playlist(playlistId).edit { p ->
            if (p.songs.getOrNull(place)?.id != song.id) p
            else p.copy(songs = p.songs.filterIndexed { i, _ -> i != place }, songCount = p.songCount - 1u)
        }
        scope.launch {
            val result = try {
                session.call { it.removeFromPlaylist(playlistId, song, place.toUInt()) }
            } catch (e: CoreException) {
                library.playlist(playlistId).refresh()
                messages.say(e.message ?: "It is still in the playlist.")
                return@launch
            }
            messages.say(result.message.ifEmpty { "Removed from “$playlistName”." }, "Undo") {
                act {
                    val back = it.addToPlaylist(playlistId, listOf(song))
                    Outcome("Back in “$playlistName”.", listOf(playlistId), back.reloadAfterS.toInt())
                }
            }
            reload(listOf(playlistId), result.reloadAfterS.toInt())
        }
    }

    fun createWith(songs: List<Track>, name: String) = act { client ->
        val first = songs.firstOrNull()
        if (first == null) {
            client.createPlaylist(name)
        } else {
            client.saveToNewPlaylist(first, name)
        }
        if (songs.size > 1) {
            client.playlists().firstOrNull { it.name == name }?.let { client.addToPlaylist(it.id, songs.drop(1)) }
        }
        Outcome("“$name” is ready.", emptyList(), 0)
    }

    /** Discover songs come and go every week; a kept one stays and joins the library. */
    fun keep(song: Track) = act {
        val answer = it.keep(song)
        Outcome(answer.message.ifEmpty { "Kept: it stays and joins your library." }, emptyList(), 0, song)
    }

    /** Sends a wrong recording back: plsync looks for another file, or for the song named in [replacement]. */
    fun wrong(song: Track, kind: WrongKind, replacement: String?) = act {
        val answer = it.wrong(song, kind, replacement?.trim()?.ifEmpty { null })
        Outcome(answer.message.ifEmpty { "Sent back: plsync looks again." }, emptyList(), 0, song)
    }

    /** @property playlists the ones whose songs changed */
    private class Outcome(val message: String, val playlists: List<String>, val reloadAfterS: Int, val marked: Track? = null)

    private fun act(change: (Client) -> Outcome) {
        scope.launch {
            try {
                val outcome = session.call(change)
                messages.say(outcome.message)
                _done.tryEmit(Unit)
                outcome.marked?.let { marks.refresh(listOf(it)) }
                reload(outcome.playlists, outcome.reloadAfterS)
            } catch (e: CoreException) {
                Log.w(TAG, "playlist edit: ${e.message}")
                messages.say(e.message ?: "That didn't work.")
            }
        }
    }

    /** A playlist that comes from a file shows the change after Navidrome has read the file again. */
    private suspend fun reload(playlists: List<String>, afterSeconds: Int) {
        if (afterSeconds > 0) delay(afterSeconds.seconds)
        library.playlists.refresh()
        playlists.forEach { library.playlist(it).refresh() }
    }
}
