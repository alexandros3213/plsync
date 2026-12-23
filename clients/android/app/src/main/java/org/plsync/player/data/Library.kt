package org.plsync.player.data

import kotlinx.coroutines.CoroutineScope
import org.plsync.core.AlbumInfo
import org.plsync.core.AlbumSort
import org.plsync.core.ArtistInfo
import org.plsync.core.ArtistPage
import org.plsync.core.Client
import org.plsync.core.PlaylistInfo
import org.plsync.core.Track

/**
 * Everything there is to browse. Each list is a [Shelf]: collect its `state`, and call `need()` when a
 * screen shows it.
 */
class Library(private val session: Session, private val scope: CoroutineScope) {
    val playlists = shelf({ it.cachedPlaylists() }) { it.playlists() }
    val artists = shelf({ it.cachedArtists() }) { it.artists() }
    val loved = shelf({ it.cachedStarredSongs() }) { it.starredSongs() }

    private val albumLists = mutableMapOf<AlbumSort, Shelf<List<AlbumInfo>>>()
    private val openPlaylists = Recent<Shelf<PlaylistInfo>>()
    private val openAlbums = Recent<Shelf<AlbumInfo>>()
    private val openArtists = Recent<Shelf<ArtistPage>>()

    fun albums(sort: AlbumSort): Shelf<List<AlbumInfo>> =
        albumLists.getOrPut(sort) { shelf({ it.cachedAlbums(sort) }) { it.albums(sort, albumCount(sort)) } }

    /** A playlist with its songs. */
    fun playlist(id: String): Shelf<PlaylistInfo> =
        openPlaylists.getOrPut(id) { shelf({ it.cachedPlaylist(id) }) { it.playlist(id, null) } }

    /** An album with its songs. */
    fun album(id: String): Shelf<AlbumInfo> = openAlbums.getOrPut(id) { shelf { it.album(id) } }

    /** An artist's page: albums, best known songs, similar artists. */
    fun artist(id: String): Shelf<ArtistPage> = openArtists.getOrPut(id) { shelf { it.artist(id) } }

    /** The app came back to the front, or something changed on the server. */
    fun refresh() {
        playlists.refresh()
        // a random choice stays as it is, or it would change under your finger
        albumLists.forEach { (sort, shelf) -> if (sort != AlbumSort.RANDOM) shelf.refresh() }
        if (artists.data != null) artists.refresh()
        if (loved.data != null) loved.refresh()
    }

    /** Another library was opened: nothing of the old one may stay on screen. */
    fun reset() {
        (listOf(playlists, artists, loved) + albumLists.values).forEach { it.clear() }
        listOf(openPlaylists, openAlbums, openArtists).forEach { it.clear() }
        playlists.refresh()
    }

    /** "By name" is the full list; the others are "the latest ones", for which one answer of the server is enough. */
    private fun albumCount(sort: AlbumSort): UInt = when (sort) {
        AlbumSort.BY_NAME -> 5000u
        AlbumSort.RANDOM -> 20u
        else -> 500u
    }

    private fun <T : Any> shelf(saved: (Client) -> T? = { null }, fetch: (Client) -> T) =
        Shelf(scope, { session.callOrNull(saved) }, { session.call(fetch) })
}

/** The last pages that were open, so that going back to one shows it at once. */
private class Recent<V : Any>(private val keep: Int = 24) : LinkedHashMap<String, V>(keep, 0.75f, true) {
    override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, V>?) = size > keep
}

/** Where a song sits in its playlist, counted from 0; null when it isn't in there. */
fun PlaylistInfo.placeOf(song: Track): Int? = songs.indexOfFirst { it.id == song.id }.takeIf { it >= 0 }
