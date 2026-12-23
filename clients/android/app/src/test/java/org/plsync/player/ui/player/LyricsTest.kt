package org.plsync.player.ui.player

import org.junit.Assert.assertEquals
import org.junit.Test
import org.plsync.core.LyricLine

class LyricsTest {
    private val lines = listOf(1_000, 4_000, 4_000, 9_500).map { LyricLine(it.toULong(), "line") }

    @Test fun `the line being sung is the last one that has begun`() {
        assertEquals(-1, lines.lineAt(0))
        assertEquals(0, lines.lineAt(1_000))
        assertEquals(0, lines.lineAt(3_500))
        assertEquals(2, lines.lineAt(5_000))
        assertEquals(3, lines.lineAt(60_000))
        assertEquals(-1, emptyList<LyricLine>().lineAt(5))
    }
}
