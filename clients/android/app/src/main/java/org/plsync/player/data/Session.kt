package org.plsync.player.data

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.plsync.core.Client
import org.plsync.core.CoreException
import org.plsync.core.Login
import org.plsync.core.SavedLogin

/** Logcat tag of the whole app. Errors that become a message on screen are logged with it too. */
const val TAG = "plsync"

/**
 * The one library connection the screens and the playback service share: a Navidrome server (with plsync
 * beside it, or without), or the built-in demo library.
 *
 * [Client] is plsync-core, written in Rust. Its calls block, so everything goes through [call].
 *
 * Only Subsonic's salt and token and plsync's app token are stored, never the password, in the app's
 * private preferences (backups are off in the manifest).
 */
class Session(app: Context) {
    private val prefs = app.getSharedPreferences("plsync", Context.MODE_PRIVATE)
    private val starting = Mutex()

    /** plsync-core's own files (the last lists seen, songs played offline). Not cacheDir: Android may empty that. */
    private val dir = File(app.filesDir, "core").path

    private val _client = MutableStateFlow<Client?>(null)

    /** Null only while the app starts. */
    val client: StateFlow<Client?> = _client.asStateFlow()

    /** Which library is open. A queue saved from another one can't be played here. */
    val libraryKey: String
        get() = prefs.getString("login.url", null)?.let { "$it ${prefs.getString("login.user", null)}" } ?: "demo"

    /** Opens the saved library, or the demo one. Safe to call from anywhere, any number of times. */
    suspend fun start(): Client = _client.value ?: starting.withLock {
        _client.value ?: withContext(Dispatchers.IO) {
            saved()?.let { Client.resume(it, dir) } ?: Client.demo(dir)
        }.also { _client.value = it }
    }

    /** Runs one call in the background. Throws [CoreException]; its message is a sentence for the user. */
    suspend fun <T> call(block: (Client) -> T): T {
        val client = start()
        return withContext(Dispatchers.IO) { block(client) }
    }

    /** Like [call], for what is only nice to have: null when it fails. */
    suspend fun <T> callOrNull(block: (Client) -> T): T? = try {
        call(block)
    } catch (e: CoreException) {
        Log.i(TAG, "left out: ${e.message}")
        null
    }

    /** Signs in; checks that Navidrome and plsync answer. Throws [CoreException] with the sentence to show. */
    suspend fun connect(login: Login) = replaceWith { Client.connect(login, dir) }

    /** Adds, changes or removes plsync. The Navidrome sign-in stays, and no password is needed. */
    suspend fun setPlsync(url: String?, token: String?) {
        val login = saved() ?: throw CoreException.Other("Sign in to your Navidrome first.")
        replaceWith { Client.withPlsync(login, url, token, dir) }
    }

    /** Forgets the sign-in and opens the demo library. */
    suspend fun useDemo() {
        val demo = withContext(Dispatchers.IO) { Client.demo(dir) }
        prefs.edit { remove("login.url") }
        _client.value = demo
    }

    private suspend fun replaceWith(open: () -> Client) {
        val client = withContext(Dispatchers.IO) { open() }
        save(client.savedLogin())
        _client.value = client
    }

    private fun saved(): SavedLogin? {
        val url = prefs.getString("login.url", null) ?: return null
        return SavedLogin(
            navidromeUrl = url,
            user = prefs.getString("login.user", null).orEmpty(),
            salt = prefs.getString("login.salt", null).orEmpty(),
            token = prefs.getString("login.token", null).orEmpty(),
            plsyncUrl = prefs.getString("login.plsync_url", null),
            plsyncToken = prefs.getString("login.plsync_token", null),
        )
    }

    private fun save(login: SavedLogin) = prefs.edit {
        putString("login.url", login.navidromeUrl)
        putString("login.user", login.user)
        putString("login.salt", login.salt)
        putString("login.token", login.token)
        putString("login.plsync_url", login.plsyncUrl)
        putString("login.plsync_token", login.plsyncToken)
    }
}
