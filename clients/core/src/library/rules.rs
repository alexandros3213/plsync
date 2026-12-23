//! What each playlist is, and whether (and through whom) its songs can be changed.
//!
//! Navidrome fills some playlists from files: plsync's own ones, a .m3u in the
//! music folder, smart playlists. What an app changes there in Navidrome is
//! overwritten at the next scan, so plsync 4.4 changes the file instead (feature
//! `playlist_edit`). All other playlists are changed in Navidrome.

use std::collections::HashSet;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use super::{lock, Later, Library};
use crate::error::Result;
use crate::models::{EditablePlaylist, Playlist, PlsyncPlaylist};
use crate::plsync::Plsync;

/// Navidrome playlists whose name starts with this are plsync's own.
pub const PLSYNC_PREFIX: &str = "plsync · ";

/// How long plsync's answer about the playlists is good for.
const GOOD_FOR: Duration = Duration::from_secs(60);
/// How long a list waits for plsync; after that it shows what plsync said last.
const LIST_WAIT: Duration = Duration::from_secs(3);

/// What a playlist is to plsync.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PlaylistKind {
    /// One of yours.
    Own,
    /// Discover, weekly or sister mix: songs come and go unless you keep them.
    Discover,
    /// plsync's "Kept" playlist.
    Kept,
    /// plsync's own lists ("plsync · wrong songs").
    Plsync,
    /// Someone else's.
    Shared,
}

/// What a playlist is, and whether its songs can be changed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlaylistRule {
    pub kind: PlaylistKind,
    /// It takes new songs.
    pub add: bool,
    /// Songs can be taken out of it.
    pub remove: bool,
    /// Why not, as a sentence for the user.
    pub note: Option<String>,
    /// plsync's id for it: changes go through plsync. None: through Navidrome.
    pub via_plsync: Option<String>,
}

/// What plsync says about the playlists.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
struct View {
    /// False: plsync never answered.
    known: bool,
    lists: Vec<PlsyncPlaylist>,
    /// How the playlists from files can be changed. None: plsync is older than 4.4.
    editable: Option<Vec<EditablePlaylist>>,
    /// Names of the playlists from files (only asked for when `editable` is None).
    files: Vec<String>,
    wrong_playlist: String,
    kept_playlist: String,
}

/// The last [`View`], and the turn to ask for the next one.
#[derive(Default)]
pub(super) struct Seen {
    /// The time is None after an edit: ask again.
    last: Mutex<Option<(Option<Instant>, Arc<View>)>>,
    asking: Mutex<()>,
}

/// The rules for every playlist, from what Navidrome and plsync said.
pub struct PlaylistRules {
    me: String,
    has_plsync: bool,
    view: Arc<View>,
    /// Lower-case names (and file names) of plsync's Discover and Kept playlists.
    discover: HashSet<String>,
    kept: HashSet<String>,
    /// Lower-case names of every playlist that comes from a file (plsync before 4.4).
    from_files: HashSet<String>,
    /// Navidrome's playlist ids, to tell two playlists of the same name apart.
    ids: HashSet<String>,
}

fn file_stem(path: &str) -> String {
    let f = path.rsplit(['/', '\\']).next().unwrap_or(path);
    f.trim_end_matches(".m3u8").trim_end_matches(".m3u").to_lowercase()
}

impl PlaylistRules {
    fn new(me: &str, has_plsync: bool, view: Arc<View>, lists: &[Playlist]) -> Self {
        let (mut discover, mut kept, mut from_files) = (HashSet::new(), HashSet::new(), HashSet::new());
        for p in &view.lists {
            for name in [Some(p.name.to_lowercase()), p.m3u.as_deref().map(file_stem)].into_iter().flatten() {
                if p.discover {
                    discover.insert(name.clone());
                } else if p.kind == "kept" {
                    kept.insert(name.clone());
                }
                from_files.insert(name);
            }
        }
        from_files.extend(view.files.iter().map(|n| n.to_lowercase()));
        if !view.kept_playlist.is_empty() {
            from_files.insert(view.kept_playlist.to_lowercase());
        }
        PlaylistRules {
            me: me.to_lowercase(),
            has_plsync,
            view,
            discover,
            kept,
            from_files,
            ids: lists.iter().map(|p| p.id.clone()).collect(),
        }
    }

    fn is_mine(&self, p: &Playlist) -> bool {
        p.owner.as_deref().is_none_or(|o| o.to_lowercase() == self.me)
    }

    fn kind(&self, p: &Playlist) -> PlaylistKind {
        let name = p.name.to_lowercase();
        if p.name.starts_with(PLSYNC_PREFIX) {
            PlaylistKind::Plsync
        } else if self.discover.contains(&name) || (self.discover.is_empty() && name.starts_with("discover")) {
            PlaylistKind::Discover
        } else if self.kept.contains(&name) {
            PlaylistKind::Kept
        } else if !self.is_mine(p) {
            PlaylistKind::Shared
        } else {
            PlaylistKind::Own
        }
    }

    /// plsync's entry for this playlist: by Navidrome's id, else by name (but not
    /// an entry that belongs to another playlist with the same name).
    fn entry(&self, p: &Playlist) -> Option<&EditablePlaylist> {
        let list = self.view.editable.as_deref()?;
        let name = p.name.to_lowercase();
        let others = |e: &EditablePlaylist| e.navidrome_id.as_ref().is_some_and(|id| self.ids.contains(id));
        list.iter()
            .find(|e| e.navidrome_id.as_deref() == Some(p.id.as_str()))
            .or_else(|| list.iter().find(|e| e.name.to_lowercase() == name && !others(e)))
    }

    /// What this playlist is, and whether its songs can be changed.
    pub fn of(&self, p: &Playlist) -> PlaylistRule {
        let kind = self.kind(p);
        let no = |note: String| PlaylistRule { kind, add: false, remove: false, note: Some(note), via_plsync: None };
        if !self.is_mine(p) {
            return no(format!("Belongs to {}.", p.owner.as_deref().unwrap_or("someone else")));
        }
        if let Some(e) = self.entry(p) {
            let note = Some(e.note.trim().to_string()).filter(|n| !n.is_empty());
            return PlaylistRule { kind, add: e.add, remove: e.remove, note, via_plsync: Some(e.id.clone()) };
        }
        let knows_files = self.view.editable.is_some();
        if p.readonly && knows_files {
            return no("Navidrome doesn't let you change this playlist.".into());
        }
        if p.readonly || (!knows_files && self.from_files.contains(&p.name.to_lowercase())) {
            return no(match (self.has_plsync, self.view.known) {
                (true, true) => "plsync 4.4 or newer can add songs here.",
                (true, false) => "This playlist comes from a file, and plsync doesn't answer.",
                (false, _) => "This playlist comes from a file. Connect plsync to change it.",
            }
            .into());
        }
        PlaylistRule { kind, add: true, remove: true, note: None, via_plsync: None }
    }

    /// False for plsync's own lists: "plsync · wrong songs" is its inbox, not a
    /// place to save a song.
    pub fn is_for_saving(&self, p: &Playlist) -> bool {
        let inbox = &self.view.wrong_playlist;
        !p.name.starts_with(PLSYNC_PREFIX) && (inbox.is_empty() || p.name != *inbox)
    }
}

impl Library {
    fn ask_view(&self, pl: &Plsync) -> Result<View> {
        let info = self.ask_plsync_info()?;
        let (lists, files) = std::thread::scope(|s| {
            let lists = s.spawn(|| self.fetch("pl.playlists", pl.playlists()));
            let files = if info.has("playlist_edit") {
                pl.editable_playlists().map(|e| (Some(e), Vec::new()))
            } else if info.has("file_playlists") {
                pl.file_playlists().map(|f| (None, f))
            } else {
                Ok((None, Vec::new()))
            };
            (lists.join(), files)
        });
        let (editable, files) = files?;
        Ok(View {
            known: true,
            lists: lists.unwrap_or_else(|_| Ok(Vec::new()))?,
            editable,
            files,
            wrong_playlist: info.wrong_playlist,
            kept_playlist: info.kept_playlist,
        })
    }

    fn fresh_view(&self) -> Option<Arc<View>> {
        match &*lock(&self.session.rules.last) {
            Some((Some(at), view)) if at.elapsed() < GOOD_FOR => Some(view.clone()),
            _ => None,
        }
    }

    /// What plsync said last, now or in an earlier session. Never waits.
    fn last_view(&self) -> Arc<View> {
        if let Some((_, view)) = &*lock(&self.session.rules.last) {
            return view.clone();
        }
        match &self.pl {
            Some(_) => Arc::new(self.cache.get("pl.view").map(|c| c.value).unwrap_or_default()),
            None => Arc::default(),
        }
    }

    /// What plsync says about the playlists: asked once a minute, and again after
    /// an edit. When it doesn't answer, what it said last (also for a minute).
    fn view(&self) -> Arc<View> {
        let Some(pl) = &self.pl else { return Arc::default() };
        if let Some(v) = self.fresh_view() {
            return v;
        }
        // Of several callers at once one asks, the others then find its answer.
        let _turn = lock(&self.session.rules.asking);
        if let Some(v) = self.fresh_view() {
            return v;
        }
        let view = match self.fetch("pl.view", self.ask_view(pl)) {
            Ok(v) => Arc::new(v),
            Err(e) => {
                log::info!("plsync's playlists: {e}");
                self.last_view()
            }
        };
        *lock(&self.session.rules.last) = Some((Some(Instant::now()), view.clone()));
        view
    }

    /// Ask plsync again the next time (after an edit).
    pub(super) fn forget_view(&self) {
        if let Some((at, _)) = &mut *lock(&self.session.rules.last) {
            *at = None;
        }
    }

    /// Start asking plsync, when there is something to ask.
    fn ask_view_behind(&self) -> Option<Later<Arc<View>>> {
        (self.pl.is_some() && self.fresh_view().is_none()).then(|| self.later(Library::view))
    }

    /// The rules once plsync has answered; when that takes too long, the last known ones.
    fn rules_after(&self, asked: Option<Later<Arc<View>>>, lists: &[Playlist]) -> PlaylistRules {
        let view = asked.and_then(|a| a.within(LIST_WAIT)).unwrap_or_else(|| self.last_view());
        PlaylistRules::new(&self.nd.credentials().username, self.pl.is_some(), view, lists)
    }

    fn last_lists(&self) -> Vec<Playlist> {
        self.cached_playlists().map(|c| c.value).unwrap_or_default()
    }

    /// The rules for the playlists in the last list. Asks plsync, at most once a minute.
    pub fn playlist_rules(&self) -> PlaylistRules {
        self.rules_after(self.ask_view_behind(), &self.last_lists())
    }

    /// The rules as of the last answers; asks nobody.
    pub fn cached_playlist_rules(&self) -> PlaylistRules {
        self.rules_after(None, &self.last_lists())
    }

    /// Navidrome's list and the rules for it, asked at the same time.
    pub fn playlists_with_rules(&self) -> Result<(Vec<Playlist>, PlaylistRules)> {
        let asked = self.ask_view_behind();
        let lists = self.playlists()?;
        let rules = self.rules_after(asked, &lists);
        Ok((lists, rules))
    }

    /// A playlist with its songs (see [`Library::playlist`]) and the rules as last
    /// heard: opening one doesn't wait for plsync, unless it never answered yet.
    pub fn playlist_with_rules(&self, id: &str, changed: Option<&str>) -> Result<(Playlist, PlaylistRules)> {
        let asked = if self.last_view().known { None } else { self.ask_view_behind() };
        let p = self.playlist(id, changed)?;
        Ok((p, self.rules_after(asked, &self.last_lists())))
    }

    /// The last list and its rules; asks nobody.
    pub fn cached_playlists_with_rules(&self) -> Option<(Vec<Playlist>, PlaylistRules)> {
        let lists = self.cached_playlists()?.value;
        let rules = self.rules_after(None, &lists);
        Some((lists, rules))
    }
}
