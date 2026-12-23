//! The bridge on the demo library.

use std::path::PathBuf;
use std::sync::Arc;

use plsync_core::cache::Cache;
use plsync_core::models::Song;
use plsync_core::plsync::PlsyncLogin;
use plsync_core::subsonic::Credentials;

use crate::error::R;
use crate::login::{open_cache, plsync_from_form, Found};
use crate::*;

/// A folder of its own for each test.
fn folder(name: &str) -> PathBuf {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
    std::env::temp_dir().join(format!("plsync-bridge-{name}-{}-{now}", std::process::id()))
}

fn demo() -> Arc<Client> {
    Client::demo(folder("demo").to_string_lossy().into_owned()).expect("demo client")
}

fn named(c: &Client, name: &str) -> PlaylistInfo {
    let list = c.playlists().unwrap().into_iter().find(|p| p.name.starts_with(name)).expect("a playlist");
    c.playlist(list.id, list.changed).unwrap()
}

#[test]
fn demo_library_browses_and_plays() {
    let c = demo();
    assert!(c.is_demo() && c.has_plsync());
    assert!(c.cached_playlists().is_none());
    let lists = c.playlists().expect("playlists");
    assert_eq!(c.cached_playlists().unwrap(), lists);
    let kinds: Vec<_> = lists.iter().map(|p| p.kind).collect();
    for kind in
        [PlaylistKind::Own, PlaylistKind::Discover, PlaylistKind::Kept, PlaylistKind::Plsync, PlaylistKind::Shared]
    {
        assert!(kinds.contains(&kind), "{kind:?} in {kinds:?}");
    }
    let full = named(&c, "Road trip");
    assert_eq!(full.songs.len() as u32, full.song_count);
    assert_eq!(c.cached_playlist(full.id.clone()).unwrap(), full);
    let song = &full.songs[0];
    // a demo song's stream is served from memory: a real audio file
    let bytes = c.fetch(c.stream_url(song.id.clone(), None)).expect("stream");
    assert_eq!(bytes.len() as u64, song.size.unwrap());
    // a track survives the round trip through Kotlin
    assert_eq!(Track::from(&Song::from(song)), *song);
    assert!(song.created.is_some() && song.play_count == Some(37));
}

#[test]
fn artists_albums_search_and_lyrics() {
    let c = demo();
    let artists = c.artists().unwrap();
    assert_eq!(c.cached_artists().unwrap(), artists);
    let page = c.artist(artists[0].id.clone()).unwrap();
    assert_eq!((page.artist.name.as_str(), page.albums.len(), page.top_songs.len()), ("Copper Lanes", 2, 10));
    assert!(page.bio.is_some() && !page.similar.is_empty());
    let albums = c.albums(AlbumSort::ByName, 5000).unwrap();
    assert_eq!((albums.len(), c.cached_albums(AlbumSort::ByName).unwrap() == albums), (16, true));
    let hits = c.search("satellite".into()).unwrap();
    assert_eq!((hits.artists.len(), hits.albums.len(), hits.songs.len()), (0, 1, 9));
    let song = hits.songs.iter().find(|s| s.title == "Satellite").unwrap();
    let l = c.lyrics(song.clone()).unwrap().unwrap();
    assert!(l.synced && l.lines[1].start_ms.is_some() && l.lines[0].text.is_empty());
    assert_eq!(c.random_songs(7).unwrap().len(), 7);
}

#[test]
fn hearts() {
    let c = demo();
    let loved = c.starred_songs().unwrap();
    assert!(loved.len() > 5 && loved.iter().all(|t| t.starred));
    c.star(loved[0].id.clone(), false).unwrap();
    assert_eq!(c.cached_starred_songs().unwrap(), loved[1..]);
    c.star(loved[0].id.clone(), true).unwrap();
    assert_eq!(c.starred_songs().unwrap()[0].id, loved[0].id);
}

#[test]
fn songs_in_and_out_of_playlists() {
    let c = demo();
    let song = named(&c, "Discover").songs[0].clone();
    let targets = c.save_targets(song.clone()).unwrap();
    assert_eq!(targets.len(), 7);
    assert!(targets.iter().all(|t| t.can_add == t.note.is_none()), "{targets:?}");
    let vinyl = targets.iter().find(|t| t.name.starts_with("Vinyl")).unwrap();
    let r = c.add_to_playlist(vinyl.playlist_id.clone(), vec![song.clone()]).unwrap();
    assert_eq!((r.changed, r.done, r.reload_after_s), (1, true, 2));
    let now = c.cached_playlist(vinyl.playlist_id.clone()).unwrap();
    assert!(now.can_edit && now.songs.last() == Some(&song));
    let r = c.remove_from_playlist(now.id.clone(), song.clone(), now.song_count - 1).unwrap();
    assert_eq!((r.changed, c.cached_playlist(now.id).unwrap().song_count), (1, vinyl.song_count));
    // Not into these, and the reason is a sentence to show.
    let e = c.save_to_playlist(song.clone(), named(&c, "Discover").id).unwrap_err();
    assert_eq!(e.to_string(), "This playlist fills itself. You can only take songs out.");
    let anna = named(&c, "Rainy");
    assert_eq!((anna.can_edit, anna.edit_note.as_deref()), (false, Some("Belongs to anna.")));

    let new = c.create_playlist("Morning run".into()).unwrap();
    assert_eq!((new.kind, new.can_edit, new.song_count), (PlaylistKind::Own, true, 0));
    let r = c.save_to_playlist(song, new.id).unwrap();
    assert_eq!(r.message, "Added to “Morning run”.");
}

#[test]
fn pictures() {
    let c = demo();
    let list = named(&c, "Road trip");
    let song = list.songs[0].clone();
    let jpeg = c.fetch(c.cover_url(song.cover_art.unwrap(), 300)).unwrap();
    assert!(jpeg.starts_with(&[0xff, 0xd8]));
    // The app makes a playlist's picture itself: it has to hear that there is none.
    let e = c.fetch(c.cover_url(list.cover_art.unwrap(), 300)).unwrap_err();
    assert!(matches!(e, CoreError::Server(ref m) if m == "Picture not found"), "{e}");
}

#[test]
fn keep_a_discover_song_and_read_stats() {
    let c = demo();
    let song = named(&c, "Discover").songs[1].clone();
    assert!(c.marks(vec![song.clone()]).unwrap()[&song.id].can_keep);
    assert!(!c.keep(song.clone()).unwrap().message.is_empty());
    assert!(c.marks(vec![song.clone()]).unwrap()[&song.id].kept);
    assert!(!c.stats().unwrap().verdict.is_empty());
}

#[test]
fn saved_login_resumes_without_the_password() {
    let c = demo();
    let saved = c.saved_login();
    assert_eq!(saved.navidrome_url, DEMO_SERVER);
    assert!(!saved.token.is_empty() && !saved.salt.is_empty());
    let again = Client::resume(saved.clone(), folder("resume").to_string_lossy().into_owned()).unwrap();
    assert!(again.is_demo());
    assert_eq!(again.saved_login(), saved);
    assert!(!again.playlists().unwrap().is_empty());
}

#[test]
fn every_account_has_its_own_cache() {
    let dir = folder("cache");
    let path = dir.to_string_lossy().into_owned();
    let account = |user: &str| Credentials::from_password("nas:4533", user, "pw");
    // The one file of older versions, with a play that was made offline.
    std::fs::create_dir_all(&dir).unwrap();
    let old = Cache::open(&dir.join("plsync-core.sqlite")).unwrap();
    old.queue_scrobble("s1", 1).unwrap();
    drop(old);
    let waiting = |c: &Cache| c.pending_scrobbles(5).unwrap().len();
    // Somebody new signs in: it isn't theirs.
    assert_eq!(waiting(&open_cache(&path, &account("anna"), Found::Leave).unwrap()), 0);
    // The saved sign-in goes on with it.
    assert_eq!(waiting(&open_cache(&path, &account("me"), Found::TakeOver).unwrap()), 1);
    assert!(!dir.join("plsync-core.sqlite").exists());
    assert_eq!(waiting(&open_cache(&path, &account("me"), Found::TakeOver).unwrap()), 1);
    assert_eq!(waiting(&open_cache(&path, &account("anna"), Found::TakeOver).unwrap()), 0);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn wrong_song_sends_the_choice_and_the_replacement() {
    let c = demo();
    let song = named(&c, "Discover").songs[0].clone();
    let a = c.wrong(song.clone(), WrongKind::AnotherSong, Some("Night Ferry - Neon Rain".into())).unwrap();
    assert!(a.message.contains("Night Ferry - Neon Rain"), "{}", a.message);
    let a = c.wrong(song.clone(), WrongKind::AnotherFile, None).unwrap();
    assert!(a.message.contains("another file"), "{}", a.message);
    // another song needs a name
    assert!(matches!(c.wrong(song, WrongKind::AnotherSong, Some("  ".into())), Err(CoreError::Server(_))));
}

#[test]
fn half_a_plsync_login_is_pointed_out() {
    let url = || Some("http://plsync.local:8080".to_string());
    let token = || Some("pls_abc".to_string());
    let msg = |r: R<Option<PlsyncLogin>>| r.expect_err("an error").to_string();
    assert!(msg(plsync_from_form(url(), None)).contains("app token"));
    assert!(msg(plsync_from_form(url(), Some("  ".into()))).contains("app token"));
    assert!(msg(plsync_from_form(None, token())).contains("address"));
    assert_eq!(plsync_from_form(None, Some(String::new())).unwrap(), None);
    let both = plsync_from_form(url(), token()).unwrap().expect("a login");
    assert_eq!((both.server.as_str(), both.token.as_str()), ("http://plsync.local:8080", "pls_abc"));
    // Adding plsync keeps a Navidrome sign-in, never the demo library's.
    let saved = demo().saved_login();
    let e = Client::with_plsync(saved, url(), token(), folder("plsync").to_string_lossy().into_owned())
        .err()
        .expect("refused");
    assert!(e.to_string().contains("Navidrome"));
}

#[test]
fn errors_keep_their_sentence() {
    let e: CoreError = plsync_core::Error::Network("music.example".into()).into();
    assert!(matches!(e, CoreError::Offline(ref m) if m.contains("music.example")));
    let e: CoreError = plsync_core::Error::Server { status: 422, message: "Give the playlist a name.".into() }.into();
    assert_eq!(e.to_string(), "Give the playlist a name.");
}
