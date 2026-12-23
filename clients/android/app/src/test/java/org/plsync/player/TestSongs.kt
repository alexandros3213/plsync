package org.plsync.player

import org.plsync.core.Track

/** A song for a test: name only what the test is about. */
fun song(
    id: String, title: String = "Song $id", artist: String = "Artist", album: String = "Album",
    track: Int? = null, disc: Int? = null, seconds: Int = 180, created: String? = null, plays: Int? = null, path: String? = null,
) = Track(
    id = id, title = title, artist = artist, album = album, albumId = null, artistId = null, coverArt = null,
    duration = seconds.toUInt(), track = track?.toUInt(), disc = disc?.toUInt(), year = null, genre = null,
    suffix = "flac", contentType = "audio/flac", bitRate = null, bitDepth = null, samplingRate = null, size = null,
    path = path, mbid = null, starred = false, trackGain = null, albumGain = null, created = created, playCount = plays?.toUInt(),
)
