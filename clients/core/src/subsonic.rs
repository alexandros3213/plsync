//! Navidrome through the (Open)Subsonic API, JSON answers.
//!
//! Sign-in uses Subsonic token auth: `t = md5(password + salt)`. The apps keep
//! only the salt and token ([`Credentials`]), never the password.

use std::sync::Arc;

use md5::{Digest, Md5};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::error::{Error, Result};
use crate::http::{encode_query, normalize_base, Request, Transport};
use crate::models::{Album, AlbumList, Artist, ArtistInfo, LyricLine, Lyrics, Playlist, SearchResults, Song};

pub const API_VERSION: &str = "1.16.1";
/// `getAlbumList2` gives at most this many albums per call.
pub const ALBUM_PAGE: u32 = 500;

/// What is stored to sign in again: user name, salt and token (not the password).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Credentials {
    pub server: String,
    pub username: String,
    pub salt: String,
    pub token: String,
}

impl Credentials {
    /// Hash the password at once; it is not kept.
    pub fn from_password(server: &str, username: &str, password: &str) -> Self {
        let salt: String = (0..12).map(|_| fastrand::alphanumeric()).collect();
        Credentials {
            server: normalize_base(server),
            username: username.trim().to_string(),
            token: token_for(password, &salt),
            salt,
        }
    }

    /// A short name for this account (server and user), e.g. for its cache file.
    pub fn account_key(&self) -> String {
        let mut key = md5_hex(&[&self.server, "\n", &self.username.to_lowercase()]);
        key.truncate(12);
        key
    }
}

fn md5_hex(parts: &[&str]) -> String {
    let mut h = Md5::new();
    parts.iter().for_each(|p| h.update(p.as_bytes()));
    h.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

/// Subsonic's `t`: hex md5 of password + salt.
pub fn token_for(password: &str, salt: &str) -> String {
    md5_hex(&[password, salt])
}

/// The error in an answer that should have been a picture or a song: servers
/// send those as text, often with HTTP 200.
pub fn error_in(body: &[u8]) -> Option<String> {
    if body.iter().find(|b| !b.is_ascii_whitespace()) != Some(&b'{') {
        return None;
    }
    let v: Value = serde_json::from_slice(body).ok()?;
    let e = v.pointer("/subsonic-response/error")?;
    Some(e.get("message").and_then(Value::as_str).unwrap_or("the server has no such file").to_string())
}

/// One version of a song's lyrics in a `getLyricsBySongId` answer.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct StructuredLyrics {
    pub lang: Option<String>,
    pub synced: bool,
    /// Milliseconds; positive: the lines come sooner.
    pub offset: i64,
    pub line: Vec<StructuredLine>,
}

#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct StructuredLine {
    /// Milliseconds into the song (synced lyrics only).
    pub start: Option<i64>,
    pub value: String,
}

impl From<StructuredLyrics> for Lyrics {
    fn from(s: StructuredLyrics) -> Self {
        let synced = s.synced && s.line.iter().all(|l| l.start.is_some());
        let line = |l: StructuredLine| LyricLine {
            start_ms: l.start.filter(|_| synced).map(|t| (t - s.offset).max(0) as u64),
            text: l.value.trim().to_string(),
        };
        let mut lines: Vec<LyricLine> = s.line.into_iter().map(line).collect();
        lines.sort_by_key(|l| l.start_ms); // in the order they are sung (plain text stays as it is)
        Lyrics { synced, lines }
    }
}

/// A connection to one Navidrome server.
#[derive(Clone)]
pub struct Subsonic {
    creds: Credentials,
    http: Arc<dyn Transport>,
}

impl Subsonic {
    pub fn new(creds: Credentials, http: Arc<dyn Transport>) -> Self {
        Subsonic { creds, http }
    }

    pub fn credentials(&self) -> &Credentials {
        &self.creds
    }

    fn auth(&self) -> Vec<(&'static str, String)> {
        vec![
            ("u", self.creds.username.clone()),
            ("t", self.creds.token.clone()),
            ("s", self.creds.salt.clone()),
            ("v", API_VERSION.to_string()),
            ("c", crate::CLIENT_NAME.to_string()),
            ("f", "json".to_string()),
        ]
    }

    /// `<server>/rest/<endpoint>?<auth>&<params>`. Also for stream and cover URLs.
    pub fn url(&self, endpoint: &str, params: &[(&str, String)]) -> String {
        let mut all = self.auth();
        all.extend(params.iter().cloned());
        format!("{}/rest/{endpoint}?{}", self.creds.server, encode_query(&all))
    }

    /// Call an endpoint; returns the `subsonic-response` object.
    pub fn call(&self, endpoint: &str, params: &[(&str, String)]) -> Result<Value> {
        let resp = self.http.send(Request::get(self.url(endpoint, params)))?;
        if resp.status == 401 || resp.status == 403 {
            return Err(Error::Unauthorized("Navidrome refused the user name or password".into()));
        }
        let mut v: Value = serde_json::from_slice(&resp.body)
            .map_err(|e| Error::decode(&format!("Navidrome {endpoint} (HTTP {})", resp.status), e))?;
        let body = v.get_mut("subsonic-response").map(Value::take).ok_or_else(|| {
            Error::Decode(format!("Navidrome {endpoint}: no subsonic-response (is this a Subsonic server?)"))
        })?;
        if body.get("status").and_then(Value::as_str) != Some("ok") {
            let code = body.pointer("/error/code").and_then(Value::as_u64).unwrap_or(0);
            let msg = body.pointer("/error/message").and_then(Value::as_str).unwrap_or("error").to_string();
            return Err(match code {
                40 | 41 | 44 => Error::Unauthorized(msg),
                70 => Error::Server { status: 404, message: msg },
                _ => Error::Server { status: 400, message: msg },
            });
        }
        Ok(body)
    }

    fn get<T: DeserializeOwned + Default>(
        &self,
        endpoint: &str,
        params: &[(&str, String)],
        pointer: &str,
    ) -> Result<T> {
        let body = self.call(endpoint, params)?;
        match body.pointer(pointer) {
            None | Some(Value::Null) => Ok(T::default()),
            Some(v) => T::deserialize(v).map_err(|e| Error::decode(&format!("Navidrome {endpoint}"), e)),
        }
    }

    // -- reading ---------------------------------------------------------------------------

    /// Checks the address and sign-in; returns the server's name and version.
    pub fn ping(&self) -> Result<String> {
        let b = self.call("ping", &[])?;
        let kind = b.get("type").and_then(Value::as_str).unwrap_or("Subsonic");
        let ver = b.get("serverVersion").and_then(Value::as_str).unwrap_or("");
        Ok(format!("{kind} {ver}").trim().to_string())
    }

    pub fn playlists(&self) -> Result<Vec<Playlist>> {
        self.get("getPlaylists", &[], "/playlists/playlist")
    }

    /// One playlist with its songs.
    pub fn playlist(&self, id: &str) -> Result<Playlist> {
        self.get("getPlaylist", &[("id", id.to_string())], "/playlist")
    }

    /// One page of albums: at most [`ALBUM_PAGE`], from `offset` on.
    pub fn albums(&self, list: AlbumList, size: u32, offset: u32) -> Result<Vec<Album>> {
        self.get(
            "getAlbumList2",
            &[
                ("type", list.as_param().into()),
                ("size", size.min(ALBUM_PAGE).to_string()),
                ("offset", offset.to_string()),
            ],
            "/albumList2/album",
        )
    }

    /// One album with its songs.
    pub fn album(&self, id: &str) -> Result<Album> {
        self.get("getAlbum", &[("id", id.to_string())], "/album")
    }

    /// Every artist, as one flat list (Subsonic groups them by first letter).
    pub fn artists(&self) -> Result<Vec<Artist>> {
        #[derive(Default, Deserialize)]
        #[serde(default)]
        struct Letter {
            artist: Vec<Artist>,
        }
        let letters: Vec<Letter> = self.get("getArtists", &[], "/artists/index")?;
        Ok(letters.into_iter().flat_map(|l| l.artist).collect())
    }

    /// One artist with their albums.
    pub fn artist(&self, id: &str) -> Result<Artist> {
        self.get("getArtist", &[("id", id.to_string())], "/artist")
    }

    /// The artist's best known songs. Many servers answer an empty list without Last.fm.
    pub fn top_songs(&self, artist: &str, count: u32) -> Result<Vec<Song>> {
        self.get("getTopSongs", &[("artist", artist.to_string()), ("count", count.to_string())], "/topSongs/song")
    }

    /// Biography and similar artists (only those in the library).
    pub fn artist_info(&self, id: &str, similar: u32) -> Result<ArtistInfo> {
        self.get(
            "getArtistInfo2",
            &[("id", id.to_string()), ("count", similar.to_string()), ("includeNotPresent", "false".to_string())],
            "/artistInfo2",
        )
    }

    pub fn search(&self, query: &str, artists: u32, albums: u32, songs: u32) -> Result<SearchResults> {
        self.get(
            "search3",
            &[
                ("query", query.to_string()),
                ("artistCount", artists.to_string()),
                ("albumCount", albums.to_string()),
                ("songCount", songs.to_string()),
            ],
            "/searchResult3",
        )
    }

    pub fn starred(&self) -> Result<SearchResults> {
        self.get("getStarred2", &[], "/starred2")
    }

    pub fn random_songs(&self, size: u32) -> Result<Vec<Song>> {
        self.get("getRandomSongs", &[("size", size.min(500).to_string())], "/randomSongs/song")
    }

    /// OpenSubsonic `getLyricsBySongId`: every version of the lyrics the server has.
    pub fn lyrics_by_id(&self, song_id: &str) -> Result<Vec<StructuredLyrics>> {
        self.get("getLyricsBySongId", &[("id", song_id.to_string())], "/lyricsList/structuredLyrics")
    }

    /// Subsonic's old `getLyrics`: plain text, found by artist and title.
    pub fn lyrics_by_name(&self, artist: &str, title: &str) -> Result<Option<String>> {
        self.get("getLyrics", &[("artist", artist.to_string()), ("title", title.to_string())], "/lyrics/value")
    }

    // -- URLs for the player -----------------------------------------------------------------

    /// The audio. `max_kbps`/`format` ask Navidrome to transcode (e.g. on mobile data);
    /// leave both out for the original file (FLAC stays FLAC).
    pub fn stream_url(&self, song_id: &str, max_kbps: Option<u32>, format: Option<&str>) -> String {
        let mut p = vec![("id", song_id.to_string())];
        if let Some(k) = max_kbps {
            p.push(("maxBitRate", k.to_string()));
        }
        if let Some(f) = format {
            p.push(("format", f.to_string()));
        }
        self.url("stream", &p)
    }

    pub fn cover_url(&self, cover_id: &str, size: u32) -> String {
        self.url("getCoverArt", &[("id", cover_id.to_string()), ("size", size.to_string())])
    }

    // -- changing --------------------------------------------------------------------------------

    pub fn add_to_playlist(&self, playlist_id: &str, song_ids: &[&str]) -> Result<()> {
        let mut p = vec![("playlistId", playlist_id.to_string())];
        p.extend(song_ids.iter().map(|s| ("songIdToAdd", s.to_string())));
        self.call("updatePlaylist", &p).map(|_| ())
    }

    /// Remove songs by their positions (0-based) in the playlist.
    pub fn remove_from_playlist(&self, playlist_id: &str, indexes: &[u32]) -> Result<()> {
        let mut p = vec![("playlistId", playlist_id.to_string())];
        p.extend(indexes.iter().map(|i| ("songIndexToRemove", i.to_string())));
        self.call("updatePlaylist", &p).map(|_| ())
    }

    /// A new playlist, empty or with these songs. Servers before API 1.14 don't
    /// send it back: then it is the newest one with that name in the list.
    pub fn create_playlist(&self, name: &str, song_ids: &[&str]) -> Result<Playlist> {
        let mut p = vec![("name", name.to_string())];
        p.extend(song_ids.iter().map(|s| ("songId", s.to_string())));
        let body = self.call("createPlaylist", &p)?;
        let sent = body.get("playlist").and_then(|v| Playlist::deserialize(v).ok()).filter(|p| !p.id.is_empty());
        if let Some(new) = sent {
            return Ok(new);
        }
        let mut same: Vec<Playlist> = self.playlists()?.into_iter().filter(|p| p.name == name).collect();
        same.sort_by(|a, b| a.created.cmp(&b.created));
        same.pop().ok_or_else(|| Error::Decode("Navidrome createPlaylist: the new playlist isn't in the list".into()))
    }

    pub fn star(&self, id: &str, on: bool) -> Result<()> {
        self.call(if on { "star" } else { "unstar" }, &[("id", id.to_string())]).map(|_| ())
    }

    /// `submission == false`: "now playing"; true: played (at `time_ms`, Unix ms).
    pub fn scrobble(&self, id: &str, time_ms: u64, submission: bool) -> Result<()> {
        self.call(
            "scrobble",
            &[("id", id.to_string()), ("time", time_ms.to_string()), ("submission", submission.to_string())],
        )
        .map(|_| ())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_matches_the_subsonic_example() {
        // From the Subsonic API docs: password "sesame", salt "c19b2d".
        assert_eq!(token_for("sesame", "c19b2d"), "26719a1196d2a940705a59634eb18eab");
    }

    #[test]
    fn credentials_drop_the_password() {
        let c = Credentials::from_password("nas:4533/", " me ", "sesame");
        assert_eq!(c.server, "http://nas:4533");
        assert_eq!(c.username, "me");
        assert_eq!(c.token, token_for("sesame", &c.salt));
        assert!(!serde_json::to_string(&c).unwrap().contains("sesame"));
    }

    #[test]
    fn every_account_has_its_own_key() {
        let key = |server: &str, user: &str| Credentials::from_password(server, user, "pw").account_key();
        assert_eq!(key("nas:4533", "me"), key("http://nas:4533/", "Me"));
        assert_ne!(key("nas:4533", "me"), key("nas:4533", "anna"));
        assert_ne!(key("nas:4533", "me"), key("pi:4533", "me"));
        assert_eq!(key("nas:4533", "me").len(), 12);
    }

    #[test]
    fn a_missing_cover_is_an_error_not_a_picture() {
        let body = br#"{"subsonic-response":{"status":"failed","version":"1.16.1","error":{"code":70,"message":"Artwork not found"}}}"#;
        assert_eq!(error_in(body).as_deref(), Some("Artwork not found"));
        assert_eq!(error_in(b"\xff\xd8\xff\xe0 a picture"), None);
        assert_eq!(error_in(b"{ not an answer }"), None);
    }
}
