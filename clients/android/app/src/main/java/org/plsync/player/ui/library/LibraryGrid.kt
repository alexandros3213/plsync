package org.plsync.player.ui.library

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.player.data.Load
import org.plsync.player.ui.LocalBottomSpace
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.CoverCard
import org.plsync.player.ui.components.CoverLine
import org.plsync.player.ui.components.CoverShape
import org.plsync.player.ui.components.ErrorPage
import org.plsync.player.ui.components.LoadingGrid
import org.plsync.player.ui.components.LoadingRows
import org.plsync.player.ui.components.PageMargin
import org.plsync.player.ui.components.SavedCopyNote
import org.plsync.player.ui.components.reachEdges

/** What a playlist, album or artist looks like in the library. */
class Shown(
    val id: String, val cover: String?, val name: String, val detail: String,
    val playing: Boolean = false, val onLongClick: (() -> Unit)? = null, val onClick: () -> Unit,
)

/**
 * A part of the library, as a grid of covers or as a list; the same for playlists, albums and artists.
 *
 * @param load tells how loading went; [things] is what it brought, sorted and ready to show (null: nothing yet)
 */
@Composable
fun LibraryGrid(
    load: Load<*>, things: List<Shown>?, onRetry: () -> Unit,
    sortRow: @Composable () -> Unit, empty: @Composable () -> Unit, round: Boolean = false,
) {
    val grid by LocalGraph.current.settings.grid.flow.collectAsStateWithLifecycle()
    val state = rememberLazyGridState()
    val navigator = LocalNavigator.current
    LaunchedEffect(navigator) { navigator.toTop.collect { state.animateScrollToItem(0) } }

    val margin = if (grid) PageMargin else 0.dp
    LazyVerticalGrid(
        columns = if (!grid) GridCells.Fixed(1) else GridCells.Adaptive(if (round) 96.dp else 130.dp),
        modifier = Modifier.fillMaxSize(),
        state = state,
        contentPadding = PaddingValues(start = margin, end = margin, bottom = LocalBottomSpace.current),
        horizontalArrangement = Arrangement.spacedBy(14.dp),
        verticalArrangement = Arrangement.spacedBy(if (grid) 16.dp else 0.dp),
    ) {
        fun line(key: String, content: @Composable () -> Unit) =
            item(key, { GridItemSpan(maxLineSpan) }, key) { Box(Modifier.reachEdges(margin)) { content() } }

        line("sort", sortRow)
        if (load.error != null && things != null) line("saved") { SavedCopyNote() }
        when {
            things == null -> line("wait") {
                if (load.error != null) ErrorPage(load.error, onRetry) else if (grid) LoadingGrid() else LoadingRows()
            }
            things.isEmpty() -> line("empty", empty)
            else -> items(things, key = { it.id }, contentType = { grid }) { thing ->
                Thing(thing, grid, if (round) CoverShape.Artist else null, Modifier.animateItem())
            }
        }
    }
}

@Composable
private fun Thing(thing: Shown, grid: Boolean, shape: Shape?, modifier: Modifier) {
    if (grid) {
        CoverCard(
            thing.cover, thing.name, thing.detail, thing.onClick, modifier,
            shape ?: CoverShape.Medium, thing.playing, thing.onLongClick,
        )
    } else {
        CoverLine(thing.cover, thing.name, thing.detail, thing.onClick, modifier, shape ?: CoverShape.Small, thing.playing, thing.onLongClick)
    }
}
