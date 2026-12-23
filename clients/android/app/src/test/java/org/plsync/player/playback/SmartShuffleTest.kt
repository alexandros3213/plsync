package org.plsync.player.playback

import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.plsync.core.Track
import org.plsync.player.song

class SmartShuffleTest {
    private val everyoneHasTen = List(100) { song("$it", artist = "Artist ${it / 10}", album = "Album ${it / 5}") }

    private fun List<Track>.neighbours(order: IntArray) = order.asList().zipWithNext().count { (a, b) -> this[a].artist == this[b].artist }

    @Test fun `every song plays exactly once`() {
        for (size in listOf(1, 2, 3, 10, 257)) {
            val songs = List(size) { song("$it", artist = "Artist ${it % 7}") }
            assertEquals(songs.indices.toList(), SmartShuffle.order(songs).sorted())
        }
        assertEquals(0, SmartShuffle.order(emptyList()).size)
    }

    @Test fun `it starts with a random song and never with the first one`() {
        val firsts = List(400) { SmartShuffle.order(everyoneHasTen, random = Random(it)).first() }
        assertTrue("the first song of the list came first", 0 !in firsts)
        assertTrue("only ${firsts.toSet().size} different songs came first", firsts.toSet().size > 60)
    }

    @Test fun `pressing it again does not start with the song that plays`() {
        repeat(200) { assertNotEquals(42, SmartShuffle.order(everyoneHasTen, notFirst = 42, random = Random(it)).first()) }
    }

    @Test fun `the song that plays stays first when shuffle is switched on`() =
        repeat(50) { assertEquals(17, SmartShuffle.order(everyoneHasTen, first = 17, random = Random(it)).first()) }

    @Test fun `an artist's songs do not play back to back`() =
        repeat(100) { assertEquals(0, everyoneHasTen.neighbours(SmartShuffle.order(everyoneHasTen, random = Random(it)))) }

    @Test fun `an artist's songs are spread over the whole list`() {
        repeat(50) { seed ->
            val order = SmartShuffle.order(everyoneHasTen, random = Random(seed))
            val places = order.indices.filter { everyoneHasTen[order[it]].artist == "Artist 3" }
            val longestWait = places.zipWithNext { a, b -> b - a }.max()
            assertTrue("a gap of $longestWait songs", longestWait <= 25)
        }
    }

    @Test fun `a guest does not make it another artist`() {
        val songs = List(12) { song("$it", artist = if (it < 4) listOf("Neon", "Neon feat. Ada", "Neon & Ada", "Neon, Ada")[it] else "Other $it") }
        repeat(50) { seed ->
            val order = SmartShuffle.order(songs, random = Random(seed))
            assertEquals(0, order.asList().zipWithNext().count { (a, b) -> a < 4 && b < 4 })
        }
    }

    @Test fun `a list of one artist still works`() {
        val songs = List(30) { song("$it", album = "Album ${it / 10}") }
        val order = SmartShuffle.order(songs, random = Random(1))
        assertEquals(songs.indices.toList(), order.sorted())
        val sameAlbum = order.asList().zipWithNext().count { (a, b) -> songs[a].album == songs[b].album }
        assertTrue("$sameAlbum times two songs of one album", sameAlbum <= 6)
    }

    @Test fun `ten thousand songs take no time`() {
        val songs = List(10_000) { song("$it", artist = "Artist ${it % 700}", album = "Album ${it % 1500}") }
        SmartShuffle.order(songs) // warm up
        val started = System.nanoTime()
        SmartShuffle.order(songs)
        val ms = (System.nanoTime() - started) / 1_000_000
        assertTrue("$ms ms", ms < 400)
    }
}
