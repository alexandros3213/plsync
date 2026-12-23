package org.plsync.player.data

import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.plsync.core.CoreException
import org.plsync.core.SearchHits

/** Searches your library while you type. It lives longer than the screen, so the result is still there when you come back. */
class Search(private val session: Session, private val settings: Settings, private val scope: CoroutineScope) {
    private val _text = MutableStateFlow("")
    private val _found = MutableStateFlow(Load<SearchHits>())
    private var job: Job? = null

    val text: StateFlow<String> = _text.asStateFlow()

    /** The last result stays while the next one is on its way, so that the list doesn't flicker with every letter. */
    val found: StateFlow<Load<SearchHits>> = _found.asStateFlow()

    fun type(text: String) {
        val changed = text.trim() != _text.value.trim()
        _text.value = text
        if (changed) search(PAUSE)
    }

    fun retry() = search(0.milliseconds)

    private fun search(pause: Duration) {
        job?.cancel()
        val words = _text.value.trim()
        if (words.isEmpty()) {
            _found.value = Load()
            return
        }
        _found.update { it.copy(loading = true, error = null) }
        job = scope.launch {
            delay(pause)
            _found.value = try {
                Load(session.call { it.search(words) })
            } catch (e: CoreException) {
                Load(error = e.message)
            }
        }
    }

    /** Something was opened or played from the result, so the words were good ones: offer them again next time. */
    fun remember() {
        val words = _text.value.trim()
        if (words.isEmpty()) return
        settings.searches.value = (listOf(words) + settings.searches.value.filterNot { it.equals(words, ignoreCase = true) }).take(KEEP)
    }

    fun forget(words: String) {
        settings.searches.value -= words
    }

    private companion object {
        /** Long enough to not search for every letter, short enough to feel instant. */
        val PAUSE = 250.milliseconds
        const val KEEP = 12
    }
}
