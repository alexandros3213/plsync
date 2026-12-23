//! plsync's client API v1 (`docs/client-api.md`), with an app token.

use std::sync::Arc;

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::error::{Error, Result};
use crate::http::{normalize_base, Request, Transport};
use crate::models::{
    ActionAnswer, EditAnswer, EditablePlaylist, PlsyncInfo, PlsyncPlaylist, SongInfo, SongRef, SoulseekSearch,
    SoulseekStats, SyncProgress, WrongAction,
};

/// The API version these calls are written for.
pub const API: u32 = 1;
/// `lookup` takes at most this many songs per call.
pub const LOOKUP_BATCH: usize = 500;
/// `playlist-edit` too.
pub const EDIT_BATCH: usize = 500;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlsyncLogin {
    pub server: String,
    /// `pls_…`, made under Settings → Apps.
    pub token: String,
}

#[derive(Clone)]
pub struct Plsync {
    login: PlsyncLogin,
    http: Arc<dyn Transport>,
}

impl Plsync {
    pub fn new(login: PlsyncLogin, http: Arc<dyn Transport>) -> Self {
        let login = PlsyncLogin { server: normalize_base(&login.server), token: login.token.trim().to_string() };
        Plsync { login, http }
    }

    pub fn login(&self) -> &PlsyncLogin {
        &self.login
    }

    fn url(&self, path: &str) -> String {
        format!("{}/api/client/v{API}/{path}", self.login.server)
    }

    fn send<T: DeserializeOwned>(&self, req: Request) -> Result<T> {
        let what = req.path().rsplit('/').next().unwrap_or("").to_string();
        let resp = self.http.send(req.header("Authorization", format!("Bearer {}", self.login.token)))?;
        match resp.status {
            200..=299 => serde_json::from_slice(&resp.body).map_err(|e| Error::decode(&format!("plsync {what}"), e)),
            401 => Err(Error::Unauthorized("plsync refused the app token (made under Settings → Apps)".into())),
            status => {
                // FastAPI: {"detail": "a sentence"} (or a list of validation errors)
                let detail = serde_json::from_slice::<Value>(&resp.body).ok().and_then(|v| match v.get("detail") {
                    Some(Value::String(s)) => Some(s.clone()),
                    Some(other) => Some(other.to_string()),
                    None => None,
                });
                Err(Error::Server { status, message: detail.unwrap_or_else(|| format!("plsync answered {status}")) })
            }
        }
    }

    fn get<T: DeserializeOwned>(&self, path: &str) -> Result<T> {
        self.send(Request::get(self.url(path)))
    }

    fn post<T: DeserializeOwned>(&self, path: &str, body: &Value) -> Result<T> {
        self.send(Request::post_json(self.url(path), body)?)
    }

    pub fn info(&self) -> Result<PlsyncInfo> {
        self.get("info")
    }

    pub fn playlists(&self) -> Result<Vec<PlsyncPlaylist>> {
        self.get("playlists")
    }

    /// Names of the playlists Navidrome imports from files in the music folder
    /// (feature `file_playlists`, plsync 4.3.1).
    pub fn file_playlists(&self) -> Result<Vec<String>> {
        #[derive(serde::Deserialize)]
        struct Names {
            names: Vec<String>,
        }
        self.get::<Names>("file-playlists").map(|n| n.names)
    }

    /// How the playlists that come from files can be changed (feature
    /// `playlist_edit`, plsync 4.4). One that isn't in the answer is a normal
    /// Navidrome playlist.
    pub fn editable_playlists(&self) -> Result<Vec<EditablePlaylist>> {
        #[derive(serde::Deserialize)]
        struct Lists {
            playlists: Vec<EditablePlaylist>,
        }
        self.get::<Lists>("editable-playlists").map(|l| l.playlists)
    }

    /// Add songs to a playlist from [`Plsync::editable_playlists`].
    pub fn playlist_add(&self, playlist_id: &str, songs: &[SongRef]) -> Result<EditAnswer> {
        let add = |part: &[SongRef]| -> Result<EditAnswer> {
            self.post("playlist-edit", &json!({ "playlist": { "id": playlist_id }, "action": "add", "songs": part }))
        };
        if songs.len() <= EDIT_BATCH {
            return add(songs);
        }
        let mut all = EditAnswer { done: true, ..Default::default() };
        for part in songs.chunks(EDIT_BATCH) {
            let a = add(part)?;
            all.changed += a.changed;
            all.reload_after_s = all.reload_after_s.max(a.reload_after_s);
            if !a.done {
                (all.done, all.message) = (false, a.message);
            }
        }
        // Each answer only speaks of its own part.
        if all.done {
            all.message = match all.changed {
                0 => "These songs are already in this playlist.".to_string(),
                n => format!("Added {n} songs."),
            };
        }
        Ok(all)
    }

    /// Take one song out of it; `position` (0-based) says which copy.
    pub fn playlist_remove(&self, playlist_id: &str, song: &SongRef, position: Option<u32>) -> Result<EditAnswer> {
        let mut song = serde_json::to_value(song).map_err(|e| Error::decode("song", e))?;
        if let Some(p) = position {
            song["position"] = p.into();
        }
        self.post("playlist-edit", &json!({ "playlist": { "id": playlist_id }, "action": "remove", "songs": [song] }))
    }

    /// What plsync knows about each song (same order; None = not plsync's).
    pub fn lookup(&self, songs: &[SongRef]) -> Result<Vec<Option<SongInfo>>> {
        let mut out = Vec::with_capacity(songs.len());
        for chunk in songs.chunks(LOOKUP_BATCH) {
            let part: Vec<Option<SongInfo>> = self.post("lookup", &json!({ "songs": chunk }))?;
            if part.len() != chunk.len() {
                return Err(Error::Decode(format!("plsync lookup: {} answers for {} songs", part.len(), chunk.len())));
            }
            out.extend(part);
        }
        Ok(out)
    }

    /// Keep a Discover song (and optionally add it to a plsync playlist).
    pub fn keep(&self, song: &SongRef, playlist_id: Option<&str>) -> Result<ActionAnswer> {
        self.post("keep", &json!({ "song": song, "playlist_id": playlist_id }))
    }

    pub fn wrong(
        &self,
        song: &SongRef,
        action: WrongAction,
        replacement: Option<&str>,
        playlist_id: Option<&str>,
    ) -> Result<ActionAnswer> {
        self.post(
            "wrong",
            &json!({ "song": song, "action": action, "replacement": replacement, "playlist_id": playlist_id }),
        )
    }

    /// A live Soulseek search for this song (paced by plsync: may take a while).
    pub fn search(&self, song: &SongRef) -> Result<SoulseekSearch> {
        self.post("search", &serde_json::to_value(song).map_err(|e| Error::decode("song", e))?)
    }

    pub fn pick(&self, song: &SongRef, username: &str, filename: &str) -> Result<ActionAnswer> {
        self.post("pick", &json!({ "song": song, "username": username, "filename": filename }))
    }

    pub fn stats(&self) -> Result<SoulseekStats> {
        self.get("stats")
    }

    /// `leech_seen` (C-90's protest was shown) or `leech_off` ("Don't show again").
    pub fn mascot_event(&self, kind: MascotEvent) -> Result<()> {
        let kind = match kind {
            MascotEvent::LeechSeen => "leech_seen",
            MascotEvent::LeechOff => "leech_off",
        };
        self.post::<Value>("mascot/event", &json!({ "kind": kind })).map(|_| ())
    }

    pub fn progress(&self) -> Result<SyncProgress> {
        self.get("progress")
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MascotEvent {
    LeechSeen,
    LeechOff,
}
