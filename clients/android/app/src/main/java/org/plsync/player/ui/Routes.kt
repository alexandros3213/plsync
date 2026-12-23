package org.plsync.player.ui

import androidx.annotation.DrawableRes
import androidx.navigation3.runtime.NavKey
import kotlinx.serialization.Serializable
import org.plsync.core.AlbumInfo
import org.plsync.core.ArtistInfo
import org.plsync.core.PlaylistInfo
import org.plsync.player.R
import org.plsync.player.playback.PlaySource

/*
 * Every page of the app. A new one needs a line here and a line in Pages.kt.
 *
 * What a page can show at once (its name and cover) travels with it, so that it isn't empty while it loads.
 * Routes are saved when Android closes the app in the background: keep them small.
 */

@Serializable data object HomeRoute : NavKey
@Serializable data object LibraryRoute : NavKey
@Serializable data object SearchRoute : NavKey
@Serializable data object SoulseekRoute : NavKey
@Serializable data object SettingsRoute : NavKey
@Serializable data object LovedRoute : NavKey
@Serializable data class PlaylistRoute(val id: String, val name: String, val cover: String? = null) : NavKey
@Serializable data class AlbumRoute(val id: String, val name: String, val artist: String = "", val cover: String? = null) : NavKey
@Serializable data class ArtistRoute(val id: String, val name: String, val cover: String? = null) : NavKey

val PlaylistInfo.route get() = PlaylistRoute(id, name, coverArt)
val AlbumInfo.route get() = AlbumRoute(id, name, artist, coverArt)
val ArtistInfo.route get() = ArtistRoute(id, name, coverArt)

/** The page a queue came from; null when it isn't a page (a search, a mix). */
val PlaySource.route: NavKey?
    get() = when (kind) {
        PlaySource.Kind.PLAYLIST -> PlaylistRoute(id, title)
        PlaySource.Kind.ALBUM -> AlbumRoute(id, title)
        PlaySource.Kind.ARTIST -> ArtistRoute(id, title)
        PlaySource.Kind.LOVED -> LovedRoute
        PlaySource.Kind.SEARCH, PlaySource.Kind.MIX -> null
    }

/** The four tabs. Each one remembers where you were in it. */
enum class Tab(val label: String, @param:DrawableRes val icon: Int, val root: NavKey) {
    HOME("Home", R.drawable.ic_home, HomeRoute),
    LIBRARY("Library", R.drawable.ic_playlist, LibraryRoute),
    SEARCH("Search", R.drawable.ic_search, SearchRoute),
    SOULSEEK("Soulseek", R.drawable.ic_download, SoulseekRoute),
}
