package org.plsync.player.ui.song

import androidx.compose.runtime.Composable
import androidx.compose.runtime.key

/** Shows the sheet that is open about a song, if there is one. Used once, in AppShell. */
@Composable
fun SongSheetHost(sheets: SongSheets) {
    val sheet = sheets.open ?: return
    val close = { sheets.close(sheet) }
    key(sheet) {
        when (sheet) {
            is SongSheet.Menu -> SongMenu(sheet, close)
            is SongSheet.AddToPlaylist -> AddToPlaylistSheet(sheet.songs, close)
            is SongSheet.NewPlaylist -> NewPlaylistSheet(sheet.songs, close)
            is SongSheet.WrongSong -> WrongSongSheet(sheet.song, close)
            is SongSheet.Details -> SongDetailsSheet(sheet.song, close)
        }
    }
}
