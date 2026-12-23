package org.plsync.player.car

import android.app.NotificationChannel
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import kotlin.math.pow
import kotlin.time.Duration
import kotlin.time.Duration.Companion.seconds
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** Plays what Android leaves out for us in the car: the sound and the vibration a notification would have had. */
class AlertSounds(private val context: Context, private val scope: CoroutineScope) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val vibrator = context.getSystemService(Vibrator::class.java)
    private var playing: Job? = null

    /**
     * How a sound goes out, and which of the phone's volumes it follows.
     *
     * A message can't play as a notification: while we ask Android for quiet, it blocks that kind of sound for all
     * apps, ours too. It plays like the voice of a navigation app, which takes the same way to the car's speakers.
     */
    private enum class Way(val usage: Int, val stream: Int, val longest: Duration) {
        MESSAGE(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE, AudioManager.STREAM_NOTIFICATION, 10.seconds),
        CALL(AudioAttributes.USAGE_NOTIFICATION_RINGTONE, AudioManager.STREAM_RING, 60.seconds),
        ALARM(AudioAttributes.USAGE_ALARM, AudioManager.STREAM_ALARM, 60.seconds),
    }

    /** @param repeat until [stop] is called */
    fun play(channel: NotificationChannel, call: Boolean, repeat: Boolean) {
        // Android doesn't play these sounds into a phone call either
        val mode = audio.mode
        if (mode != AudioManager.MODE_NORMAL && !(call && mode == AudioManager.MODE_RINGTONE)) return
        val way = when {
            channel.audioAttributes?.usage == AudioAttributes.USAGE_ALARM -> Way.ALARM
            call -> Way.CALL
            else -> Way.MESSAGE
        }
        stop()
        vibrate(channel, repeat)
        val sound = channel.sound ?: return
        // 0 also means that the phone is set to vibrate or to silent
        if (audio.getStreamVolume(way.stream) > 0) playing = scope.launch { sound(sound, way, repeat) }
    }

    fun stop() {
        playing?.cancel()
        vibrator.cancel()
    }

    private suspend fun sound(sound: Uri, way: Way, repeat: Boolean) {
        val kind = AudioAttributes.Builder().setUsage(way.usage).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
        val ringtone = withContext(Dispatchers.IO) { open(sound, kind, way) } ?: return
        // music gets quieter for a message and pauses for a call
        val gain = if (way == Way.MESSAGE) AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK else AudioManager.AUDIOFOCUS_GAIN_TRANSIENT
        val focus = AudioFocusRequest.Builder(gain).setAudioAttributes(kind).build()
        audio.requestAudioFocus(focus)
        try {
            withTimeoutOrNull(way.longest) {
                do {
                    ringtone.play()
                    while (ringtone.isPlaying) delay(200)
                } while (repeat)
            }
        } finally {
            ringtone.stop()
            audio.abandonAudioFocusRequest(focus)
        }
    }

    /** Also opens sounds that only Android itself may read. */
    private fun open(sound: Uri, kind: AudioAttributes, way: Way): Ringtone? = RingtoneManager.getRingtone(context, sound)?.apply {
        audioAttributes = kind
        if (way == Way.MESSAGE && Build.VERSION.SDK_INT >= 28) volume = notificationVolume()
    }

    /** The volume of media comes on top of this one, but that is usually on full in the car, and turned up or down there. */
    private fun notificationVolume(): Float {
        if (Build.VERSION.SDK_INT < 28) return 1f
        val step = audio.getStreamVolume(AudioManager.STREAM_NOTIFICATION)
        return 10f.pow(audio.getStreamVolumeDb(AudioManager.STREAM_NOTIFICATION, step, AudioDeviceInfo.TYPE_BLUETOOTH_A2DP) / 20)
    }

    @Suppress("DEPRECATION") // the newer way needs Android 13
    private fun vibrate(channel: NotificationChannel, repeat: Boolean) {
        val wanted = when (audio.ringerMode) {
            AudioManager.RINGER_MODE_NORMAL -> channel.shouldVibrate()
            AudioManager.RINGER_MODE_VIBRATE -> channel.shouldVibrate() || channel.sound != null
            else -> false
        }
        if (!wanted) return
        val pattern = channel.vibrationPattern?.takeIf { times -> times.any { it > 0 } && times.none { it < 0 } } ?: BUZZ
        // the only kind of vibration for messages that isn't blocked together with the sounds
        val kind = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_COMMUNICATION_REQUEST).build()
        vibrator.vibrate(VibrationEffect.createWaveform(pattern, if (repeat) 0 else -1), kind)
    }

    private companion object {
        /** Android's own, for channels without one: pause, buzz, pause, buzz. */
        val BUZZ = longArrayOf(0, 250, 250, 250)
    }
}
