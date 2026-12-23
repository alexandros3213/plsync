package org.plsync.player.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.flow.MutableStateFlow
import org.plsync.player.AppGraph
import org.plsync.player.ui.player.MiniPlayerPlace
import org.plsync.player.ui.player.PlayerSheet
import org.plsync.player.ui.player.PlayerSheetState
import org.plsync.player.ui.player.rememberPlayerSheetState
import org.plsync.player.ui.song.LocalSongSheets
import org.plsync.player.ui.song.SongSheetHost
import org.plsync.player.ui.song.SongSheets
import org.plsync.player.ui.soulseek.StrikeDialog
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Palettes
import org.plsync.player.ui.theme.PlsyncTheme

/** The app's parts (library, player, settings, …) for every screen. */
val LocalGraph = staticCompositionLocalOf<AppGraph> { error("only inside AppShell") }

/** What the mini player and the tabs cover at the bottom of a page. Every list ends with this much room. */
val LocalBottomSpace = compositionLocalOf { 0.dp }

/**
 * The frame around every page: the tabs, the player above them, short messages, and the sheets about a song.
 * The pages themselves are listed in Pages.kt.
 */
@Composable
fun AppShell(graph: AppGraph, openPlayer: MutableStateFlow<Boolean>) {
    val palette by graph.settings.palette.flow.collectAsStateWithLifecycle()
    val navigator = rememberNavigator()
    val songSheets = remember { SongSheets() }
    val player = rememberPlayerSheetState()
    SideEffect { navigator.onOpen = player::close }
    OpenPlayerWhenAsked(player, openPlayer)

    PlsyncTheme(Palettes.byName(palette)) {
        CompositionLocalProvider(
            LocalGraph provides graph, LocalNavigator provides navigator, LocalSongSheets provides songSheets,
        ) {
            Frame(navigator, player)
            SongSheetHost(songSheets)
            StrikeDialog()
        }
    }
}

@Composable
private fun Frame(navigator: Navigator, player: PlayerSheetState) {
    val graph = LocalGraph.current
    val page = LocalPalette.current.page
    val gestureBar = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    // room for a side bar? Then the tabs go there and leave the height to the page.
    val wide = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.width.toDp() } >= 600.dp
    val side = if (wide) SideBarWidth else 0.dp
    val tabs = if (wide) gestureBar else TabBarHeight + gestureBar
    val now by graph.player.now.collectAsStateWithLifecycle()
    val mini = if (now == null) 0.dp else MiniPlayerPlace.HEIGHT + MiniPlayerPlace.GAP * 2

    Box(Modifier.fillMaxSize().background(page)) {
        CompositionLocalProvider(LocalBottomSpace provides tabs + mini + 8.dp) {
            Pages(navigator, Modifier.fillMaxSize().padding(start = side))
        }
        // the page dims away under the mini player instead of showing beside and below it
        if (now != null) BottomShade(tabs, Modifier.align(Alignment.BottomCenter))
        val away = Modifier.graphicsLayer { translationY = size.height * player.progress }
        if (wide) SideBar(navigator, Modifier.align(Alignment.CenterStart)) else TabBar(navigator, away.align(Alignment.BottomCenter))
        PlayerSheet(player, MiniPlayerPlace(start = side, bottom = tabs))
        MessageHost(graph.messages, Modifier.align(Alignment.BottomCenter).padding(start = side, bottom = if (player.isOpen) gestureBar + 8.dp else tabs + mini))
    }
}

/** Begins a little above the mini player and hides the page completely behind its lower half. */
@Composable
private fun BottomShade(tabs: Dp, modifier: Modifier) {
    val page = LocalPalette.current.page
    val below = tabs + MiniPlayerPlace.GAP + MiniPlayerPlace.HEIGHT / 2
    Box(
        modifier.fillMaxWidth().height(tabs + MiniPlayerPlace.GAP * 2 + MiniPlayerPlace.HEIGHT + 28.dp).drawBehind {
            val hidden = 1f - below.toPx() / size.height
            drawRect(Brush.verticalGradient(0f to page.copy(alpha = 0f), hidden to page, 1f to page))
        },
    )
}

/** The notification was tapped. */
@Composable
private fun OpenPlayerWhenAsked(player: PlayerSheetState, asked: MutableStateFlow<Boolean>) {
    LaunchedEffect(asked) {
        asked.collect {
            if (it) {
                asked.value = false
                player.open()
            }
        }
    }
}
