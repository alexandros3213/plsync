package org.plsync.player

import android.app.Application
import android.content.Context
import coil3.ImageLoader
import coil3.SingletonImageLoader
import kotlinx.coroutines.launch
import org.plsync.core.CoreException
import org.plsync.player.data.Covers

class PlsyncApp : Application(), SingletonImageLoader.Factory {
    val graph by lazy { AppGraph(this) }

    /** The library opens in the background while the first screen is being drawn. */
    override fun onCreate() {
        super.onCreate()
        graph.scope.launch {
            try {
                graph.session.start()
            } catch (e: CoreException) {
                graph.messages.say(e.message ?: "The library didn't open.")
            }
        }
    }

    override fun newImageLoader(context: Context): ImageLoader = Covers.imageLoader(this, graph.session)
}
