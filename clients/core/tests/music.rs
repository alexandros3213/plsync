//! Artists, lyrics and hearts.

mod common;

use std::sync::Arc;

use common::{call, demo_library, ids, json, library_on, songs_of, subsonic, Bent};
use plsync_core::models::Artist;

fn named(list: &[Artist]) -> Vec<&str> {
    list.iter().map(|a| a.name.as_str()).collect()
}

#[test]
fn artists_come_by_name() {
    let lib = demo_library(false);
    assert!(lib.cached_artists().is_none());
    let list = lib.artists().unwrap();
    assert_eq!(
        named(&list),
        [
            "Copper Lanes",
            "Dust & Signal",
            "Helios Static",
            "Ksenia Arvo",
            "Mara Velde",
            "Night Ferry",
            "Paper Lantern Club",
            "The Low Orbits"
        ]
    );
    assert_eq!(lib.cached_artists().unwrap().value, list);
    assert_eq!(list.iter().filter(|a| a.starred.is_some()).count(), 1);

    let http = Bent::new(|_| {
        subsonic(
            r#""artists": {"index": [{"name": "Z", "artist": [{"id": "1", "name": "Zoé"}]},
            {"name": "O", "artist": [{"id": "2", "name": "Ólafur"}, {"id": "3", "name": "olive"}, {"id": "4", "name": "Ola"}]}]}"#,
        )
    });
    assert_eq!(named(&library_on(Arc::new(http), false).artists().unwrap()), ["Ola", "Ólafur", "olive", "Zoé"]);
}

#[test]
fn an_artists_page() {
    let lib = demo_library(false);
    let p = lib.artist("ar0").unwrap();
    assert_eq!((p.artist.name.as_str(), p.artist.album_count), ("Night Ferry", 2));
    assert_eq!(p.albums.iter().map(|a| a.name.as_str()).collect::<Vec<_>>(), ["Slow Satellites", "Harbour Lights"]);
    assert_eq!((p.top_songs.len(), p.top_songs[0].title.as_str()), (10, "Neon Rain"));
    let bio = p.bio.unwrap();
    assert!(
        bio.starts_with("Night Ferry are two sisters") && !bio.contains('<') && !bio.contains("Read more"),
        "{bio}"
    );
    assert_eq!(named(&p.similar), ["The Low Orbits", "Helios Static", "Paper Lantern Club"]);
    let p = lib.artist("ar7").unwrap();
    assert_eq!((p.bio, p.similar.len()), (None, 0), "nothing is known about them");
    assert!(lib.artist("ar9").is_err());
}

#[test]
fn top_songs_without_last_fm() {
    let lib = demo_library(false);
    assert!(lib.navidrome().top_songs("Ksenia Arvo", 10).unwrap().is_empty());
    let top = lib.artist("ar5").unwrap().top_songs;
    let plays: Vec<_> = top.iter().map(|s| s.play_count.unwrap()).collect();
    assert_eq!((top.len(), top[0].title.as_str(), plays[0]), (10, "Sleeper Train", 32));
    assert!(plays.windows(2).all(|p| p[0] >= p[1]) && top.iter().all(|s| s.artist == "Ksenia Arvo"));
}

#[test]
fn the_page_opens_without_its_extras_and_offline() {
    let http = Bent::new(|req| match call(req) {
        "getArtistInfo2" | "getTopSongs" | "search3" => json(500, "Last.fm is down"),
        _ => None,
    });
    let lib = library_on(Arc::new(http.clone()), false);
    let p = lib.artist("ar1").unwrap();
    assert_eq!((p.bio, p.similar.len(), p.albums.len()), (None, 0, 2));
    assert_eq!(p.top_songs.len(), 10, "from the albums");
    http.change(|_| None);
    let full = lib.artist("ar1").unwrap();
    assert!(full.bio.is_some());
    http.cut_off();
    assert_eq!(lib.artist("ar1").unwrap(), full);
    assert!(lib.artist("ar2").is_err());
}

#[test]
fn lyrics_with_times_first() {
    let lib = demo_library(false);
    let all = |q: &str| lib.search(q).unwrap().songs[0].clone();
    let l = lib.lyrics(&all("neon rain")).unwrap().unwrap();
    assert!(l.synced && l.lines[0].text.is_empty() && l.lines[1].text == "Neon rain on the harbour wall");
    assert!(l.lines.windows(2).all(|w| w[0].start_ms < w[1].start_ms));
    // Two versions: a translation without times comes first, the synced one is better.
    let l = lib.lyrics(&all("Φωτιά στη Λήμνο")).unwrap().unwrap();
    assert!(l.synced && l.lines[1].text.starts_with("Άναψε"));
    let l = lib.lyrics(&all("Kitchen Light")).unwrap();
    assert_eq!(l, None);
    let small = lib.search("Small Rooms").unwrap().songs.into_iter().find(|s| s.title == "Small Rooms").unwrap();
    let l = lib.lyrics(&small).unwrap().unwrap();
    assert!(!l.synced && l.lines.iter().all(|l| l.start_ms.is_none()) && l.lines[4].text.is_empty());
}

#[test]
fn lyrics_are_remembered() {
    let http = Bent::new(|_| None);
    let lib = library_on(Arc::new(http.clone()), false);
    let songs = songs_of(&lib, "Road trip");
    let (with, without, unread) = (&songs[0], &songs[1], &songs[2]);
    let l = lib.lyrics(with).unwrap();
    assert!(l.is_some() && lib.lyrics(without).unwrap().is_none());
    http.cut_off();
    assert_eq!(lib.lyrics(with).unwrap(), l);
    assert_eq!(lib.lyrics(without).unwrap(), None, "no lyrics is an answer too");
    assert!(lib.lyrics(unread).is_err(), "offline is not the same as none");
    assert_eq!(http.count("getLyricsBySongId"), 3);
}

#[test]
fn lyrics_from_a_server_without_opensubsonic() {
    let http = Bent::new(|req| match call(req) {
        "getLyricsBySongId" => json(404, "404 page not found"),
        _ => None,
    });
    let lib = library_on(Arc::new(http.clone()), false);
    let songs = songs_of(&lib, "Road trip");
    let l = lib.lyrics(&songs[0]).unwrap().unwrap();
    assert!(!l.synced && l.lines[0].text == "This is nobody at nowhere", "{l:?}");
    // The old call may hold an .lrc file with its times.
    http.change(|req| match call(req) {
        "getLyrics" => subsonic(r#""lyrics": {"value": "[00:01.00]One\n[00:02.50]\n[00:04.00]Two"}"#),
        "getLyricsBySongId" => subsonic(r#""lyricsList": {}"#),
        _ => None,
    });
    let l = lib.lyrics(&songs[1]).unwrap().unwrap();
    assert_eq!((l.synced, l.lines.len(), l.lines[2].start_ms), (true, 3, Some(4000)));
}

#[test]
fn an_offset_moves_the_lines() {
    let http = Bent::new(|req| match call(req) {
        "getLyricsBySongId" => subsonic(
            r#""lyricsList": {"structuredLyrics": [{"lang": "xxx", "synced": true, "offset": 300,
            "line": [{"start": 2000, "value": "two"}, {"start": 100, "value": " one "}]}]}"#,
        ),
        _ => None,
    });
    let lib = library_on(Arc::new(http), false);
    let l = lib.lyrics(&songs_of(&lib, "Road trip")[0]).unwrap().unwrap();
    let lines: Vec<_> = l.lines.iter().map(|l| (l.start_ms.unwrap(), l.text.as_str())).collect();
    assert_eq!(lines, [(0, "one"), (1700, "two")]);
}

#[test]
fn a_heart_stays_as_you_left_it() {
    let lib = demo_library(false);
    let loved = lib.starred_songs().unwrap();
    assert_eq!((loved.len(), loved[0].title.as_str(), loved[11].title.as_str()), (12, "Neon Rain", "Slow Satellites"));
    assert_eq!(lib.cached_starred_songs().unwrap().value, loved);
    let road = songs_of(&lib, "Road trip");
    lib.album("al11").unwrap();
    let (new, old) = (&road[0], &loved[0]);
    assert!(!new.is_starred() && old.is_starred());
    lib.star(&new.id, true).unwrap();
    lib.star(&old.id, false).unwrap();
    let heart = |id: &str| {
        let list = lib.cached_playlist("p1").unwrap().value.songs;
        list.iter().find(|s| s.id == id).unwrap().is_starred()
    };
    assert_eq!((heart(&new.id), heart(&old.id)), (true, false), "in lists from the cache too");
    let cached = lib.cached_starred_songs().unwrap().value;
    assert_eq!((cached.len(), cached[0].id.as_str()), (12, new.id.as_str()));
    assert!(ids(&cached).iter().all(|id| *id != old.id));
    assert_eq!(ids(&lib.starred_songs().unwrap()), ids(&cached));
}

#[test]
fn a_heart_that_did_not_arrive() {
    let http = Bent::new(|_| None);
    let lib = library_on(Arc::new(http.clone()), false);
    let song = songs_of(&lib, "Road trip")[0].clone();
    http.cut_off();
    assert!(lib.star(&song.id, true).is_err());
    assert!(!lib.cached_playlist("p1").unwrap().value.songs[0].is_starred());
}
