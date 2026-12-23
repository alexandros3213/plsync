package org.plsync.player.ui.player

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.Stable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.plsync.core.Track
import org.plsync.player.data.Setting
import org.plsync.player.playback.NowPlaying
import org.plsync.player.playback.PlaySource
import org.plsync.player.ui.ArtistRoute
import org.plsync.player.ui.LocalGraph
import org.plsync.player.ui.LocalNavigator
import org.plsync.player.ui.components.AppIcons
import org.plsync.player.ui.components.GlidingText
import org.plsync.player.ui.components.IconButton
import org.plsync.player.ui.components.QualityBadge
import org.plsync.player.ui.components.QuietButton
import org.plsync.player.ui.components.Veil
import org.plsync.player.ui.components.clock
import org.plsync.player.ui.route
import org.plsync.player.ui.song.LocalSongSheets
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** What the open player shows. */
enum class Pane { COVER, LYRICS, QUEUE }

/** Lyrics stay open from song to song, and are remembered. The queue is only a look at what comes. */
@Stable
class PlayerPanes(
    private val lyrics: Setting<Boolean>, private val lyricsOn: State<Boolean>, queueOn: MutableState<Boolean>, private val wide: Boolean,
) {
    private var queue by queueOn

    val shown: Pane get() = if (queue) Pane.QUEUE else if (lyricsOn.value) Pane.LYRICS else Pane.COVER

    /** On a wide screen the cover has its own half and never has to make room. */
    val coverIsSmall: Boolean get() = !wide && shown != Pane.COVER

    fun show(pane: Pane) {
        queue = pane == Pane.QUEUE
        if (pane != Pane.QUEUE) lyrics.value = pane == Pane.LYRICS
    }

    /** From the queue back to what was there before it. */
    fun closeQueue() {
        queue = false
    }
}

@Composable
fun rememberPlayerPanes(): PlayerPanes {
    val setting = LocalGraph.current.settings.showLyrics
    val lyricsOn = setting.flow.collectAsStateWithLifecycle()
    val queueOn = rememberSaveable { mutableStateOf(false) }
    val wide = isWide()
    return remember(setting, wide) { PlayerPanes(setting, lyricsOn, queueOn, wide) }
}

/** Lying phones and tablets: the cover on the left, everything else on the right. */
@Composable
private fun isWide(): Boolean = LocalWindowInfo.current.containerSize.let { it.width > it.height }

/** The player as a whole screen. It leaves room for the cover, which [PlayerSheet] draws. */
@Composable
fun FullPlayer(
    now: NowPlaying, panes: PlayerPanes, covers: CoverPlaces, swipe: SkipSwipe, onClose: () -> Unit, modifier: Modifier = Modifier,
) = CompositionLocalProvider(LocalContentColor provides Color.White) {
    val position = rememberPlayPosition(LocalGraph.current.player)
    // lyrics are large and partly faded: a light cover needs to step back a little behind them
    val dim by animateFloatAsState(if (panes.shown == Pane.LYRICS) 0.25f else 0f, tween(300), label = "dim")
    Box(with(covers) { modifier.fillMaxSize().drawBehind { drawRect(Color.Black, alpha = dim) }.coverPage().safeDrawingPadding() }) {
        if (isWide()) {
            Row(Modifier.fillMaxSize().padding(start = 24.dp, end = 24.dp, bottom = 12.dp)) {
                // as wide as it is high, but never more than half, on a nearly square screen
                val half = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.width.toDp() } / 2
                LargeCoverRoom(covers, swipe, Modifier.widthIn(max = half).fillMaxHeight().padding(vertical = 20.dp))
                Spacer(Modifier.width(24.dp))
                Panes(panes, Modifier.weight(1f).fillMaxHeight()) { pane ->
                    if (pane == Pane.COVER) SongPane(now, panes, position, onClose, Modifier.fillMaxSize())
                    else SidePane(pane, now, panes, position, covers, Modifier.fillMaxSize(), withCover = false)
                }
            }
        } else {
            Panes(panes, Modifier.fillMaxSize()) { pane ->
                if (pane == Pane.COVER) {
                    SongPane(now, panes, position, onClose, Modifier.fillMaxSize().padding(horizontal = 24.dp)) {
                        LargeCoverRoom(covers, swipe, Modifier.fillMaxWidth())
                    }
                } else {
                    SidePane(pane, now, panes, position, covers, Modifier.fillMaxSize(), withCover = true)
                }
            }
        }
    }
}

@Composable
private fun Panes(panes: PlayerPanes, modifier: Modifier, content: @Composable (Pane) -> Unit) = AnimatedContent(
    panes.shown, modifier, label = "pane",
    transitionSpec = { fadeIn(tween(240, delayMillis = 60)) togetherWith fadeOut(tween(120)) },
) { content(it) }

@Composable
private fun LargeCoverRoom(covers: CoverPlaces, swipe: SkipSwipe, modifier: Modifier) =
    Box(with(covers) { modifier.aspectRatio(1f).largeCoverHere().skipSwipe(swipe) })

/** The song itself: names, time line, buttons. [cover] is the room for the cover, when it stands above them. */
@Composable
private fun SongPane(
    now: NowPlaying, panes: PlayerPanes, position: PlayPosition, onClose: () -> Unit, modifier: Modifier, cover: @Composable () -> Unit = {},
) = Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
    TopRow(now, onClose)
    Box(Modifier.weight(1f).fillMaxWidth().padding(vertical = 8.dp), Alignment.Center) { cover() }
    NameRow(now.song)
    Spacer(Modifier.height(6.dp))
    SeekBar(position)
    TimeRow(now.song, position)
    Spacer(Modifier.height(10.dp))
    BigControls(LocalGraph.current.player, Modifier.widthIn(max = 460.dp))
    Spacer(Modifier.height(18.dp))
    Row(Modifier.fillMaxWidth().widthIn(max = 460.dp), Arrangement.spacedBy(12.dp)) {
        QuietButton("Lyrics", { panes.show(Pane.LYRICS) }, Modifier.weight(1f), AppIcons.Lyrics, background = Veil, content = Color.White)
        QuietButton("Queue", { panes.show(Pane.QUEUE) }, Modifier.weight(1f), AppIcons.Queue, background = Veil, content = Color.White)
    }
    Spacer(Modifier.height(20.dp))
}

/** A button is larger than its icon. Moved outwards by this much, the icon is in line with the cover's edge. */
internal val Overhang = 10.dp

/** Down again, where the music comes from, and the song's menu. */
@Composable
private fun TopRow(now: NowPlaying, onClose: () -> Unit) {
    val navigator = LocalNavigator.current
    val sheets = LocalSongSheets.current
    Row(Modifier.fillMaxWidth().heightIn(min = 60.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(AppIcons.Down, "Close the player", onClose, Modifier.offset(x = -Overhang), size = 30.dp)
        val page = now.from?.route
        Text(
            now.from?.title.orEmpty(),
            Modifier
                .weight(1f)
                .clip(RoundedCornerShape(8.dp))
                .then(
                    if (page == null) Modifier
                    else Modifier.clickable(role = Role.Button, onClickLabel = "Open") { navigator.open(page) },
                )
                .padding(horizontal = 8.dp, vertical = 10.dp),
            style = Type.chip, textAlign = TextAlign.Center, maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
        IconButton(AppIcons.More, "More about this song", { sheets.menu(now.song, now.from) }, Modifier.offset(x = Overhang))
    }
}

@Composable
private fun NameRow(song: Track) {
    val sheets = LocalSongSheets.current
    val loved = LocalGraph.current.loved
    val changes by loved.changes.collectAsStateWithLifecycle()
    val isLoved = changes[song.id] ?: song.starred
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            GlidingText(song.title, Type.playerTitle, Modifier.semantics { heading() })
            ArtistName(song)
        }
        Spacer(Modifier.width(8.dp))
        IconButton(AppIcons.AddToPlaylist, "Add to playlist", { sheets.addToPlaylist(listOf(song)) }, Modifier.offset(x = Overhang), size = 28.dp)
        IconButton(
            if (isLoved) AppIcons.HeartFilled else AppIcons.Heart, if (isLoved) "Remove from loved songs" else "Add to loved songs",
            { loved.toggle(song) }, Modifier.offset(x = Overhang), size = 27.dp, tint = if (isLoved) LocalPalette.current.accent else Color.White,
        )
    }
}

/** A tap on the artist opens their page. */
@Composable
private fun ArtistName(song: Track) {
    val navigator = LocalNavigator.current
    val page = song.artistId?.let { ArtistRoute(it, song.artist) }
    Text(
        song.artist,
        Modifier
            .clip(RoundedCornerShape(6.dp))
            .then(if (page == null) Modifier else Modifier.clickable(role = Role.Button, onClickLabel = "Open the artist") { navigator.open(page) })
            .padding(vertical = 3.dp),
        style = Type.playerArtist, color = OnWash, maxLines = 1, overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun TimeRow(song: Track, position: PlayPosition) = Box(Modifier.fillMaxWidth()) {
    Text(clock(position.ms / 1000), Modifier.align(Alignment.CenterStart), style = Type.small, color = OnWash)
    QualityBadge(song, Modifier.align(Alignment.Center), OnWash)
    Text(clock(position.duration / 1000), Modifier.align(Alignment.CenterEnd), style = Type.small, color = OnWash)
}

/** Lyrics or queue, with the song on top and its buttons below. */
@Composable
private fun SidePane(
    pane: Pane, now: NowPlaying, panes: PlayerPanes, position: PlayPosition, covers: CoverPlaces, modifier: Modifier, withCover: Boolean,
) = Column(modifier) {
    val player = LocalGraph.current.player
    Row(Modifier.fillMaxWidth().padding(start = 20.dp, end = 8.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        if (withCover) {
            Box(with(covers) { Modifier.size(48.dp).smallCoverHere() })
            Spacer(Modifier.width(14.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(now.song.title, style = Type.rowTitle, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(now.song.artist, style = Type.rowDetail, color = OnWash, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (pane == Pane.LYRICS) IconButton(AppIcons.Close, "Hide the lyrics", { panes.show(Pane.COVER) })
        else IconButton(AppIcons.Close, "Close the queue", panes::closeQueue)
    }
    Box(Modifier.weight(1f).fillMaxWidth()) {
        if (pane == Pane.LYRICS) LyricsView(now.song, position, Modifier.fillMaxSize()) else QueueView(now, Modifier.fillMaxSize())
    }
    Column(Modifier.padding(start = 24.dp, end = 24.dp, bottom = 10.dp)) {
        SeekBar(position, dot = 0.dp)
        SmallControls(player, pane, panes::show)
    }
}
