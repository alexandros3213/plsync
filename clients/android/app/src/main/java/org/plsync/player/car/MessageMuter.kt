package org.plsync.player.car

import android.app.Notification
import android.content.ComponentName
import android.content.Context
import android.media.AudioAttributes
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationManagerCompat
import kotlin.time.Duration.Companion.seconds
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.plsync.player.graph

/**
 * Keeps the messages of the picked apps quiet in the car. They still show up in the notification list.
 *
 * Android can't silence single apps for a while. What it offers is a request to leave out the sound and vibration of
 * all notifications, except for calls. So we make that request while we are in the car, and play the sounds of
 * all other apps ourselves (which ones: [alertFor]). Nothing is changed for good: when this service ends, whatever the
 * reason, Android forgets the request.
 *
 * It only runs in the car, so nobody's notifications come through here at any other time.
 */
class MessageMuter : NotificationListenerService() {
    private val car get() = graph.car
    private val sounds by lazy { AlertSounds(this, graph.scope) }
    private var watch: Job? = null

    /** Since when Android leaves out the sounds; null while it doesn't. */
    private var quietSince: Long? = null

    /** The notifications that are there now, to tell an update from a new one. */
    private val present = mutableSetOf<String>()

    /** Calls that wait for an answer, and what gives up on each of them after a while. */
    private val calls = mutableMapOf<String, Job>()
    private val lastSound = mutableMapOf<String, Long>()

    override fun onListenerConnected() {
        present += currentRanking?.orderedKeys.orEmpty()
        watch = graph.scope.launch {
            car.quiet.collect { quiet ->
                askForQuiet()
                if (!quiet) requestUnbind()
            }
        }
    }

    /** Android has already dropped our request by now. */
    override fun onListenerDisconnected() {
        watch?.cancel()
        calls.values.forEach { it.cancel() }
        calls.clear()
        present.clear()
        quietSince = null
        sounds.stop()
    }

    private fun askForQuiet() {
        requestListenerHints(if (car.quiet.value && calls.isEmpty()) HINT_HOST_DISABLE_NOTIFICATION_EFFECTS else 0)
        onListenerHintsChanged(currentListenerHints) // Android only calls it when the answer is a new one
    }

    /** Android's answer, for the requests of all apps together. A watch may ask for complete silence: then we play nothing. */
    override fun onListenerHintsChanged(hints: Int) {
        val quiet = hints and (HINT_HOST_DISABLE_NOTIFICATION_EFFECTS or HINT_HOST_DISABLE_EFFECTS) == HINT_HOST_DISABLE_NOTIFICATION_EFFECTS
        quietSince = if (quiet) quietSince ?: System.currentTimeMillis() else null
    }

    override fun onNotificationPosted(sbn: StatusBarNotification, rankingMap: RankingMap) {
        val isUpdate = !present.add(sbn.key)
        val ranking = Ranking()
        if (!rankingMap.getRanking(sbn.key, ranking)) return
        val channel = ranking.channel ?: return
        val notification = sbn.notification
        val arrival = Arrival(
            app = sbn.packageName,
            usage = channel.audioAttributes?.usage ?: AudioAttributes.USAGE_NOTIFICATION,
            importance = ranking.importance,
            letThrough = ranking.matchesInterruptionFilter(),
            postedAt = sbn.postTime,
            isUpdate = isUpdate,
            isCall = notification.wantsAnswer(),
            soundsElsewhere = notification.soundsElsewhere(),
            flags = notification.flags,
        )
        // nothing may interrupt a call that is ringing
        val alert = if (calls.isEmpty()) alertFor(arrival, car.prefs.quietApps.value, quietSince, lastSound[arrival.app]) else Alert.NONE
        if (alert != Alert.NONE) {
            lastSound[arrival.app] = arrival.postedAt
            val repeat = alert == Alert.CALL && arrival.flags and Notification.FLAG_INSISTENT != 0
            sounds.play(channel, alert == Alert.CALL, repeat)
        }
        if (!arrival.isCall) callEnded(sbn.key) else if (!isUpdate) callStarted(sbn.key)
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        present -= sbn.key
        callEnded(sbn.key)
    }

    /**
     * An app may play its ringing itself, as the kind of sound that is blocked now. To be sure that it can be heard, we
     * take our request back until the call is answered, or for a minute at the most.
     */
    private fun callStarted(key: String) {
        calls[key] = graph.scope.launch {
            delay(60.seconds)
            callEnded(key)
        }
        askForQuiet()
    }

    private fun callEnded(key: String) {
        val call = calls.remove(key) ?: return
        sounds.stop()
        askForQuiet()
        call.cancel()
    }

    companion object {
        /** The permission for this can only be given in Android's own settings. */
        fun isAllowed(context: Context) = context.packageName in NotificationManagerCompat.getEnabledListenerPackages(context)

        fun name(context: Context) = ComponentName(context, MessageMuter::class.java)

        /** Has Android start the service. Does nothing without the permission, or when it is running. */
        fun start(context: Context) = requestRebind(name(context))
    }
}
