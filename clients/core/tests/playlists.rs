//! Playlists: which ones can be changed, the "Save to playlist" sheet, songs in
//! and out through Navidrome and through plsync.

mod common;

use std::sync::Arc;
use std::time::{Duration, Instant};

use common::{before_4_4, call, demo_library, ids, json, library_on, list, songs_of, subsonic, Bent};
use plsync_core::library::{PlaylistKind, SaveTarget};
use plsync_core::models::Song;

const VINYL: &str = "Vinyl rips (from a file)";
const SMART: &str = "Most played (smart)";
const DISCOVER: &str = "Discover · week 51";

fn names(t: &[SaveTarget]) -> Vec<&str> {
    t.iter().map(|t| t.playlist.name.as_str()).collect()
}

fn target<'a>(t: &'a [SaveTarget], name: &str) -> &'a SaveTarget {
    t.iter().find(|t| t.playlist.name == name).unwrap_or_else(|| panic!("no {name} in {:?}", names(t)))
}

fn song(id: &str) -> Song {
    demo_library(false).album(&format!("al{}", &id[1..3])).unwrap().songs.into_iter().find(|s| s.id == id).unwrap()
}

#[test]
fn the_sheet_has_every_playlist_with_the_reason() {
    let lib = demo_library(true);
    let discover = songs_of(&lib, DISCOVER)[0].clone();
    let t = lib.save_targets(&discover).unwrap();
    // First those that take it, last changed first; then those that have it; then the
    // others. plsync's inbox for wrong songs is no place to save a song.
    assert_eq!(names(&t), ["Road trip", "Late night", "Kept", VINYL, DISCOVER, "Rainy Sundays", SMART]);
    assert!(t[..4].iter().all(|t| t.can_add && !t.contains && t.note.is_none()));
    assert!(t[4..].iter().all(|t| !t.can_add));
    assert!(target(&t, DISCOVER).contains);
    let note = |name| target(&t, name).note.clone().unwrap();
    assert_eq!(note("Rainy Sundays"), "Belongs to anna.");
    assert_eq!(note(SMART), "This playlist fills itself by rules.");
    assert_eq!(note(DISCOVER), "This playlist fills itself. You can only take songs out.");
    // A song that is in three playlists already.
    let t = lib.save_targets(&song("s001")).unwrap();
    assert_eq!(names(&t)[..4], ["Late night", "Kept", "Road trip", VINYL]);
    assert!(t[2].contains && t[3].contains && !t[1].contains);
}

#[test]
fn the_sheet_reads_only_what_changed() {
    let http = Bent::new(|_| None);
    let lib = library_on(Arc::new(http.clone()), true);
    lib.save_targets(&song("s001")).unwrap();
    // Four playlists take songs: those are read, the others aren't worth a request.
    assert_eq!((http.count("getPlaylist"), http.count("editable-playlists")), (4, 1));
    lib.save_targets(&song("s300")).unwrap();
    assert_eq!((http.count("getPlaylist"), http.count("editable-playlists")), (4, 1));
    lib.add_to_playlist("p2", &[song("s001")]).unwrap();
    lib.save_targets(&song("s001")).unwrap();
    assert_eq!((http.count("getPlaylist"), http.count("editable-playlists")), (5, 2));
}

#[test]
fn without_plsync_or_with_an_old_one() {
    let lib = demo_library(false);
    let t = lib.save_targets(&song("s005")).unwrap();
    assert_eq!(
        target(&t, SMART).note.as_deref(),
        Some("This playlist comes from a file. Connect plsync to change it.")
    );
    // Navidrome 0.61 doesn't say that this one comes from a file, and nobody else can.
    assert!(target(&t, VINYL).can_add);
    let made = lib.save_to_new_playlist(&song("s005"), " Fresh finds ").unwrap();
    assert_eq!((made.message.as_str(), made.kept), ("Made “Fresh finds” with this song.", false));
    assert_eq!(ids(&songs_of(&lib, "Fresh finds")), ["s005"]);

    let lib = library_on(Arc::new(before_4_4()), true);
    let t = lib.save_targets(&song("s005")).unwrap();
    for name in [VINYL, "Kept", DISCOVER, SMART] {
        let t = target(&t, name);
        assert_eq!((t.can_add, t.note.as_deref()), (false, Some("plsync 4.4 or newer can add songs here.")), "{name}");
    }
    assert!(target(&t, "Road trip").can_add);
    let e = lib.add_to_playlist("p7", &[song("s005")]).unwrap_err();
    assert_eq!(e.to_string(), "plsync 4.4 or newer can add songs here.");
}

#[test]
fn plsync_that_never_answers() {
    let http = Bent::new(|req| req.path().contains("/api/client/").then(|| json(502, "no")).flatten());
    let lib = library_on(Arc::new(http), true);
    let t = lib.save_targets(&song("s005")).unwrap();
    assert_eq!(target(&t, SMART).note.as_deref(), Some("This playlist comes from a file, and plsync doesn't answer."));
    assert!(lib.add_to_playlist("p1", &[song("s005")]).unwrap().done, "normal playlists don't need it");
}

#[test]
fn kinds_and_rules() {
    let lib = demo_library(true);
    let (lists, rules) = lib.playlists_with_rules().unwrap();
    let rule = |name: &str| rules.of(lists.iter().find(|p| p.name == name).unwrap());
    let kinds = ["Road trip", DISCOVER, "Kept", "plsync · wrong songs", "Rainy Sundays"].map(|n| rule(n).kind);
    use PlaylistKind::*;
    assert_eq!(kinds, [Own, Discover, Kept, Plsync, Shared]);
    assert_eq!((rule(DISCOVER).add, rule(DISCOVER).remove), (false, true));
    assert_eq!((rule(VINYL).add, rule(VINYL).remove, rule(VINYL).note), (true, true, None));
    assert_eq!(rule("Road trip").via_plsync, None);
}

#[test]
fn a_playlist_with_the_name_of_a_file_is_told_apart() {
    // Two playlists called "Mix": plsync's own (it knows Navidrome's id for it), and yours.
    let http = Bent::new(|req| match call(req) {
        "getPlaylists" => subsonic(
            r#""playlists": {"playlist": [{"id": "a", "name": "Mix", "owner": "demo"}, {"id": "b", "name": "Mix", "owner": "demo"},
                                          {"id": "c", "name": "MIXTAPE", "owner": "demo"}]}"#,
        ),
        "editable-playlists" => json(
            200,
            r#"{"playlists": [
            {"navidrome_id": "a", "name": "Mix", "kind": "plsync", "id": "mix", "add": true, "remove": true, "note": ""},
            {"navidrome_id": null, "name": "mixtape", "kind": "file", "id": "file:mixtape.m3u", "add": true, "remove": true, "note": ""}]}"#,
        ),
        _ => None,
    });
    let lib = library_on(Arc::new(http), true);
    let (lists, rules) = lib.playlists_with_rules().unwrap();
    let via: Vec<_> = lists.iter().map(|p| rules.of(p).via_plsync).collect();
    assert_eq!(via, [Some("mix".into()), None, Some("file:mixtape.m3u".into())]);
}

#[test]
fn songs_in_and_out_through_navidrome() {
    let lib = demo_library(true);
    let mut last = songs_of(&lib, "Late night");
    let before = last.len();
    let (first, new) = (last[0].clone(), song("s005"));
    let e = lib.add_to_playlist("p2", &[new.clone(), first.clone()]).unwrap();
    assert_eq!(
        (e.message.as_str(), e.changed, e.done, e.reload_after_s),
        ("Added 2 songs to “Late night”.", 2, true, 0)
    );
    // The copy in the cache shows it at once, and so does the count in the list.
    last.extend([new, first.clone()]);
    assert_eq!(ids(&lib.cached_playlist("p2").unwrap().value.songs), ids(&last));
    assert_eq!(lib.cached_playlists().unwrap().value[1].song_count as usize, before + 2);
    assert_eq!(ids(&lib.playlist("p2", None).unwrap().songs), ids(&last));

    // The second copy goes, not the first one.
    let e = lib.remove_from_playlist("p2", &first, before as u32 + 1).unwrap();
    assert_eq!((e.message.as_str(), e.changed), ("Removed from “Late night”.", 1));
    last.pop();
    assert_eq!(ids(&songs_of(&lib, "Late night")), ids(&last));
    // Another song is at that place by now: the first copy goes.
    lib.remove_from_playlist("p2", &first, 5).unwrap();
    assert_eq!(ids(&songs_of(&lib, "Late night")), ids(&last)[1..]);
    // It's gone already.
    let e = lib.remove_from_playlist("p2", &first, 0).unwrap();
    assert_eq!((e.message.as_str(), e.changed, e.done), ("“Satellite” isn't in “Late night” any more.", 0, true));
}

#[test]
fn a_file_playlist_shows_the_change_before_navidrome_does() {
    let lib = demo_library(true);
    let before = songs_of(&lib, VINYL).len();
    let from_navidrome = || lib.navidrome().playlist("p7").unwrap().songs.len();
    let e = lib.add_to_playlist("p7", &[song("s300")]).unwrap();
    assert_eq!(
        (e.message.as_str(), e.changed, e.done, e.reload_after_s),
        ("Added to “Vinyl rips (from a file)”.", 1, true, 2)
    );
    assert_eq!(from_navidrome(), before, "Navidrome hasn't read the file yet");
    for songs in [lib.cached_playlist("p7").unwrap().value.songs, songs_of(&lib, VINYL)] {
        assert_eq!((songs.len(), songs.last().unwrap().id.as_str()), (before + 1, "s300"));
    }
    assert_eq!(list(&lib, VINYL).song_count as usize, before + 1);
    // Out again: the first song, by its place.
    let first = songs_of(&lib, VINYL)[0].clone();
    assert_eq!(lib.remove_from_playlist("p7", &first, 0).unwrap().message, "Removed from “Vinyl rips (from a file)”.");
    assert_eq!(songs_of(&lib, VINYL).len(), before);
    // Once Navidrome has read the file, its answer counts.
    let end = Instant::now() + Duration::from_secs(10);
    while lib.navidrome().playlist("p7").unwrap().songs[0].id == first.id && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(100));
    }
    let now = lib.playlist("p7", None).unwrap();
    assert_eq!((from_navidrome(), ids(&now.songs)[0], ids(&now.songs)[before - 1]), (before, "s001", "s300"));
    assert!(now.changed.is_some());
}

#[test]
fn a_long_list_goes_to_plsync_in_parts() {
    let http = Bent::new(|_| None);
    let lib = library_on(Arc::new(http.clone()), true);
    let before = songs_of(&lib, VINYL).len();
    let e = lib.add_to_playlist("p7", &vec![song("s300"); 1200]).unwrap();
    assert_eq!((e.message.as_str(), e.changed, e.done, e.reload_after_s), ("Added 1200 songs.", 1200, true, 2));
    assert_eq!(http.count("playlist-edit"), 3);
    assert_eq!(songs_of(&lib, VINYL).len(), before + 1200);
}

#[test]
fn what_cannot_be_changed_says_why() {
    let lib = demo_library(true);
    let s = songs_of(&lib, DISCOVER)[0].clone();
    let no = |id: &str| lib.add_to_playlist(id, std::slice::from_ref(&s)).unwrap_err().to_string();
    assert_eq!(no("p3"), "This playlist fills itself. You can only take songs out.");
    assert_eq!(no("p6"), "Belongs to anna.");
    assert_eq!(no("p8"), "This playlist fills itself by rules.");
    assert_eq!(no("p99"), "That playlist is gone.");
    assert_eq!(lib.remove_from_playlist("p8", &s, 0).unwrap_err().to_string(), "This playlist fills itself by rules.");
    assert_eq!(lib.add_to_playlist("p1", &[]).unwrap_err().to_string(), "Pick a song first.");
    // Songs can be taken out of Discover.
    assert_eq!(lib.remove_from_playlist("p3", &s, 0).unwrap().changed, 1);
    assert!(songs_of(&lib, DISCOVER).iter().all(|x| x.id != s.id));
}

#[test]
fn a_change_that_waits_for_the_sync() {
    let http = Bent::new(|req| match call(req) {
        "playlist-edit" => json(
            200,
            r#"{"done": false, "message": "plsync is syncing. It adds the song when that ends.", "changed": 1}"#,
        ),
        _ => None,
    });
    let lib = library_on(Arc::new(http), true);
    let before = songs_of(&lib, VINYL);
    let e = lib.add_to_playlist("p7", &[song("s300")]).unwrap();
    assert_eq!((e.done, e.message.as_str()), (false, "plsync is syncing. It adds the song when that ends."));
    assert_eq!(lib.cached_playlist("p7").unwrap().value.songs, before, "nothing has changed yet");
}

#[test]
fn saving_a_discover_song_keeps_it() {
    let lib = demo_library(true);
    let song = songs_of(&lib, DISCOVER)[0].clone();
    let can_keep = || lib.plsync_marks(std::slice::from_ref(&song)).unwrap()[&song.id].can_keep();
    assert!(can_keep());
    let saved = lib.save_to_playlist(&song, &list(&lib, "Road trip")).unwrap();
    assert_eq!((saved.message.as_str(), saved.kept), ("Added to “Road trip”, and plsync keeps it.", true));
    assert!(!can_keep());
    assert!(target(&lib.save_targets(&song).unwrap(), "Road trip").contains);
    // A song that isn't Discover's is just saved.
    let other = songs_of(&lib, "Late night")[0].clone();
    assert!(!lib.save_to_playlist(&other, &list(&lib, "Road trip")).unwrap().kept);
    // Into a file, several at once.
    let more = songs_of(&lib, DISCOVER)[1..3].to_vec();
    let e = lib.add_to_playlist("p7", &more).unwrap();
    assert_eq!((e.message.as_str(), e.kept), ("Added to “Vinyl rips (from a file)”, and plsync keeps them.", true));
}

#[test]
fn a_new_playlist() {
    let lib = demo_library(true);
    lib.playlists().unwrap();
    let p = lib.create_playlist("  Morning run ").unwrap();
    assert_eq!((p.name.as_str(), p.song_count, p.songs.len()), ("Morning run", 0, 0));
    assert_eq!(lib.cached_playlists().unwrap().value.last().unwrap().id, p.id, "in the list at once");
    assert_eq!(list(&lib, "Morning run").id, p.id);
    assert!(lib.add_to_playlist(&p.id, &[song("s001")]).unwrap().done);
    assert_eq!(lib.create_playlist(" ").unwrap_err().to_string(), "Give the playlist a name.");
}

#[test]
fn a_new_playlist_from_an_old_server() {
    // Servers before API 1.14 don't send the new playlist back.
    let http = Bent::new(|req| match call(req) {
        "createPlaylist" => subsonic(""),
        "getPlaylists" => subsonic(
            r#""playlists": {"playlist": [{"id": "old", "name": "Mix", "created": "2026-01-01T00:00:00Z"},
                {"id": "new", "name": "Mix", "created": "2026-12-22T00:00:00Z"}, {"id": "x", "name": "Other", "created": "2026-12-23T00:00:00Z"}]}"#,
        ),
        _ => None,
    });
    let lib = library_on(Arc::new(http), false);
    assert_eq!(lib.create_playlist("Mix").unwrap().id, "new");
}
