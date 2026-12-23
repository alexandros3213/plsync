package org.plsync.transitions.tools

import java.io.File
import org.plsync.transitions.Rig
import org.plsync.transitions.Song
import org.plsync.transitions.Sound
import org.plsync.transitions.TransitionMode
import org.plsync.transitions.TransitionSettings

/**
 * Joins songs the way the app does, to listen to the result and to look at it:
 *
 *     ./gradlew :transitions:mixSongs -Psongs="one.wav;two.wav" -Pout=mix.wav
 *
 * Writes mix.wav, and next to it mix-1.png, mix-2.png and so on, a picture of every transition. Only the end of the
 * first and the start of the last song are used. `ffmpeg -i song.flac song.wav` makes a WAV file.
 */
fun main() {
    val files = requireNotNull(System.getProperty("songs")) { "-Psongs=\"one.wav;two.wav\" is missing" }.split(';').map(::File)
    require(files.size > 1) { "it takes two songs to make a transition" }
    val out = File(System.getProperty("out") ?: "mix.wav")
    val mode = TransitionMode.valueOf((System.getProperty("mode") ?: "smart").uppercase())
    val rig = Rig(settings = TransitionSettings(mode, System.getProperty("fade")?.toFloat() ?: 6f))

    val songs = files.mapIndexed { i, file ->
        when (i) {
            0 -> readWav(file, seconds = 60, fromEnd = true)
            files.size - 1 -> readWav(file, seconds = 60)
            else -> readWav(file)
        }
    }
    val mix = Sound(rig.play(*songs.map(::Song).toTypedArray()), rig.rate)
    writeWav(out, mix)

    // where a song's first frame would lie in the mix, if nothing of it had been cut
    var start = 0L
    rig.plans.forEachIndexed { i, plan ->
        val next = start + plan.enterAt - plan.skip
        println("${files[i].name} -> ${files[i + 1].name}: $plan")
        val picture = File(out.absoluteFile.parentFile, "${out.nameWithoutExtension}-${i + 1}.png")
        TransitionPicture(songs[i], songs[i + 1], mix, start, next, plan).save(picture)
        start = next
    }
    println("$out: ${mix.seconds} s")
}
