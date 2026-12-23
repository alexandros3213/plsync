package org.plsync.player.car

import android.app.Application
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

private const val PASSAT = "00:11:22:33:44:55"
private const val HEADPHONES = "66:77:88:99:AA:BB"

@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [35]) // the app's own one would load the core
class CarModeTest {
    private val app: Application = RuntimeEnvironment.getApplication()
    private fun start() = CarMode(app, CoroutineScope(Dispatchers.Unconfined))

    private fun inThePassat() = start().apply {
        turn(true)
        choose(Car(PASSAT, "VW BT 1234"))
        connected(PASSAT)
    }

    @Test fun `it is off at first, with Instagram picked and no car`() {
        val prefs = start().prefs
        assertFalse(prefs.on.value)
        assertNull(prefs.car.value)
        assertEquals(setOf("com.instagram.android"), prefs.quietApps.value)
    }

    @Test fun `only the chosen car counts`() {
        val car = start()
        car.turn(true)
        car.connected(PASSAT)
        assertFalse("no car chosen yet", car.quiet.value)
        car.choose(Car(PASSAT, "VW BT 1234"))
        car.connected(HEADPHONES)
        assertFalse(car.quiet.value)
        car.connected(PASSAT)
        assertTrue(car.quiet.value)
        car.disconnected(HEADPHONES)
        assertTrue(car.quiet.value)
        car.disconnected(PASSAT)
        assertFalse(car.quiet.value)
    }

    @Test fun `it ends with the switch, with Bluetooth, and with another car`() {
        inThePassat().run { turn(false); assertFalse(quiet.value) }
        inThePassat().run { bluetoothOff(); assertFalse(quiet.value) }
        inThePassat().run { choose(Car(HEADPHONES, "Another")); assertFalse(quiet.value) }
    }

    @Test fun `the choices are still there after a restart`() {
        inThePassat().prefs.quietApps.value = setOf("a", "b")
        val prefs = start().prefs
        assertTrue(prefs.on.value)
        assertEquals(Car(PASSAT, "VW BT 1234"), prefs.car.value)
        assertEquals(setOf("a", "b"), prefs.quietApps.value)
        prefs.quietApps.value = emptySet()
        assertEquals("no app at all is a choice too", emptySet<String>(), start().prefs.quietApps.value)
    }
}
