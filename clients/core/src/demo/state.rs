//! What changes in the demo: playlists and stars. It lives as long as the server.

use std::collections::HashMap;
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use super::catalog::Song;
use super::plsync::SCAN_S;
use super::USER;
use crate::cache::now_ms;
use crate::text::iso_utc;

pub const DISCOVER: &str = "Discover · week 51";
pub const KEPT: &str = "Kept";
pub const WRONG: &str = "plsync · wrong songs";
/// A playlist Navidrome imports from a .m3u file. Like Navidrome 0.61 the server
/// doesn't flag it read-only; only plsync knows.
pub const IMPORTED: &str = "Vinyl rips (from a file)";
/// A smart playlist: flagged `readonly`.
pub const SMART: &str = "Most played (smart)";
/// Somebody else on this server.
const ANNA: &str = "anna";

pub struct Playlist {
    pub id: String,
    pub name: String,
    owner: &'static str,
    comment: &'static str,
    /// As Navidrome knows it.
    songs: Vec<Song>,
    /// Its file was changed; Navidrome reads it at this time.
    file: Option<(Instant, Vec<Song>)>,
    created_ms: u64,
    changed_ms: u64,
}

impl Playlist {
    /// The songs in its file, where Navidrome may still show the ones before.
    pub fn file_songs(&self) -> &Vec<Song> {
        self.file.as_ref().map_or(&self.songs, |(_, songs)| songs)
    }

    fn set(&mut self, songs: Vec<Song>) {
        self.songs = songs;
        self.changed_ms = now_ms().max(self.changed_ms + 1000); // no two versions with the same time
    }
}

pub struct State {
    pub playlists: Vec<Playlist>,
    /// Song id and when it was starred.
    pub starred: HashMap<String, String>,
}

fn songs(ids: &str) -> Vec<Song> {
    ids.split_whitespace().filter_map(|n| Song::parse(&format!("s{n}"))).collect()
}

impl State {
    pub fn new() -> Self {
        let mut most: Vec<Song> = Song::all().collect();
        most.sort_by_key(|s| std::cmp::Reverse(s.plays()));
        most.truncate(20);
        let lists = [
            (
                "Road trip",
                USER,
                "Windows down, map in the glove box.",
                songs(
                    "111 100 001 710 200 400 401 402 700 105 612 013 204 711 \
                 113 301 006 601 215 715 107 206 712 411 004 101 117 017",
                ),
            ),
            ("Late night", USER, "", songs("300 412 501 002 510 511 410 305 016 417 504 314 607 707 404 613 507 011")),
            (
                DISCOVER,
                USER,
                "New every week. Keep what you like.",
                songs("611 203 014 304 415 604 104 713 502 216 615 102"),
            ),
            (KEPT, USER, "", songs("116 217 603")),
            (WRONG, USER, "", Vec::new()),
            ("Rainy Sundays", ANNA, "For the sofa.", songs("300 301 303 310 503 506 705")),
            (IMPORTED, USER, "", songs("000 001 002 003 004 005 006 007 600 601 602 603 605")),
            (SMART, USER, "", most),
        ];
        // 18 December 2026, one list every seven hours before that.
        let day = 1_797_588_000_000;
        let playlists = lists.into_iter().enumerate().map(|(i, (name, owner, comment, songs))| Playlist {
            id: format!("p{}", i + 1),
            name: name.into(),
            owner,
            comment,
            songs,
            file: None,
            created_ms: day - (300 - i as u64 * 20) * 24 * 3_600_000,
            changed_ms: day - i as u64 * 7 * 3_600_000,
        });
        let starred = [
            ("s001", "2026-12-21T22:41:00Z"),
            ("s710", "2026-12-21T19:05:00Z"),
            ("s210", "2026-12-19T21:12:00Z"),
            ("s412", "2026-12-15T23:58:00Z"),
            ("s002", "2026-12-09T20:31:00Z"),
            ("s612", "2026-11-28T18:44:00Z"),
            ("s113", "2026-10-02T07:15:00Z"),
            ("s206", "2026-08-30T16:20:00Z"),
            ("s501", "2026-06-11T22:02:00Z"),
            ("s400", "2026-05-01T09:30:00Z"),
            ("s300", "2026-02-14T20:00:00Z"),
            ("s013", "2026-01-20T12:00:00Z"),
        ];
        State {
            playlists: playlists.collect(),
            starred: starred.map(|(id, at)| (id.to_string(), at.to_string())).into(),
        }
    }

    /// Navidrome's scan: files that were changed a while ago are read.
    pub fn scan(&mut self) {
        for p in &mut self.playlists {
            if p.file.as_ref().is_some_and(|(at, _)| Instant::now() >= *at) {
                if let Some((_, songs)) = p.file.take() {
                    p.set(songs);
                }
            }
        }
    }

    /// One of the playlists every demo has.
    pub fn playlist(&self, name: &str) -> &Playlist {
        self.playlists.iter().find(|p| p.name == name).expect("one of the demo's playlists")
    }

    /// plsync writes a playlist's file. Navidrome shows it after its next scan.
    pub fn write_file(&mut self, name: &str, songs: Vec<Song>) {
        if let Some(p) = self.playlists.iter_mut().find(|p| p.name == name) {
            p.file = Some((Instant::now() + Duration::from_secs(SCAN_S), songs));
        }
    }

    /// Songs in and out through Navidrome: `out` are positions. False: not yours.
    pub fn change(&mut self, at: usize, out: &[usize], new: &[Song]) -> bool {
        let p = &mut self.playlists[at];
        if p.owner != USER {
            return false;
        }
        let stay = p.songs.iter().enumerate().filter(|(i, _)| !out.contains(i)).map(|(_, s)| *s);
        let songs = stay.chain(new.iter().copied()).collect();
        p.set(songs);
        true
    }

    /// A new playlist; returns its place in the list.
    pub fn create(&mut self, name: String, songs: Vec<Song>) -> usize {
        let id = format!("p{}", self.playlists.len() + 1);
        let now = now_ms();
        self.playlists.push(Playlist {
            id,
            name,
            owner: USER,
            comment: "",
            songs,
            file: None,
            created_ms: now,
            changed_ms: now,
        });
        self.playlists.len() - 1
    }

    pub fn song_json(&self, song: Song) -> Value {
        song.json(self.starred.get(&song.id()))
    }

    pub fn songs_json(&self, songs: impl IntoIterator<Item = Song>) -> Value {
        songs.into_iter().map(|s| self.song_json(s)).collect()
    }

    pub fn playlist_json(&self, at: usize, with_songs: bool) -> Value {
        let p = &self.playlists[at];
        let mut v = json!({
            "id": p.id, "name": p.name, "owner": p.owner, "comment": p.comment, "public": p.owner != USER,
            "songCount": p.songs.len(), "duration": p.songs.iter().map(|s| s.seconds()).sum::<u32>(),
            "created": iso_utc(p.created_ms), "changed": iso_utc(p.changed_ms),
            // Like Navidrome's, the picture's name changes with the playlist.
            "coverArt": format!("pl-{}_{:x}", p.id, p.changed_ms / 1000), "readonly": p.name == SMART || p.owner != USER,
        });
        if with_songs {
            v["entry"] = self.songs_json(p.songs.iter().copied());
        }
        v
    }
}
