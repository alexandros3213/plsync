package org.plsync.player.playback

import android.app.Application
import androidx.annotation.OptIn
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.plsync.player.song
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/** What "play" finds after a list has played to its end. */
@OptIn(UnstableApi::class)
@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [35])
class RewinderTest {
    private val player = ExoPlayer.Builder(RuntimeEnvironment.getApplication()).build().apply {
        setMediaItems(listOf("a", "b", "c").map { QueueEntry(song(it)).toMediaItem() })
        play()
    }
    private val rewinder = Rewinder(player)

    @After fun close() = player.release()

    @Test fun `a list that is over waits at its first song`() {
        player.seekTo(2, 200_000)
        rewinder.onPlaybackStateChanged(Player.STATE_ENDED)
        assertEquals("a", player.currentMediaItem?.song?.id)
        assertEquals(0, player.currentPosition)
        assertFalse(player.playWhenReady)
    }

    @Test fun `a shuffled one at the song it began with`() {
        player.setShuffleOrder(PlayOrder(intArrayOf(1, 2, 0)) { size, start -> PlayOrder.startingWith(start, size) })
        player.shuffleModeEnabled = true
        player.seekTo(0, 200_000)
        rewinder.onPlaybackStateChanged(Player.STATE_ENDED)
        assertEquals("b", player.currentMediaItem?.song?.id)
    }

    @Test fun `it only does something at the end`() {
        player.seekTo(1, 5_000)
        rewinder.onPlaybackStateChanged(Player.STATE_BUFFERING)
        rewinder.onPlaybackStateChanged(Player.STATE_READY)
        assertEquals("b", player.currentMediaItem?.song?.id)
        assertEquals(5_000, player.currentPosition)
        assertTrue(player.playWhenReady)
    }

    @Test fun `an emptied queue is left alone`() {
        player.clearMediaItems()
        rewinder.onPlaybackStateChanged(Player.STATE_ENDED)
        assertEquals(0, player.mediaItemCount)
    }
}
