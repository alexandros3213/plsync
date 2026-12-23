package org.plsync.player.data

import android.util.Log
import android.util.LruCache
import org.plsync.core.CoreException
import org.plsync.core.LyricsInfo
import org.plsync.core.Track

/** The words of the songs that were looked at lately. */
class Lyrics(private val session: Session) {
    sealed interface Answer
    class Found(val lyrics: LyricsInfo) : Answer
    data object None : Answer
    class Failed(val error: String) : Answer

    private val seen = LruCache<String, Answer>(40)

    /** What is known already, so that going back to the lyrics doesn't blink. */
    fun known(song: Track): Answer? = seen.get(key(song))

    suspend fun of(song: Track): Answer = known(song) ?: try {
        val lyrics = session.call { it.lyrics(song) }
        val answer = if (lyrics == null || lyrics.lines.none { it.text.isNotBlank() }) None else Found(lyrics)
        answer.also { seen.put(key(song), it) }
    } catch (e: CoreException) {
        Log.i(TAG, "lyrics: ${e.message}")
        Failed(e.message ?: "The lyrics didn't load.")
    }

    private fun key(song: Track) = "${session.libraryKey}/${song.id}"
}
