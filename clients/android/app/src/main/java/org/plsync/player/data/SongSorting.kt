package org.plsync.player.data

import java.text.CollationKey
import java.text.Collator
import java.text.Normalizer
import org.plsync.core.Track

/**
 * A song in a list on screen.
 *
 * @property place where it stands in the playlist's own order, counted from 0: removing needs that, however the
 *   list is sorted
 * @property key the same for the same song after sorting or removing others; a song can be in a playlist twice
 */
class ListedSong(val song: Track, val place: Int, val key: String)

fun List<Track>.listed(): List<ListedSong> {
    val seen = HashMap<String, Int>(size * 2)
    return mapIndexed { place, song ->
        val copy = seen.merge(song.id, 1, Int::plus)
        ListedSong(song, place, "${song.id}/$copy")
    }
}

/** Names are compared the way people do it: capitals and accents don't matter, Greek stands after Latin. */
fun List<ListedSong>.sortedFor(order: SongOrder): List<ListedSong> = when (order) {
    SongOrder.LIST -> this
    SongOrder.TITLE -> sortedByNames({ it.title })
    SongOrder.ARTIST -> sortedByNames({ it.artist }, { it.album }, then = ::byTrack)
    SongOrder.ALBUM -> sortedByNames({ it.album }, then = ::byTrack)
    SongOrder.ADDED -> sortedByDescending { it.song.created.orEmpty() }
    SongOrder.LENGTH -> sortedByDescending { it.song.duration }
    SongOrder.PLAYS -> sortedByDescending { it.song.playCount ?: 0u }
}

/** What someone types into the filter of a list: every word must be in the title, the artist or the album. */
fun List<ListedSong>.matching(filter: String): List<ListedSong> {
    val words = filter.trim().split(' ').filter { it.isNotEmpty() }
    if (words.isEmpty()) return this
    return filter { listed ->
        val song = listed.song
        words.all { it.within(song.title) || it.within(song.artist) || it.within(song.album) }
    }
}

/** "Bjork" finds "Björk", and "Φωτα" finds "Φώτα". */
fun String.within(text: String): Boolean = text.withoutAccents().contains(withoutAccents(), ignoreCase = true)

private fun String.withoutAccents(): String =
    if (all { it.code < 128 }) this
    else Normalizer.normalize(this, Normalizer.Form.NFD).filterNot { Character.getType(it) == Character.NON_SPACING_MARK.toInt() }

private fun byTrack(a: Track, b: Track): Int =
    compareValuesBy(a, b, { it.disc ?: 1u }, { it.track ?: UInt.MAX_VALUE })

/** Comparing names is slow, so each name is prepared once and not again for every comparison. */
private fun List<ListedSong>.sortedByNames(
    vararg names: (Track) -> String, then: Comparator<Track> = Comparator { _, _ -> 0 },
): List<ListedSong> {
    val collator = Collator.getInstance().apply { strength = Collator.SECONDARY }
    class Keyed(val listed: ListedSong, val keys: List<CollationKey>)
    return map { listed -> Keyed(listed, names.map { collator.getCollationKey(it(listed.song)) }) }
        .sortedWith { a, b ->
            for (i in names.indices) {
                val order = a.keys[i].compareTo(b.keys[i])
                if (order != 0) return@sortedWith order
            }
            then.compare(a.listed.song, b.listed.song)
        }
        .map { it.listed }
}
