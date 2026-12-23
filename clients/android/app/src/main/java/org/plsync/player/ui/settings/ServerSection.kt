package org.plsync.player.ui.settings

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.autofill.ContentType
import androidx.compose.ui.platform.LocalAutofillManager
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentType
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.Login
import org.plsync.core.SavedLogin
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.components.InputField
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.StrongButton
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Where the music comes from: a summary once it works, and the form to get there or to change it. */
@Composable
fun ServerSection() {
    val client = LocalGraph.current.session.client.collectAsStateWithLifecycle().value ?: return
    val saved = remember(client) { if (client.isDemo()) null else client.savedLogin() }
    var changing by rememberSaveable { mutableStateOf(false) }
    PartHeader("Your server")
    when {
        saved == null -> {
            SettingNote("You are in the demo library. Connect your own Navidrome to hear your music.")
            ServerForm(null, onClose = { changing = false })
        }
        changing -> ServerForm(saved, onClose = { changing = false })
        else -> ServerSummary(saved, onChange = { changing = true })
    }
}

@Composable
private fun ServerSummary(saved: SavedLogin, onChange: () -> Unit) {
    SettingRow("Navidrome", "${saved.navidromeUrl.short()}\nSigned in as ${saved.user}")
    SettingRow("plsync", saved.plsyncUrl?.let { "On, at ${it.short()}" } ?: "Off. $WHAT_PLSYNC_DOES")
    QuietButton("Change", onChange, Modifier.padding(horizontal = PageMargin, vertical = 8.dp))
}

private const val WHAT_PLSYNC_DOES = "With it you can keep songs, swap wrong ones and see how much you share."

/** The address as people say it. An unencrypted one keeps its "http://", so that it can be seen. */
private fun String.short() = removePrefix("https://").removeSuffix("/")

/** @param saved the sign-in that works now; null in the demo library */
@Composable
private fun ServerForm(saved: SavedLogin?, onClose: () -> Unit) {
    val signIn = LocalGraph.current.signIn
    val autofill = LocalAutofillManager.current
    val busy by signIn.busy.collectAsStateWithLifecycle()
    val error by signIn.error.collectAsStateWithLifecycle()
    var address by rememberSaveable { mutableStateOf(saved?.navidromeUrl.orEmpty()) }
    var user by rememberSaveable { mutableStateOf(saved?.user.orEmpty()) }
    var password by rememberSaveable { mutableStateOf("") }
    var plsyncAddress by rememberSaveable { mutableStateOf(saved?.plsyncUrl.orEmpty()) }
    var plsyncToken by rememberSaveable { mutableStateOf("") }
    DisposableEffect(signIn) { onDispose(signIn::clearError) }

    // The same server and user, and no password: the sign-in stays and only plsync changes.
    val onlyPlsync = saved != null && password.isEmpty() && address.trim() == saved.navidromeUrl && user.trim() == saved.user
    val ready = !busy && address.isNotBlank() && user.isNotBlank() && (password.isNotEmpty() || onlyPlsync)
    fun connect() {
        val plsync = plsyncAddress.trim().ifEmpty { null }
        // the field starts empty, so an empty one means "the token I gave you before"
        val token = plsyncToken.trim().ifEmpty { saved?.plsyncToken.takeIf { plsync != null } }
        val done = {
            autofill?.commit() // now the password manager may offer to save it
            onClose()
        }
        if (onlyPlsync) signIn.setPlsync(plsync, token, done)
        else signIn.connect(Login(address.trim(), user.trim(), password, plsync, token), done)
    }

    Column(Modifier.padding(horizontal = PageMargin, vertical = 6.dp), Arrangement.spacedBy(10.dp)) {
        FormField(address, { address = it }, "Navidrome address", "https://music.example.org", KeyboardType.Uri)
        FormField(user, { user = it }, "User", contentType = ContentType.Username)
        FormField(password, { password = it }, "Password", keyboard = KeyboardType.Password, contentType = ContentType.Password)
        Hint(if (saved == null) "Your password isn't saved." else "Your password isn't saved. Leave it empty if you only change plsync.")
        Spacer(Modifier.height(6.dp))
        FormField(plsyncAddress, { plsyncAddress = it }, "plsync address (optional)", "https://plsync.example.org", KeyboardType.Uri)
        FormField(
            plsyncToken, { plsyncToken = it }, "plsync app token", keyboard = KeyboardType.Password,
            hint = if (saved?.plsyncToken == null) "pls_" else "Empty: the one you have now", onDone = { if (ready) connect() },
        )
        Hint("$WHAT_PLSYNC_DOES You get a token on plsync's own page, under Settings and then Apps.")
        error?.let {
            Text(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }, style = Type.body, color = LocalPalette.current.bad)
        }
        Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(10.dp)) {
            StrongButton(if (busy) "Connecting…" else if (onlyPlsync) "Save" else "Connect", ::connect, enabled = ready)
            if (saved != null) QuietButton("Cancel", onClose, enabled = !busy)
        }
    }
    if (saved != null) SettingRow(
        "Use the demo library", "This signs you out of your server.",
        Modifier.clickable(!busy, role = Role.Button) { signIn.useDemo(onClose) },
    )
}

@Composable
private fun Hint(text: String) = Text(text, style = Type.small, color = LocalPalette.current.muted)

/** @param onDone what the last field's key on the keyboard does; the others go to the next field */
@Composable
private fun FormField(
    text: String, onChange: (String) -> Unit, label: String, hint: String? = null,
    keyboard: KeyboardType = KeyboardType.Text, contentType: ContentType? = null, onDone: (() -> Unit)? = null,
) = InputField(
    text, onChange, label,
    Modifier.fillMaxWidth().semantics { if (contentType != null) this.contentType = contentType },
    hint = hint,
    keyboard = KeyboardOptions(KeyboardCapitalization.None, autoCorrectEnabled = false, keyboard, if (onDone == null) ImeAction.Next else ImeAction.Done),
    actions = KeyboardActions(onDone = onDone?.let { { it() } }),
    transformation = if (keyboard == KeyboardType.Password) PasswordVisualTransformation() else VisualTransformation.None,
)
