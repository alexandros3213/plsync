//! The demo's artists, albums and songs, all of them invented, and how Navidrome
//! would describe them.

use serde_json::{json, Value};

use super::band::Tune;
use super::tunes::{gain, tune};
use super::wav::Format;

pub struct Artist {
    pub name: &'static str,
    /// HTML, as Last.fm sends it. Empty: nothing is known.
    pub bio: &'static str,
    pub similar: &'static [usize],
    pub albums: [Album; 2],
}

pub struct Album {
    pub name: &'static str,
    pub year: u32,
    pub genre: &'static str,
    /// The day it came into the library.
    pub added: &'static str,
    /// The day it was last played.
    pub played: &'static str,
    cover: &'static [u8],
    pub titles: [&'static str; 8],
    pub plays: [u32; 8],
}

macro_rules! cover {
    ($album:literal) => {
        include_bytes!(concat!("../../assets/demo-covers/", $album, ".jpg"))
    };
}

pub const ARTISTS: [Artist; 8] = [
    Artist {
        name: "Night Ferry",
        bio: "<p>Night Ferry are two sisters and a drum machine from a harbour town that isn't on any map. \
              They record when the last boat has left and the engines are quiet.</p>\
              <p>Slow Satellites was written on a balcony, looking up.</p> \
              <a target='_blank' href=\"https://example.org/night-ferry\" rel=\"nofollow\">Read more on Last.fm</a>",
        similar: &[4, 2, 7],
        albums: [
            Album {
                name: "Harbour Lights",
                year: 2019,
                genre: "Dream pop",
                added: "2026-12-16",
                played: "2026-12-21",
                cover: cover!("al00"),
                titles: [
                    "Last Boat Out",
                    "Neon Rain",
                    "Φώτα στο λιμάνι",
                    "Rope and Salt",
                    "Pier Seven",
                    "The Lamps Come On One by One Along the Water and Nobody Says a Word Until the Engines Start",
                    "Foghorn Lullaby",
                    "Tide Table",
                ],
                plays: [22, 48, 31, 9, 17, 6, 12, 8],
            },
            Album {
                name: "Slow Satellites",
                year: 2022,
                genre: "Dream pop",
                added: "2026-06-02",
                played: "2026-12-11",
                cover: cover!("al01"),
                titles: [
                    "Perigee",
                    "Window Seat",
                    "Dust on the Dish",
                    "Slow Satellites",
                    "Signal Delay",
                    "Low Battery Stars",
                    "Handover",
                    "Coming Down",
                ],
                plays: [11, 14, 3, 27, 0, 8, 19, 5],
            },
        ],
    },
    Artist {
        name: "Copper Lanes",
        bio: "Copper Lanes build their songs from old radios, cassette hiss and long drives. \
              Nobody has ever seen the fourth member.",
        similar: &[2, 6],
        albums: [
            Album {
                name: "Tape Weather",
                year: 2017,
                genre: "Synthwave",
                added: "2026-03-21",
                played: "2026-12-05",
                cover: cover!("al10"),
                titles: [
                    "Rewind the Rain",
                    "Side B Sunrise",
                    "Cassette Clouds",
                    "Hiss",
                    "Low Pressure",
                    "Overcast in Stereo",
                    "Chrome Position",
                    "Eject",
                ],
                plays: [25, 16, 1, 4, 0, 21, 7, 13],
            },
            Album {
                name: "Rust Belt Radio",
                year: 2021,
                genre: "Synthwave",
                added: "2026-09-14",
                played: "2026-12-20",
                cover: cover!("al11"),
                titles: [
                    "Dial Tone Avenue",
                    "Night Shift FM",
                    "Red Light on the Mast",
                    "Between Stations",
                    "Foundry Road",
                    "Call Sign",
                    "Warm Transistors",
                    "Signing Off",
                ],
                plays: [18, 37, 10, 23, 6, 9, 15, 20],
            },
        ],
    },
    Artist {
        name: "Helios Static",
        bio: "A duo from Athens &amp; Thessaloniki that sends synthesizer signals across the Aegean. \
              Φρυκτωρίες follows the fires that once carried news from mountain to mountain in a single night.",
        similar: &[1, 6, 0],
        albums: [
            Album {
                name: "Afterglow",
                year: 2020,
                genre: "Electronic",
                added: "2026-01-30",
                played: "2026-12-14",
                cover: cover!("al20"),
                titles: [
                    "Golden Quarter",
                    "Heat Shimmer",
                    "Long Shadows",
                    "Solar Noon",
                    "Eight Minutes Late",
                    "Orange Hour",
                    "Corona Loop",
                    "Embers",
                ],
                plays: [28, 12, 7, 0, 19, 5, 33, 10],
            },
            Album {
                name: "Φρυκτωρίες",
                year: 2024,
                genre: "Electronic",
                added: "2026-12-19",
                played: "2026-12-19",
                cover: cover!("al21"),
                titles: [
                    "Φωτιά στη Λήμνο",
                    "Νυχτερινή βάρδια",
                    "Μακρινό σήμα",
                    "Καπνός και αλάτι",
                    "Εννιά κορυφές",
                    "Ο αγγελιοφόρος",
                    "Πριν χαράξει",
                    "Στάχτες στον άνεμο",
                ],
                plays: [30, 8, 11, 6, 14, 17, 0, 24],
            },
        ],
    },
    Artist {
        name: "Mara Velde",
        bio: "Mara Velde plays one guitar and hardly ever more than that. \
              Paper Moons was recorded in a kitchen, in four evenings.",
        similar: &[5, 7],
        albums: [
            Album {
                name: "Paper Moons",
                year: 2016,
                genre: "Indie folk",
                added: "2026-02-11",
                played: "2026-12-18",
                cover: cover!("al30"),
                titles: [
                    "Satellite",
                    "Fold Along the Line",
                    "String and Tape",
                    "Paper Moons",
                    "Cardboard Sky",
                    "Half a Secret",
                    "Little Hours",
                    "Cut-Out Stars",
                ],
                plays: [41, 20, 9, 26, 0, 18, 4, 7],
            },
            Album {
                name: "Glass Orchard",
                year: 2023,
                genre: "Indie folk",
                added: "2026-10-08",
                played: "2026-11-29",
                cover: cover!("al31"),
                titles: [
                    "First Frost",
                    "Glass Orchard",
                    "Windfall",
                    "Bee Weather",
                    "Ladder in the Leaves",
                    "Cider Light",
                    "Grafting",
                    "Bare Branches",
                ],
                plays: [16, 13, 5, 8, 21, 3, 2, 10],
            },
        ],
    },
    Artist {
        name: "The Low Orbits",
        bio: "The Low Orbits play slowly and seldom stop. Gravity Well is one piece in eight parts, \
              best heard without a break.",
        similar: &[5, 0],
        albums: [
            Album {
                name: "Gravity Well",
                year: 2018,
                genre: "Ambient",
                added: "2026-04-17",
                played: "2026-12-17",
                cover: cover!("al40"),
                titles: [
                    "Approach",
                    "Horizon Line",
                    "Slingshot",
                    "Tidal Lock",
                    "Weightless Kitchen",
                    "Spiral Arm",
                    "Escape Speed",
                    "Open Space",
                ],
                plays: [29, 26, 24, 15, 13, 12, 11, 11],
            },
            Album {
                name: "Blue Hour",
                year: 2025,
                genre: "Ambient",
                added: "2026-12-12",
                played: "2026-12-15",
                cover: cover!("al41"),
                titles: [
                    "Street Lamps",
                    "Rooftop Weather",
                    "Blue Hour",
                    "Last Tram",
                    "Quiet Engines",
                    "Overpass",
                    "Window Light",
                    "Almost Morning",
                ],
                plays: [9, 14, 35, 6, 3, 0, 4, 18],
            },
        ],
    },
    Artist {
        name: "Ksenia Arvo",
        bio: "Ksenia Arvo writes for a piano that is a little out of tune. \
              She wrote Polar Day in a week in which the sun never set.",
        similar: &[4, 3],
        albums: [
            Album {
                name: "Northern Lines",
                year: 2015,
                genre: "Neoclassical",
                added: "2026-05-05",
                played: "2026-12-08",
                cover: cover!("al50"),
                titles: [
                    "Latitude 66",
                    "Sleeper Train",
                    "Pines, Repeating",
                    "Frozen Platform",
                    "Northern Lines",
                    "Thaw",
                    "Reindeer Crossing",
                    "Terminus",
                ],
                plays: [12, 32, 0, 7, 22, 9, 5, 16],
            },
            Album {
                name: "Polar Day",
                year: 2021,
                genre: "Neoclassical",
                added: "2026-08-23",
                played: "2026-12-13",
                cover: cover!("al51"),
                titles: [
                    "Midnight Sun, Part One",
                    "Midnight Sun, Part Two",
                    "Snow Blind",
                    "Whiteout",
                    "The Long Noon",
                    "Meltwater",
                    "Drift Ice",
                    "The Sun Stays",
                ],
                plays: [19, 18, 10, 8, 8, 7, 6, 14],
            },
        ],
    },
    Artist {
        name: "Dust & Signal",
        bio: "Dust &amp; Signal began as a recording of a windmill.<br/>The windmill still gets a share of the royalties.",
        similar: &[1, 2],
        albums: [
            Album {
                name: "Dry Season",
                year: 2014,
                genre: "Downtempo",
                added: "2026-07-19",
                played: "2026-11-22",
                cover: cover!("al60"),
                titles: [
                    "Dry Season",
                    "Salt Road",
                    "Mirage No. 2",
                    "Well Water",
                    "Sand in the Faders",
                    "Caravan Radio",
                    "Heat Lightning",
                    "First Rain",
                ],
                plays: [17, 15, 6, 11, 0, 10, 8, 23],
            },
            Album {
                name: "Static Bloom",
                year: 2020,
                genre: "Downtempo",
                added: "2026-11-27",
                played: "2026-12-16",
                cover: cover!("al61"),
                titles: [
                    "Static Bloom",
                    "Violet Noise",
                    "Soft Interference",
                    "Carrier Wave",
                    "Petal Filter",
                    "Low Pass Garden",
                    "Almost Nothing",
                    "Static Bloom (Reprise)",
                ],
                plays: [13, 0, 34, 16, 4, 0, 5, 9],
            },
        ],
    },
    Artist {
        name: "Paper Lantern Club",
        bio: "",
        similar: &[],
        albums: [
            Album {
                name: "Small Rooms",
                year: 2022,
                genre: "Indie pop",
                added: "2026-11-03",
                played: "2026-12-10",
                cover: cover!("al70"),
                titles: [
                    "Kitchen Light",
                    "Small Rooms",
                    "Borrowed Chairs",
                    "Neighbours Upstairs",
                    "Kettle Song",
                    "Radiator Choir",
                    "Folding Table",
                    "Lights Out, Thin Walls",
                ],
                plays: [21, 25, 7, 5, 12, 14, 3, 19],
            },
            Album {
                name: "Midnight Bus",
                year: 2026,
                genre: "Indie pop",
                added: "2026-12-21",
                played: "2026-12-22",
                cover: cover!("al71"),
                titles: [
                    "Midnight Bus",
                    "Upper Deck",
                    "Exact Change",
                    "Rain on Route 9",
                    "Asleep Past the Stop",
                    "Request Stop",
                    "Empty Seats",
                    "Depot",
                ],
                plays: [39, 17, 13, 0, 6, 20, 2, 9],
            },
        ],
    },
];

/// Loved albums.
const LOVED: [&str; 3] = ["al30", "al40", "al71"];

/// Single digits, as in the ids below.
fn digits<const N: usize>(s: &str) -> Option<[usize; N]> {
    let b: [u8; N] = s.as_bytes().try_into().ok()?;
    b.iter().all(u8::is_ascii_digit).then(|| b.map(|c| (c - b'0') as usize))
}

/// An artist's number from its id: `ar3`.
pub fn artist_of(id: &str) -> Option<usize> {
    let [a] = digits(id.strip_prefix("ar")?)?;
    (a < ARTISTS.len()).then_some(a)
}

/// Artist and album from an album's id: `al31`.
pub fn album_of(id: &str) -> Option<(usize, usize)> {
    let [a, al] = digits(id.strip_prefix("al")?)?;
    (a < ARTISTS.len() && al < 2).then_some((a, al))
}

pub fn albums() -> impl Iterator<Item = (usize, usize)> {
    (0..ARTISTS.len()).flat_map(|a| [(a, 0), (a, 1)])
}

/// The picture of an album (`al-al31`) or an artist (`ar-ar3`: the first album's).
pub fn cover(id: &str) -> Option<&'static [u8]> {
    let (a, al) = album_of(id.strip_prefix("al-").unwrap_or(id))
        .or_else(|| artist_of(id.strip_prefix("ar-").unwrap_or(id)).map(|a| (a, 0)))?;
    Some(ARTISTS[a].albums[al].cover)
}

/// A song, by the numbers in its id: `s312` is artist 3, album 1, track 2.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct Song {
    pub a: usize,
    pub al: usize,
    pub t: usize,
}

impl Song {
    pub fn all() -> impl Iterator<Item = Song> {
        albums().flat_map(|(a, al)| (0..8).map(move |t| Song { a, al, t }))
    }

    pub fn parse(id: &str) -> Option<Song> {
        let [a, al, t] = digits(id.strip_prefix('s')?)?;
        (a < ARTISTS.len() && al < 2 && t < 8).then_some(Song { a, al, t })
    }

    pub fn id(self) -> String {
        format!("s{}{}{}", self.a, self.al, self.t)
    }

    pub fn artist(self) -> &'static Artist {
        &ARTISTS[self.a]
    }

    pub fn album(self) -> &'static Album {
        &self.artist().albums[self.al]
    }

    pub fn title(self) -> &'static str {
        self.album().titles[self.t]
    }

    pub fn plays(self) -> u32 {
        self.album().plays[self.t]
    }

    pub fn tune(self) -> Tune {
        tune(self.a, self.al, self.t)
    }

    /// Two of the albums are better than CD quality.
    pub fn format(self) -> Format {
        match (self.a, self.al) {
            (0, 0) => Format { rate: 96_000, bits: 24 },
            (6, 0) => Format { rate: 48_000, bits: 16 },
            _ => Format { rate: 44_100, bits: 16 },
        }
    }

    pub fn seconds(self) -> u32 {
        self.tune().seconds(self.format()) as u32
    }

    /// The file, without the music folder.
    pub fn path(self) -> String {
        let clean = |s: &str| s.replace('/', "_");
        format!("{}/{}/{:02} - {}.wav", self.artist().name, self.album().name, self.t + 1, clean(self.title()))
    }

    pub fn json(self, starred: Option<&String>) -> Value {
        let (Song { a, al, t }, album, f) = (self, self.album(), self.format());
        json!({
            "id": self.id(), "title": self.title(), "artist": self.artist().name, "album": album.name,
            "albumId": format!("al{a}{al}"), "artistId": format!("ar{a}"), "coverArt": format!("al-al{a}{al}"),
            "duration": self.seconds(), "track": t + 1, "discNumber": 1, "year": album.year, "genre": album.genre,
            "suffix": "wav", "contentType": "audio/wav", "size": self.tune().bytes(f),
            "bitDepth": f.bits, "samplingRate": f.rate, "bitRate": f.kbps(), "path": self.path(),
            "created": format!("{}T18:{t:02}:00Z", album.added), "playCount": self.plays(), "starred": starred,
            "replayGain": { "trackGain": gain(a, al, t), "albumGain": gain(a, al, 8) },
        })
    }
}

pub fn artist_json(a: usize) -> Value {
    json!({
        "id": format!("ar{a}"), "name": ARTISTS[a].name, "coverArt": format!("ar-ar{a}"), "albumCount": 2,
        "starred": (a == 3).then_some("2026-09-01T20:00:00Z"),
    })
}

/// An album without its songs.
pub fn album_json(a: usize, al: usize) -> Value {
    let (album, id) = (&ARTISTS[a].albums[al], format!("al{a}{al}"));
    let songs = (0..8).map(|t| Song { a, al, t });
    json!({
        "id": id, "name": album.name, "artist": ARTISTS[a].name, "artistId": format!("ar{a}"),
        "coverArt": format!("al-{id}"), "songCount": 8, "duration": songs.map(Song::seconds).sum::<u32>(),
        "year": album.year, "genre": album.genre, "created": format!("{}T18:00:00Z", album.added),
        "playCount": album.plays.iter().sum::<u32>(), "starred": LOVED.contains(&id.as_str()).then_some("2026-11-11T11:11:00Z"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    #[test]
    fn ids_lead_to_songs_albums_and_covers() {
        assert_eq!(Song::all().count(), 128);
        assert!(Song::all().all(|s| Song::parse(&s.id()) == Some(s)));
        assert!(["s1", "s820", "s120x", "s02", "x001", "s008", "s-01"].iter().all(|id| Song::parse(id).is_none()));
        assert_eq!(Song::parse("s001").map(Song::title), Some("Neon Rain"));
        assert_eq!(
            (album_of("al71"), album_of("al72"), artist_of("ar7"), artist_of("ar8")),
            (Some((7, 1)), None, Some(7), None)
        );
        assert_eq!(cover("ar-ar3"), cover("al-al30"));
        assert!(cover("pl-p1").is_none() && cover("").is_none());
        for (a, al) in albums() {
            let jpeg = cover(&format!("al-al{a}{al}")).unwrap();
            assert!(jpeg.starts_with(&[0xff, 0xd8, 0xff]) && jpeg.len() > 5_000);
        }
    }

    #[test]
    fn every_title_is_its_own() {
        let titles: HashSet<_> = Song::all().map(Song::title).collect();
        assert_eq!(titles.len(), 128);
        assert!(titles.iter().any(|t| t.chars().count() > 80), "one very long title");
        let greek = |t: &&&str| t.chars().any(|c| ('α'..='ω').contains(&c));
        assert!(titles.iter().filter(greek).count() >= 9);
    }
}
