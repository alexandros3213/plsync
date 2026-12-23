package org.plsync.player.playback

import android.app.PendingIntent
import android.content.Intent
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.RenderersFactory
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaLibraryService
import androidx.media3.session.MediaSession
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import org.plsync.player.AppGraph
import org.plsync.player.MainActivity
import org.plsync.player.R
import org.plsync.player.graph

/**
 * Plays in the background, with the system's controls: notification, lock screen, headphones, car.
 *
 * It only builds the player and connects the pieces. What each piece does is in its own file:
 * [SessionCallback] (buttons from outside, going on with the last queue), [QueueKeeper] (remembers the queue),
 * [PlayReporter] (tells the server), [PlaybackErrors] (skips what can't be played).
 */
@OptIn(UnstableApi::class)
class PlaybackService : MediaLibraryService() {
    private lateinit var graph: AppGraph
    private lateinit var player: ExoPlayer
    private lateinit var session: MediaLibrarySession
    private lateinit var keeper: QueueKeeper
    private var buttons: Job? = null

    override fun onCreate() {
        super.onCreate()
        graph = applicationContext.graph
        player = newPlayer()
        session = MediaLibrarySession.Builder(this, player, SessionCallback(graph))
            .setSessionActivity(openPlayer())
            .setBitmapLoader(graph.coverBitmaps)
            .setMediaButtonPreferences(SessionButtons.all(shuffle = false, loved = false))
            .build()
        setMediaNotificationProvider(
            DefaultMediaNotificationProvider.Builder(this).setChannelName(R.string.channel_playback).build()
                .apply { setSmallIcon(R.drawable.ic_notification) },
        )
        keeper = QueueKeeper(player, graph.queue, graph.session, graph.scope) { graph.player.from }
        player.addListener(keeper)
        player.addListener(PlayReporter(player, graph.session, graph.scope))
        player.addListener(PlaybackErrors(player, graph.messages))
        player.addListener(Rewinder(player))
        graph.player.attach(player)
        buttons = graph.scope.launch { keepButtonsRight() }
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaLibrarySession = session

    override fun onDestroy() {
        buttons?.cancel()
        keeper.finish()
        graph.player.detach(player)
        player.release()
        session.release()
        super.onDestroy()
    }

    /** Shuffle and the heart in the notification show how things are, also after a tap in the app. */
    private suspend fun keepButtonsRight() {
        combine(graph.player.shuffle, graph.player.now, graph.loved.changes) { shuffle, now, _ ->
            shuffle to (now != null && graph.loved.isLoved(now.song))
        }.distinctUntilChanged().collect { (shuffle, loved) ->
            session.setMediaButtonPreferences(SessionButtons.all(shuffle, loved))
        }
    }

    private fun newPlayer(): ExoPlayer {
        // joins the songs smoothly; with transitions off it only passes the audio on
        val sink = TransitionAudioSink.of(this, TransitionSongRules(graph))
        // sound only: no video or subtitle parts to set up for every song
        val soundOnly = RenderersFactory { handler, _, listener, _, _ ->
            arrayOf(SongRenderer(this, handler, listener, sink))
        }
        // a minute and a half ahead: enough for most holes in the network on the road
        val buffer = DefaultLoadControl.Builder()
            .setBufferDurationsMs(90_000, 120_000, 800, 2_000)
            .setTargetBufferBytes(minOf(48L * 1024 * 1024, Runtime.getRuntime().maxMemory() / 5).toInt())
            .build()
        val sources = DefaultMediaSourceFactory(graph.songCache.source).setLoadErrorHandlingPolicy(PatientLoading())
        val music = AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build()
        return ExoPlayer.Builder(this, soundOnly, sources)
            .setLoadControl(buffer)
            .setAudioAttributes(music, /* handleAudioFocus = */ true)
            .setHandleAudioBecomingNoisy(true)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .build()
            // the first seconds of the next song are ready, so "next" answers at once
            .apply { preloadConfiguration = ExoPlayer.PreloadConfiguration(10_000_000L) }
    }

    private fun openPlayer(): PendingIntent {
        val open = Intent(this, MainActivity::class.java).setAction(MainActivity.ACTION_OPEN_PLAYER)
        return PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }
}
