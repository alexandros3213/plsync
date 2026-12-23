package org.plsync.player.ui.components

import org.plsync.core.Track

// How the app writes times, counts and sound quality.

/** 222 seconds: "3:42". */
fun clock(seconds: Long): String {
    val s = seconds.coerceAtLeast(0)
    val rest = (s % 60).toString().padStart(2, '0')
    return if (s >= 3600) "${s / 3600}:${(s / 60 % 60).toString().padStart(2, '0')}:$rest" else "${s / 60}:$rest"
}

/** The length of a whole playlist: "5 h 12 min". */
fun hoursAndMinutes(seconds: Long): String {
    val minutes = (seconds + 30) / 60
    return when {
        minutes < 60 -> "${minutes.coerceAtLeast(1)} min"
        minutes % 60 == 0L -> "${minutes / 60} h"
        else -> "${minutes / 60} h ${minutes % 60} min"
    }
}

fun songs(count: Int): String = if (count == 1) "1 song" else "$count songs"

fun albums(count: Int): String = if (count == 1) "1 album" else "$count albums"

private val LOSSLESS = setOf("flac", "alac", "wav", "aiff", "aif", "ape", "wv", "dsf", "dff")

val Track.isLossless: Boolean get() = suffix?.lowercase() in LOSSLESS

/** "FLAC 24/96" or "MP3 320"; null when the server doesn't know. */
fun Track.quality(): String? {
    val format = suffix?.uppercase()?.takeIf { it.isNotEmpty() } ?: return null
    if (!isLossless) return bitRate?.takeIf { it > 0u }?.let { "$format $it" } ?: format
    val bits = bitDepth?.takeIf { it > 0u } ?: return format
    val rate = samplingRate?.takeIf { it > 0u } ?: return "$format $bits bit"
    return "$format $bits/${kiloHertz(rate.toInt())}"
}

/** 44100: "44.1"; 96000: "96". */
private fun kiloHertz(rate: Int): String = if (rate % 1000 == 0) "${rate / 1000}" else "${rate / 1000}.${rate % 1000 / 100}"
