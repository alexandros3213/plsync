package org.plsync.player.ui.settings

import android.Manifest.permission.BLUETOOTH_CONNECT
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.car.Car
import org.plsync.player.car.CarMode
import org.plsync.player.car.MessageMuter
import org.plsync.player.car.mayUseBluetooth
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Quiet messages in the car: the switch, what it still needs, which car, and which apps. */
@Composable
fun CarSection() {
    val car = LocalGraph.current.car
    val context = LocalContext.current
    val on by car.prefs.on.flow.collectAsStateWithLifecycle()
    var mayUseBluetooth by remember { mutableStateOf(context.mayUseBluetooth()) }
    var mayMute by remember { mutableStateOf(MessageMuter.isAllowed(context)) }
    // both can be given and taken away in Android's settings, so look again after a visit there
    LifecycleResumeEffect(car) {
        mayUseBluetooth = context.mayUseBluetooth()
        mayMute = MessageMuter.isAllowed(context)
        if (on) car.check()
        onPauseOrDispose {}
    }
    var refused by rememberSaveable { mutableStateOf(false) }
    val askForBluetooth = rememberLauncherForActivityResult(RequestPermission()) { allowed ->
        mayUseBluetooth = allowed
        refused = !allowed
        if (allowed) car.check()
    }

    PartHeader("In the car")
    SwitchRow(
        "Quiet messages in the car",
        "Messages from the apps you pick make no sound there. They still show up in your notifications, and calls always ring.",
        on,
    ) {
        car.turn(it)
        if (it && !mayUseBluetooth) askForBluetooth.launch(BLUETOOTH_CONNECT)
    }
    if (!on) return
    if (!mayUseBluetooth) BluetoothCard(refused) { askForBluetooth.launch(BLUETOOTH_CONNECT) }
    if (!mayMute) NotificationsCard()
    if (mayUseBluetooth && mayMute) CarState(car)
    CarAndApps(car, mayUseBluetooth)
    SettingNote(
        "In the car, plsync looks at which app a notification comes from and whether it is a call. " +
            "It never looks at the text, and nothing leaves your phone.",
    )
}

/** Which car and which apps; each line opens a list to pick from. */
@Composable
private fun CarAndApps(car: CarMode, mayUseBluetooth: Boolean) {
    val chosen by car.prefs.car.flow.collectAsStateWithLifecycle()
    val apps by car.prefs.quietApps.flow.collectAsStateWithLifecycle()
    var pickCar by rememberSaveable { mutableStateOf(false) }
    var pickApps by rememberSaveable { mutableStateOf(false) }
    if (mayUseBluetooth) PickRow("Your car", chosen?.name ?: "Not picked yet") { pickCar = true }
    PickRow("Quiet apps", appNames(apps)) { pickApps = true }
    if (pickCar) CarPicker(car) { pickCar = false }
    if (pickApps) AppPicker(car.prefs.quietApps) { pickApps = false }
}

@Composable
private fun PickRow(title: String, detail: String, onClick: () -> Unit) =
    SettingRow(title, detail, Modifier.clickable(role = Role.Button, onClickLabel = "Pick", onClick = onClick)) {
        Icon(AppIcons.ChevronRight, null, Modifier.size(24.dp), LocalPalette.current.muted)
    }

/** "Instagram, WhatsApp and 3 more" */
@Composable
private fun appNames(ids: Set<String>): String {
    val packages = LocalContext.current.packageManager
    val names by produceState(emptyList(), ids) { value = namesOf(packages, ids) }
    return when {
        names.isEmpty() -> "None yet"
        names.size <= 4 -> names.joinToString()
        else -> names.take(3).joinToString() + " and ${names.size - 3} more"
    }
}

/** Does it work right now? The accent colour means yes, as everywhere in the app. */
@Composable
private fun CarState(car: CarMode) {
    val palette = LocalPalette.current
    val chosen by car.prefs.car.flow.collectAsStateWithLifecycle()
    val inCar by car.inCar.collectAsStateWithLifecycle()
    Row(Modifier.fillMaxWidth().padding(horizontal = PageMargin, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(AppIcons.Car, null, Modifier.size(24.dp), if (inCar) palette.accent else palette.muted)
        Spacer(Modifier.width(12.dp))
        Text(stateOf(chosen, inCar), style = Type.chip, color = if (inCar) palette.accent else palette.muted)
    }
}

private fun stateOf(car: Car?, inCar: Boolean): String = when {
    inCar -> "In the car now"
    car == null -> "Pick your car to get started"
    else -> "Waits for “${car.name}”"
}

@Composable
private fun BluetoothCard(refused: Boolean, onAsk: () -> Unit) {
    val context = LocalContext.current
    SettingCard(
        "Bluetooth",
        "Lets plsync notice when the phone connects to your car. Android calls it “Nearby devices”." +
            if (refused) " If it doesn't ask you any more, you can allow it in the app info under Permissions." else "",
    ) {
        StrongButton("Allow Bluetooth", onAsk, Modifier.fillMaxWidth())
        if (refused) QuietButton("Open app info", { context.openAppInfo() }, Modifier.fillMaxWidth(), background = LocalPalette.current.bar)
    }
}

/** Android gives this permission only in its own settings. For an app from a file, Android 13 and later want one more step. */
@Composable
private fun NotificationsCard() {
    val context = LocalContext.current
    val fromFile = Build.VERSION.SDK_INT >= 33
    SettingCard(
        "Access to notifications",
        "Lets plsync keep the apps you pick quiet. Switch it on for “plsync: quiet in the car”." +
            if (fromFile) {
                "\n\nIf Android calls the setting restricted, open the app info, tap the three dots at the top, " +
                    "choose “Allow restricted settings” and come back here."
            } else {
                ""
            },
    ) {
        StrongButton("Open the setting", { context.openNotificationAccess() }, Modifier.fillMaxWidth())
        if (fromFile) QuietButton("Open app info", { context.openAppInfo() }, Modifier.fillMaxWidth(), background = LocalPalette.current.bar)
    }
}

private fun Context.openAppInfo() =
    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))

/** Straight to our own switch (Android 11 and later), or else to the list of all apps. */
private fun Context.openNotificationAccess() {
    val all = Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
    if (Build.VERSION.SDK_INT < 30) return startActivity(all)
    val ours = Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
        .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME, MessageMuter.name(this).flattenToString())
    try {
        startActivity(ours)
    } catch (_: ActivityNotFoundException) {
        startActivity(all)
    }
}
