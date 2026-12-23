package org.plsync.player.ui.soulseek

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.StatsInfo
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.SettingsRoute
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.Mood
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.Placeholder
import org.plsync.player.ui.components.SavedCopyNote
import org.plsync.player.ui.components.TabHeader
import org.plsync.player.ui.components.clearStatusBar

/** What you take from Soulseek and what you give back, and what C-90 thinks of it. */
@Composable
fun SoulseekScreen() {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val client by graph.session.client.collectAsStateWithLifecycle()
    val stats by graph.stats.state.collectAsStateWithLifecycle()
    val scroll = rememberScrollState()
    LaunchedEffect(client) { graph.stats.refresh() }
    LaunchedEffect(navigator) { navigator.toTop.collect { scroll.animateScrollTo(0) } }
    val openSettings = { navigator.open(SettingsRoute) }

    Column(Modifier.fillMaxSize().clearStatusBar().verticalScroll(scroll).padding(bottom = LocalBottomSpace.current)) {
        TabHeader("Soulseek") { IconButton(AppIcons.Settings, "Settings", openSettings) }
        val numbers = stats.data
        val error = stats.error
        when {
            client?.hasPlsync() == false -> EmptyPage(
                "Do you give as much as you take?", "Connect plsync in the settings to see how much you get from Soulseek and how much you share.",
                mood = Mood.EXPLAIN, action = "Open settings", onAction = openSettings,
            )
            numbers != null -> {
                if (error != null) SavedCopyNote()
                Numbers(numbers)
            }
            error != null -> ErrorPage(error, graph.stats::refresh)
            else -> LoadingNumbers()
        }
    }
}

/** One column on a phone, two where there is room for them. */
@Composable
private fun Numbers(stats: StatsInfo) = BoxWithConstraints(Modifier.padding(top = 8.dp)) {
    if (maxWidth < 600.dp) {
        Column {
            GiveAndTake(stats)
            C90Says(stats)
            MostShared(stats.topShared)
        }
    } else {
        Row {
            GiveAndTake(stats, Modifier.weight(1f))
            Column(Modifier.weight(1f)) {
                C90Says(stats)
                MostShared(stats.topShared)
            }
        }
    }
}

@Composable
private fun LoadingNumbers() = Column(Modifier.padding(top = 8.dp).clearAndSetSemantics { contentDescription = "Loading" }) {
    Placeholder(Modifier.padding(horizontal = PageMargin).fillMaxWidth().aspectRatio(CASSETTE_SHAPE), RoundedCornerShape(16.dp))
    Row(Modifier.fillMaxWidth().padding(vertical = 16.dp), Arrangement.SpaceEvenly) {
        repeat(2) { Placeholder(Modifier.size(90.dp, 34.dp)) }
    }
    Spacer(Modifier.height(20.dp))
    LoadingRows(count = 3)
}
