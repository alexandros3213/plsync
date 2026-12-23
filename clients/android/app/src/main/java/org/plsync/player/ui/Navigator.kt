package org.plsync.player.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.Stable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.navigation3.runtime.NavKey
import androidx.navigation3.runtime.rememberNavBackStack
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow

val LocalNavigator = staticCompositionLocalOf<Navigator> { error("only inside AppShell") }

/**
 * Goes from page to page: `LocalNavigator.current.open(playlist.route)`.
 *
 * Every tab has its own pile of pages. Home's pile lies under all others, so "back" always ends at Home and
 * then leaves the app, as on the rest of Android.
 */
@Stable
class Navigator(private val piles: Map<Tab, MutableList<NavKey>>, private val current: MutableState<Tab>) {
    /** How the page on screen got there; decides how it moves in. */
    enum class Move { OPEN, BACK, TAB }

    val tab: Tab get() = current.value
    var lastMove = Move.TAB
        private set

    /** Called before a page opens: the player closes itself, because the page would open behind it. */
    var onOpen: () -> Unit = {}

    private val _toTop = MutableSharedFlow<Tab>(extraBufferCapacity = 1)

    /** The tab that is already open was tapped: its list scrolls to the top. */
    val toTop: SharedFlow<Tab> = _toTop.asSharedFlow()

    fun open(page: NavKey) {
        onOpen()
        val pile = piles.getValue(tab)
        if (pile.last() == page) return
        lastMove = Move.OPEN
        pile += page
    }

    fun back() {
        val pile = piles.getValue(tab)
        if (pile.size > 1) {
            lastMove = Move.BACK
            pile.removeAt(pile.lastIndex)
        } else if (tab != Tab.HOME) {
            lastMove = Move.TAB
            current.value = Tab.HOME
        }
    }

    fun select(tab: Tab) {
        val pile = piles.getValue(tab)
        if (tab != this.tab) {
            lastMove = Move.TAB
            current.value = tab
        } else if (pile.size > 1) {
            lastMove = Move.BACK
            while (pile.size > 1) pile.removeAt(pile.lastIndex)
        } else {
            _toTop.tryEmit(tab)
        }
    }

    internal fun pile(tab: Tab): List<NavKey> = piles.getValue(tab)
}

/** Survives turning the phone, and Android closing the app in the background. */
@Composable
fun rememberNavigator(): Navigator {
    val tab = rememberSaveable { mutableStateOf(Tab.HOME) }
    val piles = Tab.entries.associateWith { rememberNavBackStack(it.root) }
    return remember { Navigator(piles, tab) }
}
