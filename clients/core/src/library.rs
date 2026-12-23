//! What the apps call: Navidrome + plsync + the cache, tied together.
//!
//! Reads come in two steps so screens appear at once: `cached_*` gives the
//! last answer (or None), the plain method fetches, stores and returns the
//! fresh one. Changes go straight to the servers.

use std::collections::{HashMap, HashSet};
use std::sync::mpsc::{channel, Receiver};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;

use crate::cache::{now_ms, Cache, Cached};
use crate::error::{Error, Result};
use crate::models::{
    ActionAnswer, Album, AlbumList, PlsyncInfo, SearchResults, Song, SongInfo, SoulseekStats, WrongAction,
};
use crate::plsync::Plsync;
use crate::subsonic::{Subsonic, ALBUM_PAGE};

mod artists;
mod edits;
mod lyrics;
mod playlists;
mod rules;
mod stars;

pub use edits::{Edited, Saved};
pub use playlists::SaveTarget;
pub use rules::{PlaylistKind, PlaylistRule, PlaylistRules, PLSYNC_PREFIX};

/// Navidrome, plsync and the cache behind one door. A clone is cheap and shares
/// everything, so a call can go on in the background.
#[derive(Clone)]
pub struct Library {
    nd: Subsonic,
    pl: Option<Plsync>,
    cache: Arc<Cache>,
    session: Arc<Session>,
}

/// What was learnt since the start (the cache keeps what should last longer).
#[derive(Default)]
struct Session {
    info: Mutex<Option<PlsyncInfo>>,
    rules: rules::Seen,
    /// Changes Navidrome shows only after it has read the playlist's file again.
    edits: Mutex<HashMap<String, edits::Pending>>,
}

/// A lock that outlives a panic elsewhere (what it holds is only remembered answers).
fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|p| p.into_inner())
}

/// The answer of a call running on its own thread.
struct Later<T>(Receiver<T>);

impl<T> Later<T> {
    /// Wait for it, but not longer than this. A late answer isn't lost: the call
    /// goes on and leaves it in the cache for the next time.
    fn within(self, wait: Duration) -> Option<T> {
        self.0.recv_timeout(wait).ok()
    }
}

impl Library {
    pub fn new(nd: Subsonic, pl: Option<Plsync>, cache: Arc<Cache>) -> Self {
        Library { nd, pl, cache, session: Arc::default() }
    }

    pub fn navidrome(&self) -> &Subsonic {
        &self.nd
    }

    pub fn plsync(&self) -> Option<&Plsync> {
        self.pl.as_ref()
    }

    pub fn cache(&self) -> &Cache {
        &self.cache
    }

    fn need_plsync(&self) -> Result<&Plsync> {
        self.pl.as_ref().ok_or(Error::NotConfigured("Connect plsync first (Settings → plsync)."))
    }

    /// plsync's info, as it was the last time it was asked (about once a minute
    /// while playlists are on screen).
    pub fn plsync_info(&self) -> Result<PlsyncInfo> {
        let known = lock(&self.session.info).clone();
        known.map_or_else(|| self.ask_plsync_info(), Ok)
    }

    fn ask_plsync_info(&self) -> Result<PlsyncInfo> {
        let i = self.need_plsync()?.info()?;
        *lock(&self.session.info) = Some(i.clone());
        Ok(i)
    }

    /// Start a call on its own thread.
    fn later<T: Send + 'static>(&self, call: impl FnOnce(&Library) -> T + Send + 'static) -> Later<T> {
        let (tx, rx) = channel();
        let lib = self.clone();
        let run = move || {
            let _ = tx.send(call(&lib)); // nobody may be waiting any more
        };
        if let Err(e) = std::thread::Builder::new().name("plsync-core".into()).spawn(run) {
            log::warn!("no thread for a background call: {e}");
        }
        Later(rx)
    }

    /// Store a fresh answer under `key` and hand it on.
    fn fetch<T: serde::Serialize>(&self, key: &str, value: Result<T>) -> Result<T> {
        let v = value?;
        if let Err(e) = self.cache.put(key, &v) {
            log::warn!("cache {key}: {e}");
        }
        Ok(v)
    }

    // -- albums, search -----------------------------------------------------------------------------

    pub fn cached_albums(&self, list: AlbumList) -> Option<Cached<Vec<Album>>> {
        self.cache.get(&format!("nd.albums.{}", list.as_param()))
    }

    /// Up to `size` albums; a long list is fetched in several pages.
    pub fn albums(&self, list: AlbumList, size: u32) -> Result<Vec<Album>> {
        self.fetch(&format!("nd.albums.{}", list.as_param()), self.album_pages(list, size))
    }

    fn album_pages(&self, list: AlbumList, size: u32) -> Result<Vec<Album>> {
        // Every page of random albums is a new draw: one has to do.
        let size = if list == AlbumList::Random { size.min(ALBUM_PAGE) } else { size };
        let (mut all, mut seen) = (Vec::new(), HashSet::new());
        let mut offset = 0;
        while offset < size {
            let want = (size - offset).min(ALBUM_PAGE);
            let page = self.nd.albums(list, want, offset)?;
            let got = page.len() as u32;
            // An album that came or went in the meantime moves the others along.
            all.extend(page.into_iter().filter(|a| seen.insert(a.id.clone())));
            if got < want {
                break;
            }
            offset += got;
        }
        Ok(all)
    }

    pub fn album(&self, id: &str) -> Result<Album> {
        let key = format!("nd.album.{id}");
        self.fetch(&key, self.nd.album(id)).or_else(|e| self.cache.get(&key).map(|c| c.value).ok_or(e))
    }

    pub fn search(&self, query: &str) -> Result<SearchResults> {
        self.nd.search(query, 8, 20, 50)
    }

    /// Keep a Discover song without adding it to a playlist.
    pub fn keep(&self, song: &Song) -> Result<ActionAnswer> {
        self.need_plsync()?.keep(&song.song_ref(), None)
    }

    // -- plsync marks, wrong songs, stats -------------------------------------------------------------

    /// What plsync knows about these songs, by Navidrome song id.
    pub fn plsync_marks(&self, songs: &[Song]) -> Result<HashMap<String, SongInfo>> {
        let Some(pl) = &self.pl else { return Ok(HashMap::new()) };
        let refs: Vec<_> = songs.iter().map(Song::song_ref).collect();
        let infos = pl.lookup(&refs)?;
        Ok(songs.iter().zip(infos).filter_map(|(s, i)| i.map(|i| (s.id.clone(), i))).collect())
    }

    /// "Wrong song": another file of it, or another song in its place.
    pub fn wrong(&self, song: &Song, action: WrongAction, replacement: Option<&str>) -> Result<ActionAnswer> {
        if action == WrongAction::AnotherSong && replacement.map(str::trim).unwrap_or("").is_empty() {
            return Err(Error::Server {
                status: 422,
                message: "Say which song it should be: a Spotify or Deezer link, or “Artist - Title”.".into(),
            });
        }
        self.need_plsync()?.wrong(&song.song_ref(), action, replacement, None)
    }

    pub fn cached_stats(&self) -> Option<Cached<SoulseekStats>> {
        self.cache.get("pl.stats")
    }

    pub fn stats(&self) -> Result<SoulseekStats> {
        self.fetch("pl.stats", self.need_plsync()?.stats())
    }

    // -- scrobbles ------------------------------------------------------------------------------------

    /// "Now playing" (best effort, never queued).
    pub fn now_playing(&self, song_id: &str) {
        if let Err(e) = self.nd.scrobble(song_id, now_ms(), false) {
            log::debug!("now playing: {e}");
        }
    }

    /// A song was played (half of it, or 4 minutes). Waits in the cache when
    /// Navidrome can't be reached.
    pub fn played(&self, song_id: &str, time_ms: u64) {
        match self.nd.scrobble(song_id, time_ms, true) {
            Ok(()) => {
                self.flush_scrobbles();
            }
            Err(e) if e.is_temporary() => {
                if let Err(e) = self.cache.queue_scrobble(song_id, time_ms) {
                    log::warn!("could not keep a scrobble for later: {e}");
                }
            }
            Err(e) => log::info!("scrobble refused: {e}"),
        }
    }

    /// Send scrobbles made offline. Returns how many were sent.
    pub fn flush_scrobbles(&self) -> usize {
        let mut sent = 0;
        let Ok(pending) = self.cache.pending_scrobbles(200) else { return 0 };
        for (id, s) in pending {
            match self.nd.scrobble(&s.song_id, s.time_ms, true) {
                Ok(()) => {
                    let _ = self.cache.drop_scrobble(id);
                    sent += 1;
                }
                Err(e) if e.is_temporary() => break,
                Err(_) => {
                    let _ = self.cache.drop_scrobble(id); // refused for good (song gone): drop it
                }
            }
        }
        sent
    }
}
