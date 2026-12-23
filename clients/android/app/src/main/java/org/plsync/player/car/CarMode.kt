package org.plsync.player.car

import android.Manifest.permission.BLUETOOTH_CONNECT
import android.annotation.SuppressLint
import android.app.Application
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothClass
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.content.Context
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

/**
 * Are we in the car? Yes, for as long as the phone is connected to the Bluetooth device chosen in the settings.
 *
 * [CarReceiver] hears when that begins and when it ends. But the app can also be started in the middle of a drive,
 * so it asks once itself, see [check].
 */
@SuppressLint("MissingPermission") // asked for in the settings, and looked up here every time: see mayUseBluetooth
class CarMode(private val app: Application, scope: CoroutineScope) {
    val prefs = CarPrefs(app)

    private val _inCar = MutableStateFlow(false)
    val inCar: StateFlow<Boolean> = _inCar.asStateFlow()

    /** We are in the car and it should be quiet there. [MessageMuter] works for as long as this is true. */
    val quiet: StateFlow<Boolean> =
        combine(prefs.on.flow, inCar) { on, inCar -> on && inCar }.stateIn(scope, SharingStarted.Eagerly, false)

    private val bluetooth: BluetoothAdapter? get() = app.getSystemService(BluetoothManager::class.java)?.adapter

    init {
        if (prefs.on.value) check()
        scope.launch {
            quiet.collectLatest { quiet ->
                if (!quiet) return@collectLatest
                MessageMuter.start(app)
                // when Bluetooth is switched off, not every phone also says that the car is gone
                val switchedOff = CarReceiver()
                val filter = IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED)
                ContextCompat.registerReceiver(app, switchedOff, filter, ContextCompat.RECEIVER_EXPORTED)
                try {
                    awaitCancellation()
                } finally {
                    app.unregisterReceiver(switchedOff)
                }
            }
        }
    }

    fun turn(on: Boolean) {
        prefs.on.value = on
        CarReceiver.listen(app, on)
        if (on) check()
    }

    fun choose(car: Car) {
        prefs.car.value = car
        _inCar.value = false
        check()
    }

    fun connected(address: String) {
        if (address == prefs.car.value?.address) _inCar.value = true
    }

    fun disconnected(address: String) {
        if (address == prefs.car.value?.address) _inCar.value = false
    }

    fun bluetoothOff() {
        _inCar.value = false
    }

    /** For tests without a car, see [CarReceiver.PRETEND]. */
    fun pretend(inCar: Boolean) {
        _inCar.value = inCar
    }

    /** Asks Bluetooth if the car is connected, for when nobody was listening as that happened. */
    fun check() {
        // the permission for the muter may have come after we got into the car
        if (quiet.value) MessageMuter.start(app)
        val car = prefs.car.value ?: return
        val bluetooth = bluetooth ?: return
        if (!app.mayUseBluetooth() || !bluetooth.isEnabled) return
        val answer = object : BluetoothProfile.ServiceListener {
            override fun onServiceConnected(profile: Int, proxy: BluetoothProfile) {
                proxy.connectedDevices.forEach { connected(it.address) }
                bluetooth.closeProfileProxy(profile, proxy)
            }

            override fun onServiceDisconnected(profile: Int) = Unit
        }
        // a car can be connected for calls, for music, or for both
        for (profile in listOf(BluetoothProfile.HEADSET, BluetoothProfile.A2DP)) bluetooth.getProfileProxy(app, answer, profile)
    }

    /** Everything the phone is paired with, cars first. Empty while Bluetooth is off. */
    fun pairedDevices(): List<Car> {
        if (!app.mayUseBluetooth()) return emptyList()
        return bluetooth?.bondedDevices.orEmpty()
            .sortedWith(compareBy({ it.bluetoothClass?.deviceClass !in CAR_KINDS }, { it.shownName.lowercase() }))
            .map { Car(it.address, it.shownName) }
    }

    /** The name from Android's Bluetooth settings, where it can be changed. */
    private val BluetoothDevice.shownName: String
        get() = (if (Build.VERSION.SDK_INT >= 30) alias else null) ?: name ?: address

    private companion object {
        val CAR_KINDS = setOf(BluetoothClass.Device.AUDIO_VIDEO_CAR_AUDIO, BluetoothClass.Device.AUDIO_VIDEO_HANDSFREE)
    }
}

/** Android 12 and later ask before an app may see Bluetooth devices. */
fun Context.mayUseBluetooth(): Boolean =
    Build.VERSION.SDK_INT < 31 || checkSelfPermission(BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED
