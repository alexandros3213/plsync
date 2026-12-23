//! The library against the demo server and recorded answers: no network.

mod common;

use std::sync::Arc;

use common::{call, demo_library, json, library_on, subsonic, Bent};
use plsync_core::cache::Cache;
use plsync_core::demo::{DemoServer, USER};
use plsync_core::http::{Method, Recorded, Request, Transport};
use plsync_core::library::Library;
use plsync_core::models::{AlbumList, WrongAction};
use plsync_core::plsync::{Plsync, PlsyncLogin};
use plsync_core::subsonic::{Credentials, Subsonic};
use plsync_core::Error;

#[test]
fn browse_and_cache() {
    let lib = demo_library(false);
    assert!(lib.cached_playlists().is_none());
    let lists = lib.playlists().unwrap();
    assert_eq!(lists.len(), 8);
    assert_eq!(lib.cached_playlists().unwrap().value, lists);
    let road = lib.playlist("p1", lists[0].changed.as_deref()).unwrap();
    assert_eq!(
        (road.songs.len() as u32, road.songs.iter().map(|s| s.duration).sum()),
        (lists[0].song_count, lists[0].duration)
    );
    assert_eq!(lib.cached_playlist("p1").unwrap().value, road);
    assert_eq!(road.songs[2].quality(), "WAV 24/96");
    assert!(road.songs[2].created.is_some() && road.songs[2].play_count == Some(48));
    assert!(lib.cached_albums(AlbumList::ByName).is_none());
    let albums = lib.albums(AlbumList::ByName, 50).unwrap();
    assert_eq!(lib.cached_albums(AlbumList::ByName).unwrap().value, albums);
    let names: Vec<_> = albums.iter().map(|a| a.name.as_str()).collect();
    assert_eq!((names.len(), names[0], names[15]), (16, "Afterglow", "Φρυκτωρίες"));
    let album = lib.album(&albums[0].id).unwrap();
    assert_eq!((album.songs.len(), album.song_count), (8, 8));
    assert!(lib.navidrome().ping().unwrap().starts_with("demo"));
    assert_eq!(lib.random_songs(5).unwrap().len(), 5);
}

#[test]
fn album_lists_differ() {
    let lib = demo_library(false);
    let first = |list| lib.albums(list, 3).unwrap()[0].name.clone();
    assert_eq!(first(AlbumList::Newest), "Midnight Bus");
    assert_eq!(first(AlbumList::Frequent), "Harbour Lights");
    assert_eq!(lib.albums(AlbumList::Starred, 50).unwrap().len(), 3);
}

#[test]
fn many_albums_come_in_pages() {
    // A library with 1203 albums; one is added between the first page and the second.
    let http = Bent::new(|req| {
        let number = |k| req.query(k).unwrap().parse::<usize>().unwrap();
        let (size, offset) = (number("size"), number("offset"));
        assert!(size <= 500, "Subsonic gives 500 at most, not {size}");
        let shift = usize::from(offset > 0);
        let page: Vec<String> = (offset..(offset + size).min(1203 + shift))
            .map(|i| format!(r#"{{"id": "al{}", "name": "Album {i}"}}"#, i - shift))
            .collect();
        subsonic(&format!(r#""albumList2": {{"album": [{}]}}"#, page.join(",")))
    });
    let lib = library_on(Arc::new(http.clone()), false);
    let all = lib.albums(AlbumList::ByName, 5000).unwrap();
    assert_eq!((all.len(), http.count("getAlbumList2")), (1203, 3));
    assert_eq!(lib.cached_albums(AlbumList::ByName).unwrap().value.len(), 1203);
    assert_eq!(lib.albums(AlbumList::Newest, 700).unwrap().len(), 699); // the one that moved is there once
    assert_eq!(lib.albums(AlbumList::Newest, 300).unwrap().len(), 300);
    assert_eq!(http.count("getAlbumList2"), 6);
    assert_eq!(lib.albums(AlbumList::Random, 5000).unwrap().len(), 500);
    assert_eq!(http.count("getAlbumList2"), 7);
}

#[test]
fn search_finds_artists_albums_and_songs() {
    let lib = demo_library(false);
    let r = lib.search("night ferry").unwrap();
    assert_eq!((r.artists.len(), r.albums.len(), r.songs.len()), (1, 2, 16));
    let r = lib.search("ΦΩΤΑ λιμανι").unwrap(); // capitals and accents don't matter
    assert_eq!(r.songs.iter().map(|s| s.title.as_str()).collect::<Vec<_>>(), ["Φώτα στο λιμάνι"]);
    assert!(lib.search("zzz").unwrap().songs.is_empty());
}

#[test]
fn covers_are_pictures_and_playlists_have_none() {
    let (lib, http) = (demo_library(false), DemoServer::new());
    let get = |id: &str| http.send(Request::get(lib.navidrome().cover_url(id, 300))).unwrap();
    let song = lib.search("neon rain").unwrap().songs[0].clone();
    let artist = &lib.artists().unwrap()[0];
    for id in [song.cover_art.unwrap(), artist.cover_art.clone().unwrap(), "ar3".into()] {
        assert!(get(&id).body.starts_with(&[0xff, 0xd8, 0xff]), "{id}");
    }
    let r = get(&lib.playlists().unwrap()[0].cover_art.clone().unwrap());
    assert_eq!((r.status, plsync_core::subsonic::error_in(&r.body)), (404, Some("Picture not found".into())));
}

#[test]
fn wrong_songs_and_stats() {
    let lib = demo_library(true);
    let song = lib.playlist("p1", None).unwrap().songs[0].clone();
    assert!(lib.wrong(&song, WrongAction::AnotherFile, None).unwrap().done);
    let err = lib.wrong(&song, WrongAction::AnotherSong, Some("  ")).unwrap_err();
    assert!(err.to_string().contains("Artist - Title"));
    let st = lib.stats().unwrap();
    assert_eq!(st.verdict, "fair");
    assert_eq!(lib.cached_stats().unwrap().value, st);
    assert_eq!(lib.plsync_info().unwrap().kept_playlist, "Kept");
    let without = demo_library(false);
    assert!(matches!(without.wrong(&song, WrongAction::AnotherFile, None), Err(Error::NotConfigured(_))));
}

#[test]
fn bad_plsync_token_is_unauthorized() {
    let http: Arc<dyn Transport> = Arc::new(DemoServer::new());
    let pl = Plsync::new(PlsyncLogin { server: "demo".into(), token: "nope".into() }, http);
    assert!(matches!(pl.info(), Err(Error::Unauthorized(_))));
}

#[test]
fn subsonic_errors_and_offline_scrobbles() {
    let rec = Recorded::new();
    rec.on(Method::Get, "/rest/ping", 200,
           r#"{"subsonic-response":{"status":"failed","version":"1.16.1","error":{"code":40,"message":"Wrong username or password"}}}"#);
    rec.on(Method::Get, "/rest/getPlaylists", 200, r#"{"subsonic-response":{"status":"ok","version":"1.16.1"}}"#);
    let http: Arc<dyn Transport> = Arc::new(rec.clone());
    let nd = Subsonic::new(Credentials::from_password("nas:4533", "me", "pw"), http);
    assert!(matches!(nd.ping(), Err(Error::Unauthorized(m)) if m.contains("Wrong username")));
    assert!(nd.playlists().unwrap().is_empty()); // an empty list may be left out entirely
    let req = &rec.requests()[0];
    assert_eq!(req.query("u").as_deref(), Some("me"));
    assert_eq!(req.query("f").as_deref(), Some("json"));
    assert!(req.query("p").is_none(), "the password is never sent");

    // scrobble while offline: waits in the cache, goes out once Navidrome answers
    let lib = Library::new(nd, None, Arc::new(Cache::in_memory().unwrap()));
    lib.played("s1", 1000);
    assert_eq!(lib.cache().pending_scrobbles(10).unwrap().len(), 1);
    rec.on(Method::Get, "/rest/scrobble", 200, r#"{"subsonic-response":{"status":"ok","version":"1.16.1"}}"#);
    assert_eq!(lib.flush_scrobbles(), 1);
    assert!(lib.cache().pending_scrobbles(10).unwrap().is_empty());
}

#[test]
fn demo_streams_a_wav() {
    let http = DemoServer::new();
    let nd = Subsonic::new(Credentials::from_password("http://demo", USER, "pw"), Arc::new(DemoServer::new()));
    let mut s = http.open(Request::get(nd.stream_url("s001", None, None))).unwrap();
    let mut head = [0u8; 12];
    std::io::Read::read_exact(&mut s.reader, &mut head).unwrap();
    assert_eq!((&head[..4], &head[8..]), (&b"RIFF"[..], &b"WAVE"[..]));
    assert!(s.len.unwrap() > 1_000_000);
    assert_eq!(http.send(Request::get(nd.stream_url("nope", None, None))).unwrap().status, 404);
}

#[test]
fn an_error_page_is_an_error() {
    let http = Bent::new(|req| (call(req) == "getAlbum").then(|| json(502, "<html>Bad gateway</html>")).flatten());
    let lib = library_on(Arc::new(http), false);
    let e = lib.album("al00").unwrap_err().to_string();
    assert!(e.contains("502"), "{e}");
}
