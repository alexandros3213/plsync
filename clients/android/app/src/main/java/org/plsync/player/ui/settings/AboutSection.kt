package org.plsync.player.ui.settings

import androidx.compose.runtime.Composable
import org.plsync.player.BuildConfig
import org.plsync.player.ui.components.PartHeader

@Composable
fun AboutSection() {
    PartHeader("About")
    SettingRow("plsync ${BuildConfig.VERSION_NAME}", "A player for the music on your own server, and for the songs plsync finds for you.")
    SettingRow("Free software", "You may use, change and share it under the GNU General Public License, version 3 or later.")
    SettingRow(
        "Letters and icons",
        "Commissioner, by the Commissioner Project Authors, and Silkscreen, by the Silkscreen Project Authors: " +
            "SIL Open Font License 1.1. Material Symbols, by Google: Apache License 2.0.",
    )
}
