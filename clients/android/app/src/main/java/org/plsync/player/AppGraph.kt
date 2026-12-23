package org.plsync.player

import android.app.Application
import android.content.Context
import android.util.Log
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import org.plsync.player.car.CarMode
import org.plsync.player.data.Library
import org.plsync.player.data.Loved
import org.plsync.player.data.Lyrics
import org.plsync.player.data.Marks
import org.plsync.player.data.Messages
import org.plsync.player.data.PlaylistEdits
import org.plsync.player.data.Search
import org.plsync.player.data.Session
import org.plsync.player.data.Settings
import org.plsync.player.data.ShareStats
import org.plsync.player.data.SignIn
import org.plsync.player.data.TAG
import org.plsync.player.playback.CoverBitmaps
import org.plsync.player.playback.PlayerConnection
import org.plsync.player.playback.QueueStore
import org.plsync.player.playback.SongCache
import org.plsync.player.playback.Starter

/**
 * One of everything that lives as long as the app, made here and nowhere else. Screens get it from
 * `LocalGraph.current`, services and receivers from `context.graph`.
 *
 * Who needs whom can be read off the constructors below; there is no dependency injection library.
 */
class AppGraph(app: Application) {
    val messages = Messages()

    /** For work that must finish even if the screen that started it is gone. Runs on the main thread. */
    val scope = CoroutineScope(
        SupervisorJob() + Dispatchers.Main.immediate + CoroutineExceptionHandler { _, e ->
            Log.e(TAG, "unexpected", e)
            messages.say("Something went wrong. If it happens again, please report it.")
        },
    )
    val settings = Settings(app)
    val session = Session(app)

    val library = Library(session, scope)
    val marks = Marks(session, scope)
    val loved = Loved(session, library, messages, scope)
    val edits = PlaylistEdits(session, library, marks, messages, scope)
    val stats = ShareStats(session, messages, scope)
    val lyrics = Lyrics(session)
    val search = Search(session, settings, scope)

    val queue = QueueStore(app, scope)
    val songCache = SongCache(app, session)
    val coverBitmaps = CoverBitmaps(app, scope)
    val player = PlayerConnection(app, session, settings, queue, messages, scope)
    val starter = Starter(session, library, player, messages, scope)
    val car = CarMode(app, scope)

    val signIn = SignIn(session, messages, scope, onNewLibrary = {
        player.reset()
        library.reset()
        loved.reset()
        marks.reset()
        stats.reset()
        search.type("")
    }, onNewPlsync = {
        library.refresh()
        marks.reset()
        stats.reset()
    })
}

val Context.graph: AppGraph get() = (applicationContext as PlsyncApp).graph
