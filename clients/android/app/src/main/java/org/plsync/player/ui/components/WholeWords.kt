package org.plsync.player.ui.components

import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.foundation.text.modifiers.TextAutoSizeLayoutScope
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.sp
import java.text.BreakIterator
import kotlin.math.max

/**
 * For names that may take several lines, as a Text's `autoSize`. When a word is wider than the space, the letters
 * get smaller, down to two thirds of [style]'s size, so that the word isn't broken in two.
 */
data class WholeWords(private val style: TextStyle) : TextAutoSize {
    override fun TextAutoSizeLayoutScope.getFontSize(constraints: Constraints, text: AnnotatedString): TextUnit {
        val smallest = max(style.fontSize.value * 0.64f, READABLE)
        var size = style.fontSize.value
        while (size > smallest) {
            val lines = performLayout(constraints, text, size.sp)
            if (!breaksAWord(text.text, List(lines.lineCount) { lines.getLineEnd(it) })) return size.sp
            size *= STEP
        }
        return smallest.sp
    }
}

/** Whether a line stops inside a word. [ends]: the place in [text] where each line stops, the last line's too. */
internal fun breaksAWord(text: String, ends: List<Int>): Boolean {
    val allowed = BreakIterator.getLineInstance().apply { setText(text) }
    return ends.dropLast(1).any { it in 1 until text.length && !allowed.isBoundary(it) }
}

private const val READABLE = 11f
private const val STEP = 0.96f
