package org.plsync.player.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.plsync.core.SongMark
import org.plsync.core.Track

/** What plsync knows about songs: which ones you keep, and which may be the wrong recording. */
class Marks(private val session: Session, private val scope: CoroutineScope) {
    private val _all = MutableStateFlow<Map<String, SongMark>>(emptyMap())
    val all: StateFlow<Map<String, SongMark>> = _all.asStateFlow()
    private val asked = HashSet<String>()

    /** Looks up the songs that were not looked up yet. */
    fun need(songs: List<Track>) = ask(songs.filter { it.id !in asked })

    /** Looks them up again, after something was kept or sent back. */
    fun refresh(songs: List<Track>) = ask(songs)

    fun reset() {
        asked.clear()
        _all.value = emptyMap()
    }

    private fun ask(songs: List<Track>) {
        if (songs.isEmpty() || session.client.value?.hasPlsync() != true) return
        songs.forEach { asked += it.id }
        scope.launch {
            val marks = session.callOrNull { it.marks(songs) }
            if (marks != null) _all.update { it + marks } else songs.forEach { asked -= it.id }
        }
    }
}
