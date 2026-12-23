//! Lyrics for some of the demo songs, written for this demo and nothing else.

use serde_json::{json, Value};

use super::catalog::Song;

/// One version of a song's lyrics.
struct Words {
    song: &'static str,
    lang: &'static str,
    /// With times: each line starts with a bar of the song.
    synced: bool,
    /// The bar each line starts with; an empty line is a pause.
    lines: &'static [(f32, &'static str)],
}

const WORDS: &[Words] = &[
    Words {
        song: "s001", // Neon Rain
        lang: "eng",
        synced: true,
        lines: &[
            (0.0, ""),
            (1.0, "Neon rain on the harbour wall"),
            (2.0, "every puddle a broken sign"),
            (3.0, "You said wait for the final call"),
            (4.0, "I said the night was never mine"),
            (5.0, ""),
            (6.0, "Let it rain, let the colours run"),
            (7.0, "till the ferry comes in with the sun"),
        ],
    },
    Words {
        song: "s002", // Φώτα στο λιμάνι
        lang: "ell",
        synced: true,
        lines: &[
            (0.0, ""),
            (1.0, "Ανάβουν τα φώτα στο λιμάνι"),
            (2.0, "ένα ένα, χωρίς βιασύνη"),
            (3.0, "κι εγώ μετράω τα καράβια"),
            (4.0, "που φεύγουν πριν ξημερώσει"),
            (5.0, ""),
            (6.0, "Κράτα μου λίγη θάλασσα"),
            (7.0, "μέχρι να γυρίσω"),
        ],
    },
    Words {
        song: "s111", // Night Shift FM
        lang: "eng",
        synced: true,
        lines: &[
            (0.0, ""),
            (1.0, "This is nobody at nowhere"),
            (2.0, "on a frequency of dust"),
            (3.0, "If you're driving home at four o'clock"),
            (4.0, "then the rest is up to us"),
            (5.0, ""),
            (6.0, "Turn it up, turn the heater on"),
            (7.0, "there's a song for every mile"),
            (8.5, "Night shift, night shift"),
            (10.0, "stay on the air for a while"),
        ],
    },
    // The first version has no times: the synced one is the better one.
    Words {
        song: "s210", // Φωτιά στη Λήμνο
        lang: "eng",
        synced: false,
        lines: &[
            (0.0, "A fire was lit on Lemnos"),
            (0.0, "the water saw it first"),
            (0.0, "from peak to peak the message"),
            (0.0, "ahead of its own time"),
            (0.0, ""),
            (0.0, "And whoever is awake can see it"),
            (0.0, "like a star that hangs too low"),
        ],
    },
    Words {
        song: "s210",
        lang: "ell",
        synced: true,
        lines: &[
            (0.0, ""),
            (1.0, "Άναψε μια φωτιά στη Λήμνο"),
            (2.0, "την είδε πρώτα το νερό"),
            (3.0, "από κορφή σε κορφή το μήνυμα"),
            (4.0, "πριν από τον καιρό"),
            (5.0, ""),
            (6.0, "Κι όποιος ξαγρυπνά το βλέπει"),
            (7.0, "σαν άστρο χαμηλό"),
        ],
    },
    Words {
        song: "s300", // Satellite
        lang: "eng",
        synced: true,
        lines: &[
            (0.0, ""),
            (1.0, "I folded you out of paper"),
            (2.0, "and hung you over the bed"),
            (3.5, "My little tin satellite"),
            (4.5, "blinking green and red"),
            (5.5, ""),
            (6.0, "Tell me what the evening looks like"),
            (7.0, "from up where nobody sleeps"),
            (8.5, "I'll leave the window open"),
        ],
    },
    Words {
        song: "s701", // Small Rooms
        lang: "eng",
        synced: false,
        lines: &[
            (0.0, "Four of us and two good chairs"),
            (0.0, "someone's coat across the lamp"),
            (0.0, "Tea going cold on the amplifier"),
            (0.0, "rain on the window, everything damp"),
            (0.0, ""),
            (0.0, "Small rooms, big songs"),
            (0.0, "keep it down and sing along"),
        ],
    },
    Words {
        song: "s710", // Midnight Bus
        lang: "eng",
        synced: true,
        lines: &[
            (0.0, ""),
            (1.0, "Last stop, first light"),
            (2.0, "the driver hums along"),
            (3.0, "Eleven empty seats tonight"),
            (4.0, "and one that hums it wrong"),
            (5.0, ""),
            (6.0, "Midnight bus, take the long way"),
            (7.0, "past the river and the school"),
            (8.0, "I've got nowhere to be by morning"),
            (9.0, "and the glass is nice and cool"),
        ],
    },
];

/// The versions of a song's lyrics, as `getLyricsBySongId` sends them.
pub fn structured(song: Song) -> Vec<Value> {
    let id = song.id();
    let (tune, format) = (song.tune(), song.format());
    let line = |synced: bool, bar: f32, text: &str| {
        if synced {
            json!({ "start": tune.bar_ms(format, bar), "value": text })
        } else {
            json!({ "value": text })
        }
    };
    let version = |w: &Words| {
        json!({
            "displayArtist": song.artist().name, "displayTitle": song.title(), "lang": w.lang, "offset": 0,
            "synced": w.synced, "line": w.lines.iter().map(|(bar, text)| line(w.synced, *bar, text)).collect::<Value>(),
        })
    };
    WORDS.iter().filter(|w| w.song == id).map(version).collect()
}

/// Plain text, as the old `getLyrics` sends it.
pub fn plain(artist: &str, title: &str) -> Option<String> {
    let song = Song::all().find(|s| s.artist().name == artist && s.title() == title)?.id();
    let words = WORDS.iter().find(|w| w.song == song)?;
    Some(words.lines.iter().map(|(_, text)| *text).collect::<Vec<_>>().join("\n"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_lines_fit_their_songs() {
        for w in WORDS {
            let song = Song::parse(w.song).expect("a song");
            let times: Vec<u64> = w.lines.iter().map(|(bar, _)| song.tune().bar_ms(song.format(), *bar)).collect();
            if w.synced {
                assert!(times.windows(2).all(|t| t[0] < t[1]), "{}: in order", w.song);
                assert!(times.last().unwrap() + 1500 < song.seconds() as u64 * 1000, "{}: {times:?}", w.song);
            }
        }
        let synced = WORDS.iter().filter(|w| w.synced).count();
        assert!(synced >= 5 && WORDS.len() - synced >= 2);
    }
}
