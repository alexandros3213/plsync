package org.plsync.player.ui.settings

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import org.plsync.player.car.CarMode
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.SheetAction
import org.plsync.player.ui.components.SheetTitle
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Which of the phone's Bluetooth devices is the car? */
@Composable
fun CarPicker(car: CarMode, onDismiss: () -> Unit) {
    val context = LocalContext.current
    var devices by remember { mutableStateOf(car.pairedDevices()) }
    LifecycleResumeEffect(car) {
        devices = car.pairedDevices()
        onPauseOrDispose {}
    }
    AppSheet(onDismiss) { close ->
        SheetTitle("Which one is your car?")
        for (device in devices) {
            val on = device.address == car.prefs.car.value?.address
            Row(
                Modifier
                    .fillMaxWidth()
                    .selectable(on, role = Role.RadioButton) { car.choose(device); close() }
                    .heightIn(min = 52.dp)
                    .padding(horizontal = 24.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(device.name, Modifier.weight(1f), style = Type.rowTitle, maxLines = 1, overflow = TextOverflow.Ellipsis)
                ChoiceMark(on)
            }
        }
        if (devices.isEmpty()) Text(
            "No devices here. Switch Bluetooth on, and pair the phone with your car if you haven't yet.",
            Modifier.padding(horizontal = 24.dp, vertical = 8.dp), style = Type.body, color = LocalPalette.current.muted,
        )
        SheetAction(AppIcons.Bluetooth, "Open Bluetooth settings", { context.startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS)) })
    }
}
