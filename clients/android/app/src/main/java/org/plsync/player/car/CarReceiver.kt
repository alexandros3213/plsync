package org.plsync.player.car

import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.IntentCompat
import org.plsync.player.BuildConfig
import org.plsync.player.graph

/**
 * Hears when the phone connects to the car and when it leaves it, also while the app is closed: "connected" and
 * "disconnected" are two of the few broadcasts Android still delivers to closed apps.
 */
class CarReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val car = context.graph.car
        val address = IntentCompat.getParcelableExtra(intent, BluetoothDevice.EXTRA_DEVICE, BluetoothDevice::class.java)?.address
        when (intent.action) {
            BluetoothDevice.ACTION_ACL_CONNECTED -> address?.let(car::connected)
            BluetoothDevice.ACTION_ACL_DISCONNECTED -> address?.let(car::disconnected)
            BluetoothAdapter.ACTION_STATE_CHANGED ->
                if (intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, -1) == BluetoothAdapter.STATE_OFF) car.bluetoothOff()
            PRETEND -> if (BuildConfig.DEBUG) car.pretend(intent.getBooleanExtra("in_car", true))
        }
    }

    companion object {
        /**
         * Debug builds only, with the setting switched on:
         * `adb shell am broadcast -n org.plsync.player/.car.CarReceiver -a org.plsync.player.PRETEND_CAR --ez in_car true`
         */
        const val PRETEND = "org.plsync.player.PRETEND_CAR"

        /** Off in the manifest until the setting is on. Otherwise every pair of headphones would wake the app. */
        fun listen(context: Context, on: Boolean) = context.packageManager.setComponentEnabledSetting(
            ComponentName(context, CarReceiver::class.java),
            if (on) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DEFAULT,
            PackageManager.DONT_KILL_APP,
        )
    }
}
