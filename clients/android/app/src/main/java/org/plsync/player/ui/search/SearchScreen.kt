package org.plsync.player.ui.search

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.SettingsRoute
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.EmptyPage
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.PartHeader
import org.plsync.player.ui.components.SearchField
import org.plsync.player.ui.components.TabHeader
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** Finds songs, artists, albums and playlists in your library. */
@Composable
fun SearchScreen() {
    val graph = LocalGraph.current
    val navigator = LocalNavigator.current
    val text by graph.search.text.collectAsStateWithLifecycle()
    LaunchedEffect(graph) { graph.library.playlists.need() }

    Column(Modifier.fillMaxSize().imePadding()) {
        TabHeader("Search") { IconButton(AppIcons.Settings, "Settings", { navigator.open(SettingsRoute) }) }
        SearchField(
            text, graph.search::type, "Songs, artists, albums", Modifier.padding(horizontal = PageMargin).padding(top = 6.dp, bottom = 4.dp),
        )
        if (text.isBlank()) RecentSearches() else SearchResults(text.trim())
    }
}

@Composable
private fun RecentSearches() {
    val graph = LocalGraph.current
    val recent by graph.settings.searches.flow.collectAsStateWithLifecycle()
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = LocalBottomSpace.current)) {
        if (recent.isEmpty()) {
            item { EmptyPage("What do you want to hear?", "Type part of a title, an artist, an album or a playlist.") }
        } else {
            item { PartHeader("Recent", action = "Clear", onAction = { graph.settings.searches.value = emptyList() }) }
            items(recent, key = { it }) { words ->
                RecentSearch(words, { graph.search.type(words) }, { graph.search.forget(words) }, Modifier.animateItem())
            }
        }
    }
}

@Composable
private fun RecentSearch(words: String, onClick: () -> Unit, onForget: () -> Unit, modifier: Modifier) = Row(
    modifier.fillMaxWidth().clickable(onClick = onClick).heightIn(min = 52.dp).padding(start = PageMargin, end = 4.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    val muted = LocalPalette.current.muted
    Icon(AppIcons.History, null, Modifier.size(22.dp), muted)
    Spacer(Modifier.width(14.dp))
    Text(words, Modifier.weight(1f), style = Type.rowTitle, maxLines = 1, overflow = TextOverflow.Ellipsis)
    IconButton(AppIcons.Close, "Forget $words", onForget, tint = muted, size = 20.dp)
}
