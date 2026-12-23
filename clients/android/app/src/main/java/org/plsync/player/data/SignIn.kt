package org.plsync.player.data

import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.plsync.core.CoreException
import org.plsync.core.Login

/** Connecting to your server from the settings screen, and starting over with another library. */
class SignIn(
    private val session: Session,
    private val messages: Messages,
    private val scope: CoroutineScope,
    private val onNewLibrary: () -> Unit,
    private val onNewPlsync: () -> Unit,
) {
    private val _busy = MutableStateFlow(false)
    private val _error = MutableStateFlow<String?>(null)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    /** Why the last try failed; stays under the form until the next one. */
    val error: StateFlow<String?> = _error.asStateFlow()

    fun connect(login: Login, onDone: () -> Unit) = attempt("Connected.", onDone) {
        session.connect(login)
        onNewLibrary()
    }

    /** plsync's address and token changed. Navidrome's sign-in stays, and so does the music. */
    fun setPlsync(url: String?, token: String?, onDone: () -> Unit) =
        attempt(if (url == null) "plsync is off." else "plsync is connected.", onDone) {
            session.setPlsync(url, token)
            onNewPlsync()
        }

    fun useDemo(onDone: () -> Unit) = attempt("The demo library is open.", onDone) {
        session.useDemo()
        onNewLibrary()
    }

    fun clearError() {
        _error.value = null
    }

    private fun attempt(success: String, onDone: () -> Unit, change: suspend () -> Unit) {
        if (_busy.value) return
        scope.launch {
            _busy.value = true
            _error.value = null
            try {
                change()
                messages.say(success)
                onDone()
            } catch (e: CoreException) {
                Log.w(TAG, "sign-in: ${e.message}")
                _error.value = e.message ?: "Couldn't connect."
            } finally {
                _busy.value = false
            }
        }
    }
}
