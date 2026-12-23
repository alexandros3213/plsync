package org.plsync.player.ui.components

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WholeWordsTest {
    /** The lines as they are on the screen, each with the space at its end. */
    private fun broken(vararg lines: String) = breaksAWord(lines.joinToString(""), lines.runningFold(0) { at, it -> at + it.length }.drop(1))

    @Test fun `a word cut in two is noticed`() {
        assertTrue(broken("WANDERLU", "ST"))
        assertTrue(broken("Songs for ", "WANDERLU", "ST"))
        assertTrue(broken("Καλοκαι", "ρινά"))
    }

    @Test fun `lines that end between words are fine`() {
        assertFalse(broken("A Little Bit ", "of ", "Yesterday"))
        assertFalse(broken("Hip-", "Hop"))
        assertFalse(broken("One line"))
        assertFalse(broken(""))
    }

    @Test fun `Japanese and Chinese may break between any two characters`() = assertFalse(broken("東京", "事変"))
}
