package org.plsync.player.ui.settings

import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.graphics.drawable.toBitmap
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.text.Collator
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.plsync.player.data.Setting
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.SearchField
import org.plsync.player.ui.components.SheetTitle
import org.plsync.player.ui.theme.Type

/** Which apps should be quiet? The ones picked before come first, then the messengers, then all others. */
@Composable
fun AppPicker(quietApps: Setting<Set<String>>, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val picked by quietApps.flow.collectAsStateWithLifecycle()
    val apps by produceState<List<InstalledApp>?>(null) { value = installedApps(context, first = quietApps.value) }
    var filter by remember { mutableStateOf("") }
    val shown = remember(apps, filter) { apps?.filter { it.name.contains(filter.trim(), ignoreCase = true) } }
    AppSheet(onDismiss, scrolls = false) {
        SheetTitle("Quiet apps in the car")
        SearchField(filter, { filter = it }, "Find an app", Modifier.padding(horizontal = 24.dp, vertical = 6.dp))
        if (shown == null) LoadingRows() else LazyColumn(Modifier.weight(1f, fill = false)) {
            items(shown, key = { it.id }) { app ->
                AppRow(app, on = app.id in picked) { on -> quietApps.value = if (on) picked + app.id else picked - app.id }
            }
        }
    }
}

@Composable
private fun AppRow(app: InstalledApp, on: Boolean, onChange: (Boolean) -> Unit) = Row(
    Modifier
        .fillMaxWidth()
        .toggleable(on, role = Role.Checkbox, onValueChange = onChange)
        .heightIn(min = 58.dp)
        .padding(horizontal = 24.dp, vertical = 8.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    val context = LocalContext.current
    val icon by produceState<ImageBitmap?>(null, app.id) { value = iconOf(context.packageManager, app.id) }
    Box(Modifier.size(40.dp)) { icon?.let { Image(it, null, Modifier.size(40.dp)) } }
    Spacer(Modifier.width(16.dp))
    Text(app.name, Modifier.weight(1f), style = Type.rowTitle, maxLines = 1, overflow = TextOverflow.Ellipsis)
    Spacer(Modifier.width(12.dp))
    ChoiceMark(on)
}

/** An app that can be opened, by the name under its icon. */
class InstalledApp(val id: String, val name: String)

private suspend fun installedApps(context: Context, first: Set<String>): List<InstalledApp> = withContext(Dispatchers.IO) {
    val packages = context.packageManager
    val inAlphabet = compareBy<Pair<ApplicationInfo, String>, String>(Collator.getInstance()) { it.second }
    packages.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
        .map { it.activityInfo.applicationInfo }
        .distinctBy { it.packageName }
        .filter { it.packageName != context.packageName }
        .map { it to it.loadLabel(packages).toString() }
        .sortedWith(compareBy<Pair<ApplicationInfo, String>>({ it.first.packageName !in first }, { !it.first.isMessenger() }).then(inAlphabet))
        .map { (app, name) -> InstalledApp(app.packageName, name) }
}

/** Not every messenger says that it is one. */
private fun ApplicationInfo.isMessenger() = category == ApplicationInfo.CATEGORY_SOCIAL || packageName in MESSENGERS

private val MESSENGERS = setOf(
    "com.instagram.android", "com.whatsapp", "com.whatsapp.w4b", "com.facebook.orca", "com.viber.voip", "org.telegram.messenger",
    "org.thoughtcrime.securesms", "com.snapchat.android", "com.discord", "com.microsoft.teams", "com.google.android.gm",
    "com.google.android.apps.messaging", "com.samsung.android.messaging",
)

/** The names of the apps that are installed; one that isn't there any more is left out. */
suspend fun namesOf(packages: PackageManager, ids: Set<String>): List<String> = withContext(Dispatchers.IO) {
    ids.mapNotNull { id ->
        try {
            packages.getApplicationLabel(packages.getApplicationInfo(id, 0)).toString()
        } catch (_: PackageManager.NameNotFoundException) {
            null
        }
    }.sorted()
}

private suspend fun iconOf(packages: PackageManager, id: String): ImageBitmap? = withContext(Dispatchers.IO) {
    try {
        packages.getApplicationIcon(id).toBitmap(120, 120).asImageBitmap()
    } catch (_: PackageManager.NameNotFoundException) {
        null
    }
}
