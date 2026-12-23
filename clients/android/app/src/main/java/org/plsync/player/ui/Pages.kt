package org.plsync.player.ui

import androidx.compose.animation.AnimatedContentTransitionScope
import androidx.compose.animation.ContentTransform
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.navigation3.runtime.NavEntry
import androidx.navigation3.runtime.NavKey
import androidx.navigation3.runtime.entryProvider
import androidx.navigation3.runtime.rememberDecoratedNavEntries
import androidx.navigation3.runtime.rememberSaveableStateHolderNavEntryDecorator
import androidx.navigation3.scene.Scene
import androidx.navigation3.ui.NavDisplay
import org.plsync.player.ui.artist.ArtistScreen
import org.plsync.player.ui.home.HomeScreen
import org.plsync.player.ui.library.LibraryScreen
import org.plsync.player.ui.search.SearchScreen
import org.plsync.player.ui.settings.SettingsScreen
import org.plsync.player.ui.songs.AlbumScreen
import org.plsync.player.ui.songs.LovedScreen
import org.plsync.player.ui.songs.PlaylistScreen
import org.plsync.player.ui.soulseek.SoulseekScreen

/** Which screen belongs to which route. */
private fun pages(tab: Tab): (NavKey) -> NavEntry<NavKey> = entryProvider {
    // the same page can be open in two tabs, each with its own place in the list
    fun id(key: NavKey): Any = "$tab $key"
    entry<HomeRoute>(::id) { HomeScreen() }
    entry<LibraryRoute>(::id) { LibraryScreen() }
    entry<SearchRoute>(::id) { SearchScreen() }
    entry<SoulseekRoute>(::id) { SoulseekScreen() }
    entry<SettingsRoute>(::id) { SettingsScreen() }
    entry<LovedRoute>(::id) { LovedScreen() }
    entry<PlaylistRoute>(::id) { PlaylistScreen(it) }
    entry<AlbumRoute>(::id) { AlbumScreen(it) }
    entry<ArtistRoute>(::id) { ArtistScreen(it) }
}

/** Shows the page on top of the open tab, and moves between pages. */
@Composable
fun Pages(navigator: Navigator, modifier: Modifier = Modifier) {
    val entries = Tab.entries.associateWith { tab ->
        rememberDecoratedNavEntries(
            navigator.pile(tab), listOf(rememberSaveableStateHolderNavEntryDecorator()), remember(tab) { pages(tab) },
        )
    }
    val home = entries.getValue(Tab.HOME)
    NavDisplay(
        entries = if (navigator.tab == Tab.HOME) home else home + entries.getValue(navigator.tab),
        modifier = modifier,
        transitionSpec = { move(navigator.lastMove) },
        popTransitionSpec = { move(navigator.lastMove) },
        predictivePopTransitionSpec = {
            fadeIn(tween(220), 0.6f) togetherWith (scaleOut(tween(260), 0.9f) + slideOutHorizontally(tween(260)) { it / 6 } + fadeOut(tween(200, 60)))
        },
        onBack = navigator::back,
    )
}

private val Settle = CubicBezierEasing(0.05f, 0.7f, 0.1f, 1f)

private fun AnimatedContentTransitionScope<Scene<NavKey>>.move(how: Navigator.Move): ContentTransform = when (how) {
    // a new page comes from the right and lies on top; going back, it leaves the same way
    Navigator.Move.OPEN -> (slideInHorizontally(tween(320, easing = Settle)) { it / 7 } + fadeIn(tween(180))) togetherWith fadeOut(tween(160))
    Navigator.Move.BACK -> fadeIn(tween(200)) togetherWith (slideOutHorizontally(tween(240, easing = Settle)) { it / 7 } + fadeOut(tween(140)))
    Navigator.Move.TAB -> fadeIn(tween(160)) togetherWith fadeOut(tween(90))
}
