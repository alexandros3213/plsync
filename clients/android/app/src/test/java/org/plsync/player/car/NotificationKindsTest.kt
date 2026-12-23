package org.plsync.player.car

import android.app.Application
import android.app.Notification
import android.app.PendingIntent
import android.app.Person
import android.content.Intent
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [35])
class NotificationKindsTest {
    private val context: Application = RuntimeEnvironment.getApplication()
    private val open = PendingIntent.getActivity(context, 0, Intent(), PendingIntent.FLAG_IMMUTABLE)
    private val anna = Person.Builder().setName("Anna").build()

    private fun notification(change: Notification.Builder.() -> Unit) =
        Notification.Builder(context, "channel").setSmallIcon(android.R.drawable.ic_menu_call).apply(change).build()

    @Test fun `a call that comes in wants an answer`() {
        assertTrue(notification { style = Notification.CallStyle.forIncomingCall(anna, open, open); setFullScreenIntent(open, true) }.wantsAnswer())
        assertTrue("the older way", notification { setCategory(Notification.CATEGORY_CALL); setOngoing(true) }.wantsAnswer())
        assertTrue("an alarm clock", notification { setCategory(Notification.CATEGORY_ALARM); setFullScreenIntent(open, true) }.wantsAnswer())
    }

    @Test fun `a running call, a missed call and a message do not`() {
        assertFalse(notification { style = Notification.CallStyle.forOngoingCall(anna, open); setFullScreenIntent(open, true) }.wantsAnswer())
        assertFalse(notification { setCategory(Notification.CATEGORY_MISSED_CALL) }.wantsAnswer())
        assertFalse("missed, in an app that calls it a call", notification { setCategory(Notification.CATEGORY_CALL) }.wantsAnswer())
        assertFalse(notification { setCategory(Notification.CATEGORY_MESSAGE) }.wantsAnswer())
    }

    @Test fun `only one of a group makes the sound`() {
        fun inGroup(summary: Boolean, behaviour: Int) =
            notification { setGroup("chat"); setGroupSummary(summary); setGroupAlertBehavior(behaviour) }.soundsElsewhere()
        assertTrue(inGroup(summary = true, Notification.GROUP_ALERT_CHILDREN))
        assertFalse(inGroup(summary = false, Notification.GROUP_ALERT_CHILDREN))
        assertTrue(inGroup(summary = false, Notification.GROUP_ALERT_SUMMARY))
        assertFalse(inGroup(summary = true, Notification.GROUP_ALERT_SUMMARY))
        assertFalse(inGroup(summary = false, Notification.GROUP_ALERT_ALL))
        assertFalse(notification { setGroupAlertBehavior(Notification.GROUP_ALERT_SUMMARY) }.soundsElsewhere())
    }
}
