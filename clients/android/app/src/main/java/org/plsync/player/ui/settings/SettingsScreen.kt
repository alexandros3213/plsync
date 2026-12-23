package org.plsync.player.ui.settings

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.PageBar
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PixelTitle

/** One page for everything that can be set. Each part has its own file. */
@Composable
fun SettingsScreen() {
    val navigator = LocalNavigator.current
    val scroll = rememberScrollState()
    val titleHeight = with(LocalDensity.current) { 48.dp.roundToPx() }
    val titleIsAway by remember { derivedStateOf { scroll.value > titleHeight } }
    Box(Modifier.fillMaxSize()) {
        Column(
            Modifier.fillMaxSize().imePadding().verticalScroll(scroll).padding(bottom = LocalBottomSpace.current),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(Modifier.windowInsetsTopHeight(WindowInsets.safeDrawing))
            Column(Modifier.padding(top = 56.dp).widthIn(max = 640.dp).fillMaxWidth()) {
                PixelTitle("Settings", Modifier.padding(horizontal = PageMargin, vertical = 6.dp))
                ServerSection()
                SoundSection()
                CarSection()
                LookSection()
                AboutSection()
            }
        }
        PageBar("Settings", navigator::back, solid = titleIsAway)
    }
}
