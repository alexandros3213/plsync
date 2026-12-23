package org.plsync.player.data

import android.util.Log
import kotlin.time.Duration
import kotlin.time.Duration.Companion.minutes
import kotlin.time.TimeMark
import kotlin.time.TimeSource
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.plsync.core.CoreException

/** What a screen can show right now: the data so far, whether newer data is on its way, why it isn't. */
data class Load<out T>(val data: T? = null, val loading: Boolean = false, val error: String? = null)

/**
 * One list or page of the library. The copy saved on the phone is shown first, then the server's, so a
 * screen opens at once and also without a connection. A failed refresh keeps what is on screen.
 */
class Shelf<T : Any>(
    private val scope: CoroutineScope,
    private val saved: suspend () -> T?,
    private val fetch: suspend () -> T,
) {
    private val _state = MutableStateFlow(Load<T>(loading = true))
    val state: StateFlow<Load<T>> = _state.asStateFlow()
    val data: T? get() = _state.value.data
    private var job: Job? = null
    private var answeredAt: TimeMark? = null

    /** A screen shows it: asks the server if it never answered, or if its answer is older than [maxAge]. */
    fun need(maxAge: Duration = 2.minutes): Shelf<T> {
        val old = answeredAt?.let { it.elapsedNow() > maxAge } ?: true
        if (old && job?.isActive != true) refresh()
        return this
    }

    /** Asks the server now. An answer still on its way is dropped: it may be older than the reason to ask. */
    fun refresh(): Job {
        job?.cancel()
        return scope.launch {
            _state.update { it.copy(loading = true, error = null) }
            if (data == null) saved()?.let { copy -> _state.update { it.copy(data = it.data ?: copy) } }
            try {
                val answer = fetch()
                _state.value = Load(answer)
                answeredAt = TimeSource.Monotonic.markNow()
            } catch (e: CoreException) {
                Log.w(TAG, "refresh: ${e.message}")
                _state.update { it.copy(loading = false, error = e.message ?: "Something went wrong.") }
            }
        }.also { job = it }
    }

    /** Shows a change right away. The next [refresh] brings the server's version of it. */
    fun edit(change: (T) -> T) = _state.update { load -> load.copy(data = load.data?.let(change)) }

    /** Another library was opened. */
    fun clear() {
        job?.cancel()
        answeredAt = null
        _state.value = Load(loading = true)
    }
}
