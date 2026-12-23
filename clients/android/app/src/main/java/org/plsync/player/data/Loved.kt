package org.plsync.player.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.plsync.core.CoreException
import org.plsync.core.Track

/**
 * The heart. A song's own `starred` is from when its list was loaded; what was changed since then is in
 * [changes], so that the heart is right in every list at once.
 */
class Loved(
    private val session: Session,
    private val library: Library,
    private val messages: Messages,
    private val scope: CoroutineScope,
) {
    private val _changes = MutableStateFlow<Map<String, Boolean>>(emptyMap())
    val changes: StateFlow<Map<String, Boolean>> = _changes.asStateFlow()

    fun isLoved(song: Track): Boolean = changes.value[song.id] ?: song.starred

    fun toggle(song: Track) = set(song, !isLoved(song))

    fun set(song: Track, on: Boolean) {
        _changes.update { it + (song.id to on) }
        library.loved.edit { list -> if (on) listOf(song) + list.filter { it.id != song.id } else list.filter { it.id != song.id } }
        scope.launch {
            try {
                session.call { it.star(song.id, on) }
            } catch (e: CoreException) {
                _changes.update { it + (song.id to !on) }
                library.loved.refresh()
                messages.say(e.message ?: "The heart didn't reach your server.")
            }
        }
    }

    fun reset() {
        _changes.value = emptyMap()
    }
}
