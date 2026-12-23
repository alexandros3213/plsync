package org.plsync.player.ui.song

import android.text.format.Formatter
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.time.format.FormatStyle
import org.plsync.core.Track
import org.plsync.player.ui.components.AppSheet
import org.plsync.player.ui.components.SheetLine
import org.plsync.player.ui.components.clock
import org.plsync.player.ui.components.isLossless
import org.plsync.player.ui.theme.LocalPalette
import org.plsync.player.ui.theme.Type

/** What the server knows about a song: where it is from and what the file is like. */
@Composable
fun SongDetailsSheet(song: Track, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val facts = remember(song) {
        listOf(
            "Album" to song.album,
            "Track" to song.track?.let { track -> song.disc?.takeIf { it > 1u }?.let { "$track, disc $it" } ?: "$track" },
            "Year" to song.year?.takeIf { it > 0u }?.toString(),
            "Genre" to song.genre,
            "Length" to clock(song.duration.toLong()),
            "Format" to formatOf(song),
            "Size" to song.size?.let { Formatter.formatShortFileSize(context, it.toLong()) },
            "Added" to song.created?.let(::readableDate),
            "Played" to song.playCount?.let { if (it == 0u) "not yet" else if (it == 1u) "once" else "$it times" },
            "File" to song.path,
        ).filter { !it.second.isNullOrBlank() }
    }
    AppSheet(onDismiss) {
        SongLine(song)
        SheetLine()
        SelectionContainer { Column { for ((name, value) in facts) Fact(name, value.orEmpty()) } }
    }
}

@Composable
private fun Fact(name: String, value: String) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 8.dp).semantics(mergeDescendants = true) {},
) {
    Text(name, Modifier.width(88.dp), style = Type.body, color = LocalPalette.current.muted)
    Text(value, Modifier.weight(1f), style = Type.body)
}

/** "FLAC, 24 bit, 96 kHz, 2,900 kbit/s" */
private fun formatOf(song: Track): String? = listOfNotNull(
    song.suffix?.uppercase(),
    song.bitDepth?.takeIf { it > 0u && song.isLossless }?.let { "$it bit" },
    song.samplingRate?.takeIf { it > 0u }?.let { "%.1f kHz".format(it.toInt() / 1000f) },
    song.bitRate?.takeIf { it > 0u }?.let { "%,d kbit/s".format(it.toInt()) },
).joinToString(", ").ifEmpty { null }

/** The server writes "2026-11-04T17:22:01.123Z"; the day is enough. */
private fun readableDate(iso: String): String? = try {
    LocalDate.parse(iso.take(10)).format(DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM))
} catch (_: DateTimeParseException) {
    null
}
