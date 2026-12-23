package org.plsync.player.playback

import kotlin.random.Random
import org.plsync.core.Track

/**
 * A shuffled order that also feels shuffled. Plain chance likes to put three songs of one artist in a row;
 * here every artist's songs are spread over the whole list, and an artist's albums over the artist's songs.
 *
 * How: put the list on a circle. Each artist gets a random starting angle and their songs sit at equal
 * distances from there, moved a little by chance. Read the circle from the first song on.
 */
object SmartShuffle {
    /**
     * Places in [songs] in the order they should play.
     *
     * @param first the song that plays now and stays first; null picks one by chance
     * @param notFirst when the first one is picked by chance, it is never this one. "Shuffle" that starts with
     *   the top song of the list looks broken, even when it was honest chance.
     */
    fun order(songs: List<Track>, first: Int? = null, notFirst: Int? = 0, random: Random = Random): IntArray {
        if (songs.isEmpty()) return IntArray(0)
        val start = first ?: pickStart(songs.size, notFirst, random)
        val circle = spread(songs.indices.toList(), random) { artistOf(songs[it]) }
            .let { byArtist -> spreadAlbums(byArtist, songs, random) }
        val at = circle.indexOf(start)
        val order = IntArray(songs.size) { circle[(at + it) % circle.size] }
        separateNeighbours(order, songs)
        return order
    }

    private fun pickStart(size: Int, notFirst: Int?, random: Random): Int {
        if (notFirst == null || notFirst !in 0 until size || size == 1) return random.nextInt(size)
        return random.nextInt(size - 1).let { if (it >= notFirst) it + 1 else it }
    }

    /** Spreads the members of each group evenly over the circle. */
    private fun spread(places: List<Int>, random: Random, group: (Int) -> String): List<Int> {
        val angles = HashMap<Int, Double>(places.size * 2)
        for (members in places.groupBy(group).values) {
            val step = 1.0 / members.size
            val offset = random.nextDouble() * step
            members.shuffled(random).forEachIndexed { i, place ->
                angles[place] = offset + (i + random.nextDouble(-0.15, 0.15)) * step
            }
        }
        return places.sortedBy { angles.getValue(it) }
    }

    /** Keeps the artists where they are, and deals each artist's own songs so that their albums alternate. */
    private fun spreadAlbums(circle: List<Int>, songs: List<Track>, random: Random): List<Int> {
        val dealt = circle.groupBy { artistOf(songs[it]) }
            .mapValues { (_, places) -> ArrayDeque(spread(places, random) { songs[it].album.lowercase() }) }
        return circle.map { dealt.getValue(artistOf(songs[it])).removeFirst() }
    }

    /**
     * Two of the same artist that still ended up side by side: the second one changes places with a song nearby.
     * Later songs are tried first; at the end of the list only earlier ones are left. The first song stays first.
     */
    private fun separateNeighbours(order: IntArray, songs: List<Track>) {
        val artists = Array(order.size) { artistOf(songs[order[it]]) }
        fun clash(i: Int) = i in 1 until order.size && artists[i] == artists[i - 1]
        fun swap(i: Int, j: Int) {
            order[i] = order[j].also { order[j] = order[i] }
            artists[i] = artists[j].also { artists[j] = artists[i] }
        }
        for (i in 1 until order.size) {
            if (!clash(i)) continue
            val nearby = (i + 1..minOf(i + REACH, order.lastIndex)) + (i - 2 downTo maxOf(1, i - REACH))
            nearby.firstOrNull { j ->
                swap(i, j)
                val helped = !clash(i) && !clash(i + 1) && !clash(j) && !clash(j + 1)
                if (!helped) swap(i, j)
                helped
            }
        }
    }

    /** "A feat. B" and "A & B" count as A. */
    private fun artistOf(song: Track): String =
        song.artist.lowercase().split(" feat", " ft.", " & ", ", ", ";", " x ", limit = 2).first().trim()

    private const val REACH = 12
}
