package org.plsync.player.data

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.plsync.core.AlbumSort

/** How one song turns into the next. */
enum class TransitionMode { SMART, FADE, OFF }

/** The parts of the library tab. */
enum class LibraryPart(val label: String) { PLAYLISTS("Playlists"), ALBUMS("Albums"), ARTISTS("Artists"), LOVED("Loved") }

/** The order of a list of playlists. */
enum class PlaylistOrder(val label: String) {
    PLAYED("Recently played"),
    CHANGED("Recently changed"),
    NAME("Name"),
    SIZE("Most songs"),
}

/** The order of the albums in the library. The server sorts them, except by artist. */
enum class AlbumOrder(val label: String, val sort: AlbumSort) {
    ADDED("Recently added", AlbumSort.NEWEST),
    PLAYED("Recently played", AlbumSort.RECENT),
    OFTEN("Most played", AlbumSort.FREQUENT),
    NAME("Name", AlbumSort.BY_NAME),
    ARTIST("Artist", AlbumSort.BY_NAME),
}

/** The order of the songs in a playlist or album. */
enum class SongOrder(val label: String) {
    LIST("Playlist order"),
    TITLE("Title"),
    ARTIST("Artist"),
    ALBUM("Album"),
    ADDED("Recently added"),
    LENGTH("Longest first"),
    PLAYS("Most played"),
}

/** Everything the app remembers about how you like it. One line per setting; each is a flow a screen can collect. */
class Settings(app: Context) {
    private val prefs: SharedPreferences = app.getSharedPreferences("plsync", Context.MODE_PRIVATE)

    val palette = text("theme", "c90")

    /** Library: covers in a grid, or a list. */
    val grid = flag("library.grid", true)
    val libraryPart = choice("library.part", LibraryPart.PLAYLISTS)
    val playlistOrder = choice("library.order", PlaylistOrder.PLAYED)
    val albumOrder = choice("library.albums", AlbumOrder.ADDED)

    /** What was searched for lately, the last one first. */
    val searches = lines("search.recent")

    val transition = choice("play.transition", TransitionMode.SMART)

    /** Length of a plain fade, in seconds. */
    val fadeSeconds = number("play.fade_seconds", 6)

    /** The player shows the lyrics instead of the cover, until they are hidden again. */
    val showLyrics = flag("player.lyrics", false)

    /** How the songs of one playlist are sorted. */
    fun songOrder(playlistId: String): Setting<SongOrder> = choice("order.$playlistId", SongOrder.LIST)

    /** When a playlist or album was last played on this phone; 0 for never. */
    fun lastPlayed(id: String): Long = prefs.getLong("played.$id", 0)

    fun markPlayed(id: String) = prefs.edit { putLong("played.$id", System.currentTimeMillis()) }

    private fun flag(key: String, default: Boolean) =
        Setting(prefs.getBoolean(key, default)) { prefs.edit { putBoolean(key, it) } }

    private fun number(key: String, default: Int) = Setting(prefs.getInt(key, default)) { prefs.edit { putInt(key, it) } }

    private fun text(key: String, default: String) =
        Setting(prefs.getString(key, null) ?: default) { prefs.edit { putString(key, it) } }

    private fun lines(key: String) =
        Setting(prefs.getString(key, null)?.lines().orEmpty()) { prefs.edit { putString(key, it.joinToString("\n").ifEmpty { null }) } }

    private inline fun <reified E : Enum<E>> choice(key: String, default: E): Setting<E> {
        val saved = prefs.getString(key, null)
        return Setting(enumValues<E>().firstOrNull { it.name == saved } ?: default) { prefs.edit { putString(key, it.name) } }
    }
}

/** A value that is saved when it changes. */
class Setting<T>(initial: T, private val save: (T) -> Unit) {
    private val _flow = MutableStateFlow(initial)
    val flow: StateFlow<T> = _flow

    var value: T
        get() = _flow.value
        set(new) {
            if (new == _flow.value) return
            _flow.value = new
            save(new)
        }
}
