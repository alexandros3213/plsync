package org.plsync.player.car

import android.app.Notification.FLAG_FOREGROUND_SERVICE
import android.app.Notification.FLAG_ONGOING_EVENT
import android.app.Notification.FLAG_ONLY_ALERT_ONCE
import android.app.NotificationManager.IMPORTANCE_DEFAULT
import android.app.NotificationManager.IMPORTANCE_HIGH
import android.app.NotificationManager.IMPORTANCE_LOW
import android.media.AudioAttributes.USAGE_NOTIFICATION
import android.media.AudioAttributes.USAGE_NOTIFICATION_RINGTONE
import org.junit.Assert.assertEquals
import org.junit.Test

private const val INSTAGRAM = "com.instagram.android"
private const val CHAT = "org.example.chat"

/** In the car since 10 s; what arrives here arrives at 20 s. */
private const val ENTERED = 10_000L
private const val NOW = 20_000L

class AlertsTest {
    private fun arrival(
        app: String = CHAT,
        usage: Int = USAGE_NOTIFICATION,
        importance: Int = IMPORTANCE_HIGH,
        letThrough: Boolean = true,
        postedAt: Long = NOW,
        isUpdate: Boolean = false,
        isCall: Boolean = false,
        soundsElsewhere: Boolean = false,
        flags: Int = 0,
    ) = Arrival(app, usage, importance, letThrough, postedAt, isUpdate, isCall, soundsElsewhere, flags)

    private fun Arrival.sounds(quietSince: Long? = ENTERED, lastSound: Long? = null) =
        alertFor(this, setOf(INSTAGRAM), quietSince, lastSound)

    @Test fun `messages of a picked app are quiet, all others are not`() {
        assertEquals(Alert.NONE, arrival(INSTAGRAM).sounds())
        assertEquals(Alert.SOUND, arrival(CHAT).sounds())
    }

    @Test fun `a call rings from every app`() {
        assertEquals(Alert.CALL, arrival(INSTAGRAM, isCall = true).sounds())
        assertEquals(Alert.CALL, arrival(CHAT, isCall = true).sounds())
        assertEquals("a call directly after a message", Alert.CALL, arrival(isCall = true).sounds(lastSound = NOW - 100))
        assertEquals("the app shows who is calling", Alert.CALL, arrival(isCall = true, flags = FLAG_ONGOING_EVENT).sounds())
        assertEquals("answered, or still ringing", Alert.NONE, arrival(isCall = true, isUpdate = true).sounds())
    }

    @Test fun `what Android plays itself is not played twice`() {
        assertEquals("a call with a ringtone", Alert.NONE, arrival(usage = USAGE_NOTIFICATION_RINGTONE, isCall = true).sounds())
        assertEquals("before we got into the car", Alert.NONE, arrival(postedAt = ENTERED - 1).sounds())
        assertEquals("out of the car", Alert.NONE, arrival().sounds(quietSince = null))
    }

    @Test fun `silent stays silent`() {
        assertEquals("a quiet channel", Alert.NONE, arrival(importance = IMPORTANCE_LOW).sounds())
        assertEquals(Alert.SOUND, arrival(importance = IMPORTANCE_DEFAULT).sounds())
        assertEquals("do not disturb", Alert.NONE, arrival(letThrough = false).sounds())
        assertEquals("do not disturb, a call", Alert.NONE, arrival(letThrough = false, isCall = true).sounds())
        assertEquals("sent as silent", Alert.NONE, arrival(flags = 1 shl 17).sounds())
        assertEquals("another one of the group sounds", Alert.NONE, arrival(soundsElsewhere = true).sounds())
    }

    @Test fun `an update sounds unless the app asked for one sound only`() {
        assertEquals("the next message in a chat", Alert.SOUND, arrival(isUpdate = true).sounds())
        assertEquals("the progress of a download", Alert.NONE, arrival(isUpdate = true, flags = FLAG_ONLY_ALERT_ONCE).sounds())
        assertEquals("its beginning", Alert.SOUND, arrival(flags = FLAG_ONLY_ALERT_ONCE).sounds())
    }

    @Test fun `what is there all the time does not sound`() {
        assertEquals(Alert.NONE, arrival(flags = FLAG_ONGOING_EVENT).sounds())
        assertEquals(Alert.NONE, arrival(flags = FLAG_FOREGROUND_SERVICE).sounds())
    }

    @Test fun `one sound a second is enough for an app`() {
        assertEquals("a message and the summary of its group", Alert.NONE, arrival().sounds(lastSound = NOW - 20))
        assertEquals(Alert.SOUND, arrival().sounds(lastSound = NOW - 1000))
    }
}
