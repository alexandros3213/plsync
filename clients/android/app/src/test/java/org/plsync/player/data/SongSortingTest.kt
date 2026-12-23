package org.plsync.player.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.plsync.core.Track
import org.plsync.player.song

class SongSortingTest {
    private fun ids(songs: List<Track>, order: SongOrder) = songs.listed().sortedFor(order).map { it.song.id }

    @Test fun `titles sort the way people do it`() {
        val songs = listOf(song("1", "zebra"), song("2", "Äpfel"), song("3", "apple"), song("4", "Banana"), song("5", "Φώτα"))
        assertEquals(listOf("2", "3", "4", "1", "5"), ids(songs, SongOrder.TITLE))
        assertEquals(listOf("1", "2", "3", "4", "5"), ids(songs, SongOrder.LIST))
    }

    @Test fun `an artist's albums stay together and in order`() {
        val songs = listOf(
            song("1", artist = "B", album = "Two", track = 2), song("2", artist = "B", album = "One", track = 1, disc = 2),
            song("3", artist = "a", album = "Z", track = 1), song("4", artist = "B", album = "Two", track = 1),
            song("5", artist = "B", album = "One", track = 9, disc = 1),
        )
        assertEquals(listOf("3", "5", "2", "4", "1"), ids(songs, SongOrder.ARTIST))
        assertEquals(listOf("5", "2", "4", "1", "3"), ids(songs, SongOrder.ALBUM))
    }

    @Test fun `the biggest and the latest come first`() {
        val songs = listOf(
            song("1", seconds = 100, plays = 3, created = "2026-01-02"), song("2", seconds = 300, created = "2026-05-01"),
            song("3", seconds = 200, plays = 9),
        )
        assertEquals(listOf("2", "3", "1"), ids(songs, SongOrder.LENGTH))
        assertEquals(listOf("3", "1", "2"), ids(songs, SongOrder.PLAYS))
        assertEquals(listOf("2", "1", "3"), ids(songs, SongOrder.ADDED))
    }

    /** Taking a song out needs its place in the playlist, also when the list on screen is sorted. */
    @Test fun `a sorted song still knows its place in the playlist`() {
        val sorted = listOf(song("1", "c"), song("2", "a"), song("1", "c"), song("3", "b")).listed().sortedFor(SongOrder.TITLE)
        assertEquals(listOf(1, 3, 0, 2), sorted.map { it.place })
        assertEquals("two copies of a song need two keys", 4, sorted.map { it.key }.toSet().size)
    }

    @Test fun `the filter finds words in any order, without accents`() {
        val songs = listOf(song("1", "Hyperballad", "Björk", "Post"), song("2", "Φώτα στο λιμάνι", "Άννα"), song("3", "Post office"))
        fun found(text: String) = songs.listed().matching(text).map { it.song.id }
        assertEquals(listOf("1"), found("post bjork"))
        assertEquals(listOf("1", "3"), found(" POST "))
        assertEquals(listOf("2"), found("λιμανι αννα"))
        assertEquals(listOf("1", "2", "3"), found("  "))
        assertTrue(found("nothing like this").isEmpty())
    }
}
