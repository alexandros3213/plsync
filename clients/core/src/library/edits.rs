//! Changing playlists: songs in, songs out, new ones. A playlist from a file is
//! changed through plsync, any other in Navidrome (see `rules`).

use std::time::{Duration, Instant};

use super::playlists::songs_key;
use super::rules::PlaylistRule;
use super::{lock, Library};
use crate::error::{Error, Result};
use crate::models::{EditAnswer, Playlist, Song, SongInfo, SongRef};
use crate::plsync::Plsync;

/// Songs per `updatePlaylist` call: they travel in the address, and some proxies
/// refuse one over 8 KB.
const ADD_BATCH: usize = 100;
/// How much longer than plsync said Navidrome may take to read a file again.
const PATIENCE: Duration = Duration::from_secs(45);

/// What "save" did, as a sentence for the user.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Saved {
    pub message: String,
    /// plsync now keeps the song (it came from a Discover playlist).
    pub kept: bool,
}

/// What a change to a playlist did.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Edited {
    /// One sentence for the user.
    pub message: String,
    /// Songs added or taken out.
    pub changed: u32,
    /// False: plsync is syncing and makes the change when that ends.
    pub done: bool,
    /// Read the playlist again after this many seconds (0: now).
    pub reload_after_s: u32,
    /// plsync now keeps a song (it came from a Discover playlist).
    pub kept: bool,
}

impl From<EditAnswer> for Edited {
    fn from(a: EditAnswer) -> Self {
        Edited { message: a.message, changed: a.changed, done: a.done, reload_after_s: a.reload_after_s, kept: false }
    }
}

/// A change in a playlist's file: until Navidrome has read the file again, its
/// answers show the playlist as it was.
pub(super) struct Pending {
    until: Instant,
    now: Playlist,
}

fn no(message: impl Into<String>) -> Error {
    Error::Server { status: 422, message: message.into() }
}

fn cannot(rule: PlaylistRule) -> Error {
    no(rule.note.unwrap_or_else(|| "This playlist can't be changed.".into()))
}

/// "Added to “X”." and what plsync keeps, as one sentence.
fn and_kept(message: &str, kept: Option<&str>) -> String {
    match kept {
        Some(k) => format!("{}, and {k}.", message.trim().trim_end_matches('.')),
        None => message.trim().to_string(),
    }
}

/// Where the song is: at `position`, or else its first copy.
fn index_of(songs: &[Song], id: &str, position: u32) -> Option<usize> {
    let at = position as usize;
    if songs.get(at).is_some_and(|s| s.id == id) {
        return Some(at);
    }
    songs.iter().position(|s| s.id == id)
}

fn same_songs(a: &Playlist, b: &Playlist) -> bool {
    let ids = |p: &Playlist| {
        let mut v: Vec<String> = p.songs.iter().map(|s| s.id.clone()).collect();
        v.sort_unstable();
        v
    };
    a.songs.len() == b.songs.len() && ids(a) == ids(b)
}

impl Library {
    fn find_playlist(&self, id: &str) -> Result<Playlist> {
        let find = |lists: Vec<Playlist>| lists.into_iter().find(|p| p.id == id);
        if let Some(p) = self.cached_playlists().and_then(|c| find(c.value)) {
            return Ok(p);
        }
        find(self.playlists()?).ok_or(Error::Server { status: 404, message: "That playlist is gone.".into() })
    }

    /// Add songs to one of your playlists. plsync also keeps the ones that came
    /// from a Discover playlist (they stay, and join your library).
    pub fn add_to_playlist(&self, playlist_id: &str, songs: &[Song]) -> Result<Edited> {
        self.add_songs(&self.find_playlist(playlist_id)?, songs)
    }

    /// Add the song to one of your playlists; when it came from a Discover
    /// playlist, plsync keeps it (it stays, and joins your library).
    pub fn save_to_playlist(&self, song: &Song, playlist: &Playlist) -> Result<Saved> {
        let e = self.add_songs(playlist, std::slice::from_ref(song))?;
        Ok(Saved { message: e.message, kept: e.kept })
    }

    fn add_songs(&self, p: &Playlist, songs: &[Song]) -> Result<Edited> {
        if songs.is_empty() {
            return Err(no("Pick a song first."));
        }
        let rule = self.playlist_rules().of(p);
        if !rule.add {
            return Err(cannot(rule));
        }
        let before = self.playlist_before(p, rule.via_plsync.is_some());
        let mut done = match (&rule.via_plsync, &self.pl) {
            (Some(id), Some(pl)) => {
                // Keep first: that may move the file, and the playlist should get its new place.
                let (refs, kept) = self.keep_discover_songs(pl, songs);
                let mut e = Edited::from(pl.playlist_add(id, &refs)?);
                e.kept = kept.is_some();
                e.message = and_kept(&e.message, kept.as_deref().filter(|_| e.done));
                e
            }
            _ => {
                for part in songs.chunks(ADD_BATCH) {
                    self.nd.add_to_playlist(&p.id, &part.iter().map(|s| s.id.as_str()).collect::<Vec<_>>())?;
                }
                let kept = self.pl.as_ref().and_then(|pl| self.keep_discover_songs(pl, songs).1);
                let message = match songs.len() {
                    1 => format!("Added to “{}”.", p.name),
                    n => format!("Added {n} songs to “{}”.", p.name),
                };
                Edited {
                    message: and_kept(&message, kept.as_deref()),
                    changed: songs.len() as u32,
                    done: true,
                    reload_after_s: 0,
                    kept: kept.is_some(),
                }
            }
        };
        if done.message.is_empty() {
            done.message = format!("Added to “{}”.", p.name);
        }
        let all_new = done.changed as usize >= songs.len();
        self.show_edit(&p.id, &done, before, |list| {
            for s in songs {
                if all_new || list.iter().all(|x| x.id != s.id) {
                    list.push(s.clone());
                }
            }
        });
        Ok(done)
    }

    /// Take a song out of a playlist. `position` (0-based) says which copy; when
    /// another song is there by now, its first copy goes.
    pub fn remove_from_playlist(&self, playlist_id: &str, song: &Song, position: u32) -> Result<Edited> {
        let p = self.find_playlist(playlist_id)?;
        let rule = self.playlist_rules().of(&p);
        if !rule.remove {
            return Err(cannot(rule));
        }
        let (before, done) = match (&rule.via_plsync, &self.pl) {
            (Some(id), Some(pl)) => {
                let before = self.playlist_before(&p, true);
                (before, Edited::from(pl.playlist_remove(id, &song.song_ref(), Some(position))?))
            }
            _ => {
                let now = self.nd.playlist(&p.id)?;
                let mut done = Edited { done: true, ..Default::default() };
                if let Some(i) = index_of(&now.songs, &song.id, position) {
                    self.nd.remove_from_playlist(&p.id, &[i as u32])?;
                    done.message = format!("Removed from “{}”.", p.name);
                    done.changed = 1;
                } else {
                    done.message = format!("“{}” isn't in “{}” any more.", song.title, p.name);
                }
                (Some(now), done)
            }
        };
        self.show_edit(&p.id, &done, before, |list| {
            if let Some(i) = index_of(list, &song.id, position) {
                list.remove(i);
            }
        });
        Ok(done)
    }

    /// The playlist's songs just before a change, to show the change on. In
    /// Navidrome a change shows at once, so only a copy that is at hand is used.
    fn playlist_before(&self, p: &Playlist, via_plsync: bool) -> Option<Playlist> {
        if via_plsync {
            return self.playlist(&p.id, p.changed.as_deref()).ok();
        }
        self.cached_playlist(&p.id).map(|c| c.value).filter(|c| c.changed.is_some() && c.changed == p.changed)
    }

    /// After an edit: the playlist's cached copy and its line in the cached list
    /// show it at once, and are read again the next time they are asked for.
    fn show_edit(&self, id: &str, done: &Edited, before: Option<Playlist>, change: impl FnOnce(&mut Vec<Song>)) {
        self.forget_view();
        if !done.done || done.changed == 0 {
            return; // as it was, or not changed yet
        }
        let after = before.map(|mut p| {
            change(&mut p.songs);
            p.song_count = p.songs.len() as u32;
            p.duration = p.songs.iter().map(|s| s.duration).sum();
            p.changed = None; // never up to date: asked for, it is read again
            p
        });
        let Some(p) = after else {
            let _ = self.cache.forget_one(&songs_key(id));
            return;
        };
        let _ = self.cache.put(&songs_key(id), &p);
        if let Some(mut lists) = self.cached_playlists().map(|c| c.value) {
            for l in lists.iter_mut().filter(|l| l.id == id) {
                (l.song_count, l.duration) = (p.song_count, p.duration);
            }
            let _ = self.cache.put("nd.playlists", &lists);
        }
        if done.reload_after_s > 0 {
            let until = Instant::now() + Duration::from_secs(done.reload_after_s.into()) + PATIENCE;
            lock(&self.session.edits).insert(id.to_string(), Pending { until, now: p });
        }
    }

    /// Navidrome's answer, or the playlist as you left it while Navidrome hasn't
    /// read its file again.
    pub(super) fn as_edited(&self, fresh: Playlist) -> Playlist {
        let mut edits = lock(&self.session.edits);
        match edits.get(&fresh.id) {
            Some(e) if Instant::now() < e.until && !same_songs(&e.now, &fresh) => e.now.clone(),
            Some(_) => {
                edits.remove(&fresh.id);
                fresh
            }
            None => fresh,
        }
    }

    /// The same for the list: only the song counts.
    pub(super) fn count_as_edited(&self, lists: &mut [Playlist]) {
        let edits = lock(&self.session.edits);
        for p in lists {
            if let Some(e) = edits.get(&p.id).filter(|e| Instant::now() < e.until) {
                (p.song_count, p.duration) = (e.now.song_count, e.now.duration);
            }
        }
    }

    // -- new playlists ------------------------------------------------------------------------------

    /// A new, empty playlist in Navidrome.
    pub fn create_playlist(&self, name: &str) -> Result<Playlist> {
        self.new_playlist(name, &[])
    }

    /// A new playlist with this song in it.
    pub fn save_to_new_playlist(&self, song: &Song, name: &str) -> Result<Saved> {
        let p = self.new_playlist(name, &[song.id.as_str()])?;
        let kept = self.pl.as_ref().and_then(|pl| self.keep_discover_songs(pl, std::slice::from_ref(song)).1);
        let message = and_kept(&format!("Made “{}” with this song.", p.name), kept.as_deref());
        Ok(Saved { message, kept: kept.is_some() })
    }

    fn new_playlist(&self, name: &str, song_ids: &[&str]) -> Result<Playlist> {
        let name = name.trim();
        if name.is_empty() {
            return Err(no("Give the playlist a name."));
        }
        let p = self.nd.create_playlist(name, song_ids)?;
        if let Some(mut lists) = self.cached_playlists().map(|c| c.value) {
            lists.push(Playlist { songs: Vec::new(), ..p.clone() });
            let _ = self.cache.put("nd.playlists", &lists);
        }
        Ok(p)
    }

    // -- songs from Discover playlists ----------------------------------------------------------------

    /// Tell plsync to keep the Discover songs among these. Best effort: plsync
    /// also notices on its next sync, so a failure is only logged. Returns the
    /// songs as plsync knows them, and what it keeps ("plsync keeps it").
    fn keep_discover_songs(&self, pl: &Plsync, songs: &[Song]) -> (Vec<SongRef>, Option<String>) {
        let mut refs: Vec<SongRef> = songs.iter().map(Song::song_ref).collect();
        let infos: Vec<Option<SongInfo>> = pl.lookup(&refs).unwrap_or_else(|e| {
            log::info!("plsync lookup failed ({e}); it will notice on its next sync");
            Vec::new()
        });
        let (mut kept, mut later) = (0, false);
        for (r, info) in refs.iter_mut().zip(infos) {
            let Some(info) = info else { continue };
            r.id = Some(info.id.clone());
            if !info.can_keep() {
                continue;
            }
            match pl.keep(r, None) {
                Ok(a) => {
                    kept += 1;
                    later |= !a.done;
                }
                Err(e) => log::info!("plsync keep failed ({e}); it will notice on its next sync"),
            }
        }
        if kept == 0 {
            return (refs, None);
        }
        let what = match songs.len() {
            1 => "it".to_string(),
            n if n == kept => "them".to_string(),
            _ => format!("{kept} of them"),
        };
        (refs, Some(format!("plsync keeps {what}{}", if later { " when its sync ends" } else { "" })))
    }
}
