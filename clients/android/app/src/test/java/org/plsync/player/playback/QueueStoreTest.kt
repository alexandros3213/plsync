package org.plsync.player.playback

import android.app.Application
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.plsync.player.song
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/** What is playing must survive the app being closed: "play" on the headphones depends on it. */
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [35])
class QueueStoreTest {
    private val app: Application = RuntimeEnvironment.getApplication()

    private val writing = Job()

    /** Another one each time, like after a restart: what the one before it had to write is written. */
    private suspend fun store(): QueueStore {
        writing.children.forEach { it.join() }
        return QueueStore(app, CoroutineScope(Dispatchers.Unconfined + writing))
    }

    private val songs = listOf(song("a", "Φώτα", seconds = 201, track = 3), song("b"), song("c"))
    private val from = PlaySource(PlaySource.Kind.PLAYLIST, "p1", "Road trip")

    @Test fun `a queue comes back as it was`() = runBlocking {
        store().apply {
            saveSongs("home", songs.mapIndexed { i, it -> QueueEntry(it, queued = i == 1) }, intArrayOf(2, 0, 1), from)
            savePlace(2, 61_500, 2)
        }
        val back = store().load("home")!!
        assertEquals(songs, back.entries.map { it.song })
        assertEquals(listOf(false, true, false), back.entries.map { it.queued })
        assertArrayEquals(intArrayOf(2, 0, 1), back.order)
        assertEquals("c", back.current.id)
        assertEquals(61_500L, back.positionMs)
        assertEquals(2, back.repeat)
        assertEquals(from, back.from)
    }

    @Test fun `another library does not get it`() = runBlocking {
        store().apply { saveSongs("home", songs.map { QueueEntry(it) }, null, from); savePlace(0, 0, 0) }
        assertNull(store().load("demo"))
    }

    @Test fun `there is nothing to go on with at first, and after clearing`() = runBlocking {
        assertFalse(store().hasQueue())
        assertNull(store().load("home"))
        store().apply { saveSongs("home", songs.map { QueueEntry(it) }, null, null); savePlace(1, 5, 0) }
        assertTrue(store().hasQueue())
        store().clear()
        assertFalse(store().hasQueue())
        assertNull(store().load("home"))
    }

    @Test fun `a broken file is not a crash`() = runBlocking {
        store().apply { saveSongs("home", songs.map { QueueEntry(it) }, null, null); savePlace(1, 5, 0) }
        assertEquals("b", store().load("home")?.current?.id)
        File(app.filesDir, "queue.json").writeText("""{"library":"home","songs":[{"id":""")
        assertNull(store().load("home"))
    }

    @Test fun `numbers that no longer fit are corrected`() = runBlocking {
        store().apply { saveSongs("home", songs.map { QueueEntry(it) }, intArrayOf(0, 1), null); savePlace(9, -4, 0) }
        val back = store().load("home")!!
        assertNull("an order for other songs", back.order)
        assertEquals("c", back.current.id)
        assertEquals(0L, back.positionMs)
    }
}
