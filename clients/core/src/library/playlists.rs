//! Playlists: the list, one with its songs, and the "Save to playlist" sheet.

use std::sync::mpsc::channel;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use super::{lock, Library};
use crate::cache::Cached;
use crate::error::Result;
use crate::models::{Playlist, Song};

/// Playlists read at the same time, to see which ones have a song.
const READERS: usize = 6;
/// How long the sheet waits for them.
const SHEET_WAIT: Duration = Duration::from_secs(6);

/// A playlist in the "Save to playlist" sheet.
#[derive(Debug, Clone, PartialEq)]
pub struct SaveTarget {
    pub playlist: Playlist,
    /// The song is already in it (as far as known, when it can't be changed or
    /// couldn't be read in time).
    pub contains: bool,
    /// It takes songs; if not, `note` says why.
    pub can_add: bool,
    pub note: Option<String>,
}

pub(super) fn songs_key(id: &str) -> String {
    format!("nd.playlist.{id}")
}

impl Library {
    pub fn cached_playlists(&self) -> Option<Cached<Vec<Playlist>>> {
        self.cache.get("nd.playlists")
    }

    pub fn playlists(&self) -> Result<Vec<Playlist>> {
        let mut lists = self.nd.playlists()?;
        self.count_as_edited(&mut lists);
        self.fetch("nd.playlists", Ok(lists))
    }

    /// A playlist with its songs. `changed` (from the list) lets an unchanged
    /// playlist come from the cache without asking Navidrome.
    pub fn playlist(&self, id: &str, changed: Option<&str>) -> Result<Playlist> {
        if changed.is_some() {
            if let Some(c) = self.cached_playlist(id).filter(|c| c.value.changed.as_deref() == changed) {
                return Ok(c.value);
            }
        }
        let fresh = self.nd.playlist(id)?;
        self.fetch(&songs_key(id), Ok(self.as_edited(fresh)))
    }

    /// The playlist as last seen; a change made here shows at once.
    pub fn cached_playlist(&self, id: &str) -> Option<Cached<Playlist>> {
        let mut c = self.cache.get::<Playlist>(&songs_key(id))?;
        self.renew_stars(&mut c.value.songs, c.age_s);
        Some(c)
    }

    /// Every playlist for the "Save to playlist" sheet: first those that can take
    /// the song (last changed first), then those that have it, then the ones that
    /// can't be changed, with the reason.
    pub fn save_targets(&self, song: &Song) -> Result<Vec<SaveTarget>> {
        let (mut lists, rules) = self.playlists_with_rules()?;
        lists.retain(|p| rules.is_for_saving(p));
        let mut out: Vec<SaveTarget> = lists
            .into_iter()
            .map(|playlist| {
                let rule = rules.of(&playlist);
                SaveTarget { playlist, contains: false, can_add: rule.add, note: rule.note.filter(|_| !rule.add) }
            })
            .collect();
        self.mark_those_with(&song.id, &mut out);
        let group = |t: &SaveTarget| match (t.contains, t.can_add) {
            (false, true) => 0,
            (true, _) => 1,
            (false, false) => 2,
        };
        let name = |t: &SaveTarget| t.playlist.name.to_lowercase();
        out.sort_by(|a, b| {
            group(a)
                .cmp(&group(b))
                .then_with(|| b.playlist.changed.cmp(&a.playlist.changed))
                .then_with(|| name(a).cmp(&name(b)))
        });
        Ok(out)
    }

    /// Set `contains`: unchanged playlists come from the cache, the others are read
    /// a few at a time. One that can't be changed isn't worth a request.
    fn mark_those_with(&self, song_id: &str, targets: &mut [SaveTarget]) {
        let work: Vec<_> = targets
            .iter()
            .enumerate()
            .map(|(i, t)| (i, t.playlist.id.clone(), t.playlist.changed.clone(), t.can_add))
            .collect();
        let readers = READERS.min(work.len());
        let work = Arc::new(Mutex::new(work.into_iter()));
        let (tx, rx) = channel();
        for _ in 0..readers {
            let (work, tx, song_id) = (work.clone(), tx.clone(), song_id.to_string());
            self.later(move |lib| {
                let next = || lock(&work).next();
                while let Some((i, id, changed, can_add)) = next() {
                    let p = if can_add {
                        lib.playlist(&id, changed.as_deref()).ok()
                    } else {
                        lib.cached_playlist(&id).map(|c| c.value)
                    };
                    // After the sheet's patience is over nobody listens: the cache still gets it.
                    let _ = tx.send((i, p.is_some_and(|p| p.songs.iter().any(|s| s.id == song_id))));
                }
            });
        }
        drop(tx);
        let end = Instant::now() + SHEET_WAIT;
        while let Ok((i, has)) = rx.recv_timeout(end.saturating_duration_since(Instant::now())) {
            targets[i].contains = has;
        }
    }
}
