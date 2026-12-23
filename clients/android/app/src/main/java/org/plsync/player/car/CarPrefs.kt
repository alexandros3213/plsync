package org.plsync.player.car

import android.content.Context
import androidx.core.content.edit
import org.plsync.player.data.Setting

/** The car's radio, as the phone's Bluetooth knows it. */
data class Car(val address: String, val name: String)

/** What was chosen for the car in the settings. */
class CarPrefs(app: Context) {
    private val prefs = app.getSharedPreferences("plsync", Context.MODE_PRIVATE)

    /** Keep messages quiet in the car. */
    val on = Setting(prefs.getBoolean("car.on", false)) { prefs.edit { putBoolean("car.on", it) } }

    val car = Setting(savedCar()) {
        prefs.edit {
            putString("car.address", it?.address)
            putString("car.name", it?.name)
        }
    }

    /** The apps whose messages make no sound in the car. All others stay as loud as they were. */
    val quietApps = Setting(prefs.getStringSet("car.quiet_apps", null)?.toSet() ?: setOf(INSTAGRAM)) {
        prefs.edit { putStringSet("car.quiet_apps", it) }
    }

    private fun savedCar(): Car? {
        val address = prefs.getString("car.address", null) ?: return null
        return Car(address, prefs.getString("car.name", null) ?: address)
    }

    private companion object {
        const val INSTAGRAM = "com.instagram.android"
    }
}
