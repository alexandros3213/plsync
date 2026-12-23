//! plsync's side of the demo: its client API v1, as version 4.4 answers it.

use serde_json::{json, Value};

use super::catalog::Song;
use super::state::{State, DISCOVER, IMPORTED, KEPT, SMART, WRONG};
use crate::http::Response;
use crate::plsync::EDIT_BATCH;

/// How long the demo's Navidrome takes to read a changed file.
pub const SCAN_S: u64 = 2;

fn answer(status: u16, body: Value) -> Response {
    Response { status, body: body.to_string().into_bytes() }
}

fn no(status: u16, detail: &str) -> Response {
    answer(status, json!({ "detail": detail }))
}

/// The song a request means: by Navidrome's id, or by plsync's own.
fn song_of(v: &Value) -> Option<Song> {
    let text = |k: &str| v.get(k).and_then(Value::as_str);
    Song::parse(text("navidrome_id").or_else(|| text("id")?.strip_prefix("dz:"))?)
}

fn songs_in(body: &Value) -> Vec<Value> {
    body.get("songs").and_then(Value::as_array).cloned().unwrap_or_default()
}

/// What plsync knows about a song. Glass Orchard is from your own CDs: nothing.
fn info(st: &State, song: Song) -> Value {
    if (song.a, song.al) == (3, 1) {
        return Value::Null;
    }
    let (id, f) = (song.id(), song.format());
    let kept = st.playlist(KEPT).file_songs().contains(&song);
    let discover = !kept && st.playlist(DISCOVER).file_songs().contains(&song);
    json!({
        "id": format!("dz:{id}"), "title": song.title(), "status": "done", "kept": kept, "discover": discover,
        "quality": format!("WAV {}-bit {} kHz", f.bits, f.rate as f32 / 1000.0), "file": format!("Library/{}", song.path()),
        "suspect": (id == "s604").then_some("it is 41 s longer than the song (another version?)"),
        "playlists": if discover { json!([{ "id": "discovery-51", "name": DISCOVER, "kind": "discovery" }]) } else { json!([]) },
    })
}

/// The playlists that come from files: Navidrome's id, name, kind, plsync's id,
/// takes songs, gives songs, and why not.
fn editable(st: &State) -> Value {
    let list = |name: &str, kind: &str, id: &str, add: bool, remove: bool, note: &str| {
        let navidrome_id = (kind == "plsync").then(|| st.playlist(name).id.clone());
        json!({ "navidrome_id": navidrome_id, "name": name, "kind": kind, "id": id, "add": add, "remove": remove, "note": note })
    };
    json!({ "playlists": [
        list(DISCOVER, "plsync", "discovery-51", false, true, "This playlist fills itself. You can only take songs out."),
        list(KEPT, "plsync", "kept", true, true, ""),
        list(IMPORTED, "file", "file:Vinyl rips.m3u", true, true, ""),
        list(SMART, "smart", "file:Most played.nsp", false, false, "This playlist fills itself by rules."),
    ] })
}

fn edit(st: &mut State, body: &Value) -> Response {
    let add = body.get("action").and_then(Value::as_str) == Some("add");
    let name = match (body.pointer("/playlist/id").and_then(Value::as_str), add) {
        (Some("kept"), _) => KEPT,
        (Some("file:Vinyl rips.m3u"), _) => IMPORTED,
        (Some("discovery-51"), false) => DISCOVER,
        (Some("discovery-51" | "file:Most played.nsp"), _) => return no(422, "This playlist fills itself."),
        _ => return no(404, "plsync doesn't know this playlist."),
    };
    let named = songs_in(body);
    if named.len() > EDIT_BATCH {
        return no(422, "At most 500 songs at once.");
    }
    let mut songs = st.playlist(name).file_songs().clone();
    let mut changed = 0;
    for v in named {
        let Some(song) = song_of(&v) else { return no(404, "plsync doesn't know this song.") };
        if add {
            // Kept has each song once; a file takes what it gets.
            if name != KEPT || !songs.contains(&song) {
                songs.push(song);
                changed += 1;
            }
            continue;
        }
        let at = v.get("position").and_then(Value::as_u64).map(|p| p as usize).filter(|&p| songs.get(p) == Some(&song));
        if let Some(i) = at.or_else(|| songs.iter().position(|s| *s == song)) {
            songs.remove(i);
            changed += 1;
        }
    }
    st.write_file(name, songs);
    let what = if add { "Added to" } else { "Removed from" };
    answer(
        200,
        json!({ "done": true, "message": format!("{what} “{name}”."), "changed": changed, "reload_after_s": SCAN_S }),
    )
}

fn keep(st: &mut State, body: &Value) -> Response {
    let Some(song) = body.get("song").and_then(song_of) else { return no(404, "plsync doesn't know this song.") };
    let mut kept = st.playlist(KEPT).file_songs().clone();
    if !kept.contains(&song) {
        kept.push(song);
        st.write_file(KEPT, kept);
    }
    answer(200, json!({ "done": true, "message": "Kept: it stays and joins your library", "song": info(st, song) }))
}

pub fn handle(st: &mut State, path: &str, body: &Value) -> Response {
    let ok = |v: Value| answer(200, v);
    match path {
        "info" => ok(json!({
            "plsync": "4.4.0", "api": 1, "schema": 14, "navidrome_url": "http://demo", "sync_running": false,
            "features": ["keep", "wrong", "wrong.another_song", "lookup", "stats", "mascot", "sharing", "search", "progress",
                         "file_playlists", "playlist_edit"],
            "wrong_playlist": WRONG, "kept_playlist": KEPT,
        })),
        "playlists" => ok(json!([
            { "id": "discovery-51", "name": DISCOVER, "kind": "discovery", "songs": st.playlist(DISCOVER).file_songs().len(),
              "share": true, "m3u": format!("{DISCOVER}.m3u8"), "discover": true },
            { "id": "kept", "name": KEPT, "kind": "kept", "songs": st.playlist(KEPT).file_songs().len(),
              "share": true, "m3u": "Kept.m3u8", "discover": false },
        ])),
        "file-playlists" => ok(json!({ "names": [IMPORTED] })),
        "editable-playlists" => ok(editable(st)),
        "playlist-edit" => edit(st, body),
        "lookup" => ok(songs_in(body).iter().map(|v| song_of(v).map_or(Value::Null, |s| info(st, s))).collect()),
        "keep" => keep(st, body),
        "wrong" => {
            let named = body.get("replacement").and_then(Value::as_str).unwrap_or("").trim();
            let message = match body.get("action").and_then(Value::as_str) {
                Some("another_song") => format!("Looking for “{named}” to put in its place"),
                _ => "Searching for another file of this song".to_string(),
            };
            ok(json!({ "done": true, "message": message }))
        }
        "search" => ok(json!({ "id": "dz:x", "query": "demo", "peers": 3, "files": 2, "results": [
            { "username": "tapehead", "filename": "Music\\Night Ferry\\Harbour Lights\\02 - Neon Rain.flac",
              "quality": "FLAC 16-bit 44.1 kHz", "ok": true, "reason": null },
            { "username": "lofi_lou", "filename": "mp3\\Night Ferry - Neon Rain (live).mp3",
              "quality": "MP3 192k", "ok": false, "reason": "below your quality floor" },
        ] })),
        "pick" => ok(json!({ "done": true, "message": "Downloading that file" })),
        "stats" => ok(json!({
            "downloaded": 812, "uploaded": 640, "uploaded_bytes": 18_400_000_000u64, "people_served": 211,
            "shared_files": 9120, "shared_folders": 640, "ratio": 0.79,
            "top_shared": [
                { "name": "Night Ferry – Neon Rain", "file": "Night Ferry/Harbour Lights/02 - Neon Rain.flac", "times": 31 },
                { "name": "Mara Velde – Satellite", "file": null, "times": 18 },
                { "name": "Paper Lantern Club – Midnight Bus", "file": null, "times": 12 },
            ],
            "top_peers": [{ "user": "tapehead", "songs": 40 }, { "user": "vinyl_owl", "songs": 22 }],
            "since": "2026-11-02T09:00:00Z", "verdict": "fair",
            "mascot": { "verdict": "fair", "text": "Fair trade. Keep the share folder open and we're square.", "leech": null },
        })),
        "mascot/event" => ok(json!({ "leech_shown": 1, "leech_off": false })),
        "progress" => ok(json!({ "running": false, "phase": null, "step": null, "done": null, "total": null })),
        _ => no(404, "Not Found"),
    }
}
