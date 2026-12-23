package org.plsync.player.ui.soulseek

import android.content.Context
import android.text.format.Formatter
import java.text.NumberFormat
import kotlin.math.roundToLong
import org.plsync.core.StatsInfo

// The numbers of the Soulseek tab as sentences.

/** 1204: "1,204", as the phone's language writes it. */
fun Long.grouped(): String = NumberFormat.getIntegerInstance().format(this)

/** The words are plsync's, see verdict() in plsync/stats.py. */
fun verdictInWords(verdict: String): String = when (verdict) {
    "praise" -> "You're generous"
    "fair" -> "A fair trade"
    "nudge" -> "You take more than you give"
    "leech" -> "You take, but hardly give"
    else -> "You're just getting started"
}

/** What the ratio means, in whole songs. */
fun ratioInWords(stats: StatsInfo): String {
    val taken = stats.downloaded.toLong()
    val given = stats.uploaded.toLong()
    if (given == 0L) return if (taken == 0L) "Nothing taken and nothing given yet." else "You haven't given a song back yet."
    if (taken == 0L) return "You give without taking."
    val ratio = given.toDouble() / taken
    return when {
        ratio >= 9.95 -> "For every song you take, you give ${ratio.roundToLong().grouped()} back."
        ratio >= 0.095 -> "For every 10 songs you take, you give ${(ratio * 10).roundToLong()} back."
        ratio >= 0.0095 -> "For every 100 songs you take, you give ${(ratio * 100).roundToLong()} back."
        else -> "For every 100 songs you take, you give less than one back."
    }
}

fun peopleInWords(stats: StatsInfo, context: Context): String {
    val people = stats.peopleServed.toLong()
    val sharing = stats.sharedFiles?.toLong()?.takeIf { it > 0 }?.let { " You share ${it.grouped()} files." }.orEmpty()
    val size = Formatter.formatShortFileSize(context, stats.uploadedBytes.toLong())
    return when (people) {
        0L -> "Nobody has asked for your music yet.$sharing"
        1L -> "One person got music from you, $size.$sharing"
        else -> "${people.grouped()} people got music from you, $size in all.$sharing"
    }
}
