//! A pretend Navidrome + plsync, all in memory: the apps' demo mode (try the app
//! without a server) and the tests of [`crate::library::Library`].
//!
//! Artists, albums, songs and lyrics are invented (`catalog`, `lyrics`), and the
//! music is made on request, nothing is recorded (`tunes`, `band`, `synth`). How
//! each song starts and ends is written down in `tunes`.

use std::cmp::Reverse;
use std::sync::Mutex;

use serde_json::{json, Value};

use crate::error::Result;
use crate::http::{decode, Request, Response, Transport};
use crate::text::fold;

mod band;
mod catalog;
mod lyrics;
mod plsync;
mod state;
mod synth;
mod tunes;
mod wav;

use catalog::{album_json, album_of, albums, artist_json, artist_of, Song, ARTISTS};
use state::State;

pub const USER: &str = "demo";

/// A demo song as a WAV file, by its id (`s000` to `s717`).
pub fn song_file(id: &str) -> Option<Vec<u8>> {
    Song::parse(id).map(|s| s.tune().wav(s.format()))
}

pub struct DemoServer {
    state: Mutex<State>,
}

impl Default for DemoServer {
    fn default() -> Self {
        Self::new()
    }
}

/// An answer with HTTP 200, as Subsonic gives them.
fn ok(body: Value) -> Response {
    let mut v = json!({ "status": "ok", "version": "1.16.1", "type": "demo", "serverVersion": crate::VERSION,
                        "openSubsonic": true });
    if let (Value::Object(o), Value::Object(b)) = (&mut v, body) {
        o.extend(b);
    }
    Response { status: 200, body: json!({ "subsonic-response": v }).to_string().into_bytes() }
}

fn fail(code: u32, message: &str) -> Response {
    let error = json!({ "code": code, "message": message });
    let v = json!({ "subsonic-response": { "status": "failed", "version": "1.16.1", "error": error } });
    Response { status: 200, body: v.to_string().into_bytes() }
}

fn gone(what: &str) -> Response {
    fail(70, &format!("{what} not found"))
}

/// The parameters of a request.
struct Query<'a>(&'a Request);

impl Query<'_> {
    fn text(&self, name: &str) -> String {
        self.0.query(name).unwrap_or_default()
    }

    fn number(&self, name: &str, otherwise: usize) -> usize {
        self.0.query(name).and_then(|v| v.parse().ok()).unwrap_or(otherwise)
    }

    /// Every value of a parameter that may come more than once.
    fn all<T>(&self, name: &str, read: impl Fn(&str) -> Option<T>) -> Vec<T> {
        let query = self.0.url.split_once('?').map_or("", |(_, q)| q);
        let pairs = query.split('&').filter_map(|kv| kv.split_once('='));
        pairs.filter(|(k, _)| *k == name).filter_map(|(_, v)| read(&decode(v))).collect()
    }
}

fn album_list(q: &Query) -> Value {
    let mut list: Vec<(usize, usize)> = albums().collect();
    let of = |&(a, al): &(usize, usize)| &ARTISTS[a].albums[al];
    match q.text("type").as_str() {
        "newest" => list.sort_by_key(|x| Reverse(of(x).added)),
        "recent" => list.sort_by_key(|x| Reverse(of(x).played)),
        "frequent" => list.sort_by_key(|x| Reverse(of(x).plays.iter().sum::<u32>())),
        "random" => fastrand::shuffle(&mut list),
        "starred" => list.retain(|&(a, al)| !album_json(a, al)["starred"].is_null()),
        _ => list.sort_by_key(|x| fold(of(x).name)),
    }
    let page = list.into_iter().skip(q.number("offset", 0)).take(q.number("size", 10).min(500));
    page.map(|(a, al)| album_json(a, al)).collect()
}

/// Artists, albums and songs with every word of the query in them.
fn search(st: &State, q: &Query) -> Value {
    let query = fold(&q.text("query"));
    let hit = |hay: &str| {
        let hay = fold(hay);
        query.split_whitespace().all(|w| hay.contains(w))
    };
    let part = |what: &str| (q.number(&format!("{what}Offset"), 0), q.number(&format!("{what}Count"), 20));
    let (skip, take) = part("artist");
    let artists = (0..ARTISTS.len()).filter(|&a| hit(ARTISTS[a].name)).skip(skip).take(take).map(artist_json);
    let (skip, take) = part("album");
    let named = |&(a, al): &(usize, usize)| hit(&format!("{} {}", ARTISTS[a].name, ARTISTS[a].albums[al].name));
    let albums = albums().filter(named).skip(skip).take(take).map(|(a, al)| album_json(a, al));
    let (skip, take) = part("song");
    let about = |s: &Song| hit(&format!("{} {} {}", s.artist().name, s.title(), s.album().name));
    let songs = st.songs_json(Song::all().filter(about).skip(skip).take(take));
    json!({ "artist": artists.collect::<Value>(), "album": albums.collect::<Value>(), "song": songs })
}

fn artist_info(a: usize) -> Value {
    let similar: Value = ARTISTS[a].similar.iter().map(|&s| artist_json(s)).collect();
    match ARTISTS[a].bio {
        "" => json!({}),
        bio => json!({ "biography": bio, "similarArtist": similar }),
    }
}

/// An artist's songs, most played first. For one of them the server knows none,
/// like many servers without Last.fm.
fn top_songs(st: &State, q: &Query) -> Value {
    let name = q.text("artist");
    let mut songs: Vec<Song> = Song::all().filter(|s| s.artist().name == name && name != "Ksenia Arvo").collect();
    songs.sort_by_key(|s| Reverse(s.plays()));
    songs.truncate(q.number("count", 50));
    if songs.is_empty() {
        json!({})
    } else {
        json!({ "song": st.songs_json(songs) })
    }
}

fn starred(st: &State) -> Value {
    let albums = albums().map(|(a, al)| album_json(a, al)).filter(|v| !v["starred"].is_null());
    let artists = (0..ARTISTS.len()).map(artist_json).filter(|v| !v["starred"].is_null());
    json!({
        "artist": artists.collect::<Value>(), "album": albums.collect::<Value>(),
        "song": st.songs_json(st.starred.keys().filter_map(|id| Song::parse(id))),
    })
}

fn subsonic(st: &mut State, endpoint: &str, q: &Query) -> Response {
    let id = q.text("id");
    let list = |st: &State, id: &str| st.playlists.iter().position(|p| p.id == id);
    match endpoint {
        "ping" | "scrobble" => ok(json!({})),
        "getPlaylists" => {
            let all: Value = (0..st.playlists.len()).map(|i| st.playlist_json(i, false)).collect();
            ok(json!({ "playlists": { "playlist": all } }))
        }
        "getPlaylist" => match list(st, &id) {
            Some(i) => ok(json!({ "playlist": st.playlist_json(i, true) })),
            None => gone("Playlist"),
        },
        "updatePlaylist" => {
            let Some(i) = list(st, &q.text("playlistId")) else { return gone("Playlist") };
            let out = q.all("songIndexToRemove", |v| v.parse().ok());
            match st.change(i, &out, &q.all("songIdToAdd", Song::parse)) {
                true => ok(json!({})),
                false => fail(50, "This isn't your playlist"),
            }
        }
        "createPlaylist" => {
            let i = st.create(q.text("name"), q.all("songId", Song::parse));
            ok(json!({ "playlist": st.playlist_json(i, true) }))
        }
        "getAlbumList2" => ok(json!({ "albumList2": { "album": album_list(q) } })),
        "getAlbum" => match album_of(&id) {
            Some((a, al)) => {
                let mut album = album_json(a, al);
                album["song"] = st.songs_json((0..8).map(|t| Song { a, al, t }));
                ok(json!({ "album": album }))
            }
            None => gone("Album"),
        },
        "getArtists" => {
            let letter = |a: usize| json!({ "name": &ARTISTS[a].name[..1], "artist": [artist_json(a)] });
            let index: Value = (0..ARTISTS.len()).map(letter).collect();
            ok(json!({ "artists": { "ignoredArticles": "The", "index": index } }))
        }
        "getArtist" => match artist_of(&id) {
            Some(a) => {
                let mut artist = artist_json(a);
                artist["album"] = json!([album_json(a, 0), album_json(a, 1)]);
                ok(json!({ "artist": artist }))
            }
            None => gone("Artist"),
        },
        "getArtistInfo2" => match artist_of(&id) {
            Some(a) => ok(json!({ "artistInfo2": artist_info(a) })),
            None => gone("Artist"),
        },
        "getTopSongs" => ok(json!({ "topSongs": top_songs(st, q) })),
        "getLyricsBySongId" => match Song::parse(&id) {
            Some(song) => ok(json!({ "lyricsList": { "structuredLyrics": lyrics::structured(song) } })),
            None => gone("Song"),
        },
        "getLyrics" => {
            let (artist, title) = (q.text("artist"), q.text("title"));
            let text = lyrics::plain(&artist, &title);
            ok(json!({ "lyrics": text.map_or(json!({}), |t| json!({ "artist": artist, "title": title, "value": t })) }))
        }
        "search3" => ok(json!({ "searchResult3": search(st, q) })),
        "getStarred2" => ok(json!({ "starred2": starred(st) })),
        "getRandomSongs" => {
            let mut songs: Vec<Song> = Song::all().collect();
            fastrand::shuffle(&mut songs);
            songs.truncate(q.number("size", 10));
            ok(json!({ "randomSongs": { "song": st.songs_json(songs) } }))
        }
        "star" => {
            st.starred.insert(id, crate::text::iso_utc(crate::cache::now_ms()));
            ok(json!({}))
        }
        "unstar" => {
            st.starred.remove(&id);
            ok(json!({}))
        }
        // Playlists have no picture here: the app makes one from their albums.
        "getCoverArt" => match catalog::cover(&id) {
            Some(jpeg) => Response { status: 200, body: jpeg.to_vec() },
            None => Response { status: 404, ..gone("Picture") },
        },
        _ => fail(0, "Not in the demo"),
    }
}

impl DemoServer {
    pub fn new() -> Self {
        DemoServer { state: Mutex::new(State::new()) }
    }

    fn with<T>(&self, answer: impl FnOnce(&mut State) -> T) -> T {
        let mut st = self.state.lock().unwrap_or_else(|p| p.into_inner());
        st.scan();
        answer(&mut st)
    }
}

impl Transport for DemoServer {
    fn send(&self, req: Request) -> Result<Response> {
        let path = req.path();
        if let Some((_, endpoint)) = path.split_once("/rest/") {
            let endpoint = endpoint.trim_end_matches(".view");
            let q = Query(&req);
            if endpoint == "stream" {
                // Takes a moment: without the lock, so that others needn't wait.
                let song = song_file(&q.text("id"));
                return Ok(song
                    .map_or_else(|| Response { status: 404, ..gone("Song") }, |body| Response { status: 200, body }));
            }
            return Ok(self.with(|st| subsonic(st, endpoint, &q)));
        }
        let error =
            |status, detail: &str| Response { status, body: json!({ "detail": detail }).to_string().into_bytes() };
        let Some((_, call)) = path.split_once("/api/client/v1/") else { return Ok(error(404, "Not Found")) };
        let token = |(k, v): &(String, String)| k.eq_ignore_ascii_case("authorization") && v.starts_with("Bearer pls_");
        if !req.headers.iter().any(token) {
            return Ok(error(401, "unauthorized"));
        }
        let body: Value = req.body.as_deref().and_then(|b| serde_json::from_slice(b).ok()).unwrap_or(Value::Null);
        Ok(self.with(|st| plsync::handle(st, call, &body)))
    }
}

#[cfg(test)]
mod tests;
