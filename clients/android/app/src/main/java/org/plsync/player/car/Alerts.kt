package org.plsync.player.car

import android.app.Notification
import android.app.NotificationManager.IMPORTANCE_DEFAULT
import android.media.AudioAttributes.USAGE_NOTIFICATION_RINGTONE
import android.os.Build

// Which notification may be heard in the car. Android leaves out all of their sounds there because we asked for it
// (see MessageMuter), so these are Android's own rules, plus one: the apps you picked stay quiet.

/** What we look at when a notification arrives. No title and no text: they are none of our business. */
class Arrival(
    val app: String,
    /** The kind of sound its channel plays, one of AudioAttributes.USAGE_… */
    val usage: Int,
    /** How much it may disturb, as the app and the phone's settings say. */
    val importance: Int,
    /** False while Do Not Disturb holds it back. */
    val letThrough: Boolean,
    /** Milliseconds since 1970. */
    val postedAt: Long,
    /** It replaces one that was there already. */
    val isUpdate: Boolean,
    /** See [Notification.wantsAnswer]. */
    val isCall: Boolean,
    /** See [Notification.soundsElsewhere]. */
    val soundsElsewhere: Boolean,
    val flags: Int,
)

enum class Alert { NONE, SOUND, CALL }

/**
 * @param quietSince when Android began to leave out the sounds for us; null while it doesn't
 * @param lastSound when we last played something for the same app; null when we didn't
 */
fun alertFor(arrival: Arrival, quietApps: Set<String>, quietSince: Long?, lastSound: Long?): Alert = with(arrival) {
    fun has(flag: Int) = flags and flag != 0
    when {
        // Android has played these itself: what came before we asked, and everything that sounds like a call
        quietSince == null || postedAt < quietSince || usage == USAGE_NOTIFICATION_RINGTONE -> Alert.NONE
        importance < IMPORTANCE_DEFAULT || !letThrough || soundsElsewhere || has(FLAG_SILENT) -> Alert.NONE
        // a call rings from every app, but only when it comes in and not again when it is answered
        isCall -> if (isUpdate) Alert.NONE else Alert.CALL
        app in quietApps -> Alert.NONE
        // a new message in the same chat is an update too, and may sound; the progress of a download asks not to
        isUpdate && has(Notification.FLAG_ONLY_ALERT_ONCE) -> Alert.NONE
        // the player, navigation, a running download: they are there all the time and have nothing new to say
        has(Notification.FLAG_ONGOING_EVENT) || has(Notification.FLAG_FOREGROUND_SERVICE) -> Alert.NONE
        // apps send a message and the summary of its group at the same moment; Android plays one sound a second as well
        lastSound != null && postedAt - lastSound < 1000 -> Alert.NONE
        else -> Alert.SOUND
    }
}

/** Somebody is calling, or something as urgent as an alarm wants the whole screen. A missed or a running call is none. */
fun Notification.wantsAnswer(): Boolean {
    val callStyle = if (Build.VERSION.SDK_INT >= 31) {
        // reading extras fails if the other app put something of its own in there
        runCatching { extras.getInt(Notification.EXTRA_CALL_TYPE) }.getOrDefault(0)
    } else {
        0
    }
    if (callStyle != 0) return callStyle != Notification.CallStyle.CALL_TYPE_ONGOING
    return fullScreenIntent != null ||
        category == Notification.CATEGORY_CALL && flags and Notification.FLAG_ONGOING_EVENT != 0
}

/** In a group of notifications either the single ones make the sound or the summary, as the app says. */
fun Notification.soundsElsewhere(): Boolean = when {
    group == null -> false
    flags and Notification.FLAG_GROUP_SUMMARY != 0 -> groupAlertBehavior == Notification.GROUP_ALERT_CHILDREN
    else -> groupAlertBehavior == Notification.GROUP_ALERT_SUMMARY
}

/** Notification.FLAG_SILENT, new in Android 16 and not in the public list yet: the app asked for no sound. */
private const val FLAG_SILENT = 1 shl 17
