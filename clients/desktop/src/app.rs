//! The app: the window, input (keyboard, mouse, gamepad), the play queue and
//! what the servers answer. Drawing is in ui.rs.

use std::collections::{HashMap, HashSet, VecDeque};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use gilrs::{Axis, Button, EventType, Gilrs};
use plsync_core::cache::{now_ms, Cache};
use plsync_core::config::Config;
use plsync_core::http::Transport;
use plsync_core::library::{Library, SaveTarget, PLSYNC_PREFIX};
use plsync_core::models::{Album, Playlist, PlsyncPlaylist, SearchResults, Song, SongInfo, SoulseekStats, WrongAction};
use plsync_core::plsync::{MascotEvent, Plsync, PlsyncLogin};
use plsync_core::queue::{PlayQueue, Repeat};
use plsync_core::subsonic::{Credentials, Subsonic};
use winit::application::ApplicationHandler;
use winit::dpi::LogicalSize;
use winit::event::{ElementState, KeyEvent, MouseButton, MouseScrollDelta, WindowEvent};
use winit::event_loop::{ActiveEventLoop, ControlFlow};
use winit::keyboard::{Key, ModifiersState, NamedKey};
use winit::window::{Fullscreen, Icon, Window, WindowId};

use crate::assets::Assets;
use crate::audio::{self, Load, Media, Player};
use crate::gfx::{Batch, Gfx, Rect, TexId};
use crate::jobs::{Done, Job, Jobs, Shared};
use crate::theme::Theme;
use crate::vis::{Vis, VisMode};

/// The built-in demo library answers on this address (no network).
pub const DEMO_SERVER: &str = "http://demo";
const BOOT_S: f32 = 1.6;
const MAX_COVERS: usize = 64;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Cat {
    Playing,
    Playlists,
    Albums,
    Discover,
    Search,
    Visualizer,
    Soulseek,
    Settings,
}

pub const CATS: [Cat; 8] =
    [Cat::Playing, Cat::Playlists, Cat::Albums, Cat::Discover, Cat::Search, Cat::Visualizer, Cat::Soulseek, Cat::Settings];

impl Cat {
    pub fn label(self) -> &'static str {
        match self {
            Cat::Playing => "Now playing",
            Cat::Playlists => "Playlists",
            Cat::Albums => "Albums",
            Cat::Discover => "Discover",
            Cat::Search => "Search",
            Cat::Visualizer => "Visualizer",
            Cat::Soulseek => "Soulseek",
            Cat::Settings => "Settings",
        }
    }

    pub fn icon(self) -> &'static str {
        match self {
            Cat::Playing => "play",
            Cat::Playlists => "playlist",
            Cat::Albums => "grid",
            Cat::Discover => "discover",
            Cat::Search => "search",
            Cat::Visualizer => "monitor",
            Cat::Soulseek => "download",
            Cat::Settings => "settings",
        }
    }

    fn index(self) -> usize {
        CATS.iter().position(|c| *c == self).unwrap_or(0)
    }
}

/// One row in a category's list.
pub struct Item {
    pub title: String,
    pub sub: String,
    pub icon: &'static str,
    pub cover: Option<String>,
    pub badge: Option<String>,
    pub act: Act,
}

impl Item {
    fn text(title: &str, sub: &str, icon: &'static str, act: Act) -> Item {
        Item { title: title.into(), sub: sub.into(), icon, cover: None, badge: None, act }
    }

    fn song(s: &Song, badge: Option<&str>, act: Act) -> Item {
        Item {
            title: s.title.clone(),
            sub: format!("{} · {}", s.artist, s.album),
            icon: "play",
            cover: s.cover_art.clone(),
            badge: badge.map(str::to_string),
            act,
        }
    }

    fn setting(title: &str, sub: String, icon: &'static str, badge: &str, s: Setting) -> Item {
        Item { title: title.into(), sub, icon, cover: None, badge: Some(badge.into()), act: Act::Set(s) }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Act {
    None,
    Playlist(String),
    Album(String),
    QueueJump(usize),
    SearchField,
    SearchSong(usize),
    Vis(usize),
    Set(Setting),
    RefreshStats,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Setting {
    Navidrome,
    Plsync,
    Theme,
    Exclusive,
    ExclusiveFullscreen,
    ReplayGain,
    Quality,
    Mascot,
    Fullscreen,
    About,
}

/// The songs "blade" that slides in over the right side.
pub struct SongList {
    pub key: String,
    pub title: String,
    pub sub: String,
    pub cover: Option<String>,
    pub songs: Vec<Song>,
    pub sel: usize,
    pub scroll: f32,
    pub loading: bool,
    pub error: Option<String>,
    pub discover: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MenuItem {
    Play,
    PlayNext,
    AddToQueue,
    Save,
    Keep,
    Wrong,
    Star(bool),
    GoToAlbum,
    Shuffle,
}

impl MenuItem {
    pub fn label(self) -> &'static str {
        match self {
            MenuItem::Play => "Play",
            MenuItem::PlayNext => "Play next",
            MenuItem::AddToQueue => "Add to queue",
            MenuItem::Save => "Save to playlist…",
            MenuItem::Keep => "Keep (stays after the rotation)",
            MenuItem::Wrong => "Wrong song…",
            MenuItem::Star(true) => "Star",
            MenuItem::Star(false) => "Unstar",
            MenuItem::GoToAlbum => "Go to album",
            MenuItem::Shuffle => "Shuffle this list",
        }
    }
}

pub struct Field {
    pub label: &'static str,
    pub value: String,
    pub secret: bool,
    pub hint: &'static str,
}

impl Field {
    fn new(label: &'static str, value: String, secret: bool, hint: &'static str) -> Field {
        Field { label, value, secret, hint }
    }
}

pub enum FormKind {
    Navidrome,
    Plsync,
    NewPlaylist(Box<Song>),
}

pub struct Form {
    pub kind: FormKind,
    pub fields: Vec<Field>,
    pub sel: usize,
    pub busy: bool,
    pub error: Option<String>,
}

impl Form {
    pub fn title(&self) -> &'static str {
        match self.kind {
            FormKind::Navidrome => "Connect Navidrome",
            FormKind::Plsync => "Connect plsync",
            FormKind::NewPlaylist(_) => "New playlist",
        }
    }

    pub fn submit_label(&self) -> &'static str {
        match self.kind {
            FormKind::NewPlaylist(_) => "Create",
            _ => "Connect",
        }
    }

    pub fn rows(&self) -> usize {
        self.fields.len() + 2
    }
}

pub enum Overlay {
    Menu { song: Song, items: Vec<MenuItem>, sel: usize },
    Save { song: Song, targets: Option<Vec<SaveTarget>>, sel: usize, error: Option<String> },
    Wrong { song: Song, sel: usize, field: String },
    Form(Form),
    Leech { text: String, can_silence: bool, sel: usize, since: f32 },
    Help,
}

pub const WRONG_ROWS: usize = 4;

pub struct Toast {
    pub text: String,
    pub bad: bool,
    pub at: f32,
}

#[derive(Default)]
pub struct SearchState {
    pub query: String,
    pub sent: String,
    pub results: Option<SearchResults>,
    pub busy: bool,
    pub error: Option<String>,
}

pub enum Cover {
    Loading,
    Ready(TexId),
    Missing,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Hit {
    Cat(usize),
    Item(usize),
    Song(usize),
    Row(usize),
    Seek,
    PlayPause,
    Next,
    Prev,
    CloseBlade,
    LeaveVis,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Cmd {
    Up,
    Down,
    Left,
    Right,
    PageUp,
    PageDown,
    Home,
    End,
    Ok,
    Back,
    Menu,
    PlayPause,
    Next,
    Prev,
    SeekBack,
    SeekFwd,
    VolUp,
    VolDown,
    Fullscreen,
    Search,
    Help,
    VisFull,
    Theme,
    Shuffle,
    Repeat,
}

pub struct Paths {
    pub config: PathBuf,
    pub cache: PathBuf,
    pub tmp: PathBuf,
}

pub struct Start {
    pub cfg: Config,
    pub paths: Paths,
    pub lib: Shared,
    pub cache: Arc<Cache>,
    pub http: Arc<dyn Transport>,
    pub demo: bool,
    pub fullscreen: bool,
    pub show_leech: bool,
    pub notice: Option<String>,
    /// Test steps: "wait 1.5; key right; type abc; shot a.png; quit".
    pub script: Option<String>,
}

/// The Navidrome + plsync pair the app talks to (the demo when not configured).
pub fn build_library(cfg: &Config, demo: bool, http: &Arc<dyn Transport>, cache: Arc<Cache>) -> Library {
    let (creds, pl) = match (&cfg.navidrome, demo) {
        (Some(c), false) => (c.clone(), cfg.plsync.clone()),
        _ => (
            Credentials::from_password(DEMO_SERVER, plsync_core::demo::USER, "demo"),
            Some(cfg.plsync.clone().unwrap_or(PlsyncLogin { server: DEMO_SERVER.into(), token: "pls_demo".into() })),
        ),
    };
    let nd = Subsonic::new(creds, http.clone());
    let pl = pl.map(|l| Plsync::new(l, http.clone()));
    Library::new(nd, pl, cache)
}

pub struct App {
    pub(crate) cfg: Config,
    paths: Paths,
    pub(crate) lib: Shared,
    cache: Arc<Cache>,
    http: Arc<dyn Transport>,
    pub(crate) jobs: Jobs,
    pub(crate) demo: bool,
    // window
    pub(crate) gfx: Option<Gfx>,
    assets: Option<Assets>,
    batch: Batch,
    shown: bool,
    pub(crate) fullscreen: bool,
    start_fullscreen: bool,
    occluded: bool,
    mods: ModifiersState,
    mouse: (f32, f32),
    wheel: f32,
    pub(crate) hits: Vec<(Rect, Hit)>,
    gilrs: Option<Gilrs>,
    held: Option<(Cmd, f32)>,
    stick: Option<Cmd>,
    // time
    t0: Instant,
    last_frame: Instant,
    pub(crate) busy_until: f32,
    pub(crate) boot_end: f32,
    // audio
    pub(crate) player: Player,
    pub(crate) queue: PlayQueue,
    pub(crate) now: Option<(u64, Song)>,
    next: Option<(u64, usize)>,
    pub(crate) ps: audio::PlayState,
    handled_end: Option<u64>,
    fail_streak: u32,
    last_note: Option<String>,
    scrobbled: bool,
    started_ms: u64,
    pub(crate) vol_shown: f32,
    // data
    pub(crate) playlists: Vec<Playlist>,
    pub(crate) albums: Vec<Album>,
    pub(crate) pl_lists: Vec<PlsyncPlaylist>,
    pub(crate) stats: Option<SoulseekStats>,
    pub(crate) stats_error: Option<String>,
    stats_at: f32,
    pub(crate) search: SearchState,
    search_due: Option<f32>,
    pub(crate) marks: HashMap<String, SongInfo>,
    pub(crate) covers: HashMap<String, Cover>,
    cover_lru: VecDeque<String>,
    pub(crate) loaded: HashSet<&'static str>,
    // view
    pub(crate) cat: usize,
    pub(crate) cat_anim: f32,
    pub(crate) sel: [usize; CATS.len()],
    pub(crate) scroll: [f32; CATS.len()],
    pub(crate) blade: Option<SongList>,
    pub(crate) blade_anim: f32,
    pub(crate) overlay: Option<Overlay>,
    pub(crate) toasts: Vec<Toast>,
    pub(crate) theme: Theme,
    pub(crate) vis: Vis,
    vis_buf: Vec<f32>,
    pub(crate) vis_mode: usize,
    pub(crate) vis_full: bool,
    /// C-90's speech bubble: (text, until, animation).
    pub(crate) mascot_say: Option<(String, f32, &'static str)>,
    leech_done: bool,
    // test scripts
    script: VecDeque<String>,
    script_at: f32,
    shot: Option<PathBuf>,
    quitting: bool,
}

impl App {
    pub fn new(start: Start, jobs: Jobs) -> App {
        let audio = &start.cfg.audio;
        let player = Player::new(start.http.clone(), start.paths.tmp.clone(), audio.volume, audio.exclusive);
        let theme = Theme::by_name(&start.cfg.theme);
        let mut app = App {
            paths: start.paths,
            lib: start.lib,
            cache: start.cache,
            http: start.http,
            jobs,
            demo: start.demo,
            gfx: None,
            assets: None,
            batch: Batch::default(),
            shown: false,
            fullscreen: false,
            start_fullscreen: start.fullscreen,
            occluded: false,
            mods: ModifiersState::empty(),
            mouse: (0.0, 0.0),
            wheel: 0.0,
            hits: Vec::new(),
            gilrs: Gilrs::new().map_err(|e| log::info!("no gamepad support: {e}")).ok(),
            held: None,
            stick: None,
            t0: Instant::now(),
            last_frame: Instant::now(),
            busy_until: 0.0,
            boot_end: BOOT_S,
            player,
            queue: PlayQueue::new(),
            now: None,
            next: None,
            ps: audio::PlayState::default(),
            handled_end: None,
            fail_streak: 0,
            last_note: None,
            scrobbled: false,
            started_ms: 0,
            vol_shown: -10.0,
            playlists: Vec::new(),
            albums: Vec::new(),
            pl_lists: Vec::new(),
            stats: None,
            stats_error: None,
            stats_at: -1000.0,
            search: SearchState::default(),
            search_due: None,
            marks: HashMap::new(),
            covers: HashMap::new(),
            cover_lru: VecDeque::new(),
            loaded: HashSet::new(),
            cat: Cat::Playlists.index(),
            cat_anim: Cat::Playlists.index() as f32,
            sel: [0; CATS.len()],
            scroll: [0.0; CATS.len()],
            blade: None,
            blade_anim: 0.0,
            overlay: None,
            toasts: Vec::new(),
            theme,
            vis: Vis::new(),
            vis_buf: Vec::with_capacity(audio::VIS_LEN),
            vis_mode: 0,
            vis_full: false,
            mascot_say: None,
            leech_done: false,
            script: start.script.iter().flat_map(|s| s.split(';')).map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect(),
            script_at: 0.0,
            shot: None,
            quitting: false,
            cfg: start.cfg,
        };
        if let Some(n) = start.notice {
            app.toast(&n, true);
        }
        if app.demo {
            app.say("Demo library! Connect your Navidrome in Settings.", "explain", 7.0);
        }
        if start.show_leech {
            app.leech_done = true;
            app.overlay = Some(Overlay::Leech {
                text: "You've taken 812 songs and shared 3. Soulseek runs on sharing: open your share folder.".into(),
                can_silence: true,
                sel: 0,
                since: 0.0,
            });
        }
        app.load_cached();
        app.refresh_all();
        app.jobs.run(Job::FlushScrobbles);
        app
    }

    pub(crate) fn time(&self) -> f32 {
        self.t0.elapsed().as_secs_f32()
    }

    pub(crate) fn lib(&self) -> Arc<Library> {
        self.lib.read().unwrap().clone()
    }

    pub(crate) fn has_plsync(&self) -> bool {
        self.lib().plsync().is_some()
    }

    pub(crate) fn boot_active(&self) -> bool {
        self.time() < self.boot_end
    }

    fn redraw(&self) {
        if let Some(g) = &self.gfx {
            g.window.request_redraw();
        }
    }

    pub(crate) fn toast(&mut self, text: &str, bad: bool) {
        let at = self.time();
        self.toasts.retain(|t| t.text != text);
        self.toasts.push(Toast { text: text.into(), bad, at });
        if self.toasts.len() > 3 {
            self.toasts.remove(0);
        }
    }

    /// C-90 says something (unless its comments are off); empty text: only the animation.
    pub(crate) fn say(&mut self, text: &str, tag: &'static str, secs: f32) {
        if self.cfg.quiet_mascot {
            return;
        }
        self.mascot_say = Some((text.into(), self.time() + secs, tag));
    }

    fn save_cfg(&mut self) {
        if let Err(e) = self.cfg.save(&self.paths.config) {
            self.toast(&format!("Couldn't save the settings: {e}"), true);
        }
    }

    // -- data -----------------------------------------------------------------------------------

    fn load_cached(&mut self) {
        let lib = self.lib();
        if let Some(c) = lib.cached_playlists() {
            self.playlists = c.value;
        }
        if let Some(c) = lib.cached_albums(plsync_core::models::AlbumList::Newest) {
            self.albums = c.value;
        }
        if let Some(c) = lib.cached_stats() {
            self.stats = Some(c.value);
        }
        if let Some(c) = lib.cache().get::<Vec<PlsyncPlaylist>>("pl.playlists") {
            self.pl_lists = c.value;
        }
    }

    fn refresh_all(&mut self) {
        self.jobs.run(Job::Playlists);
        self.jobs.run(Job::Albums);
        if self.has_plsync() {
            self.jobs.run(Job::PlsyncPlaylists);
            self.jobs.run(Job::Stats);
            self.stats_at = self.time();
        }
    }

    /// After connecting (or disconnecting) a server: a new library, nothing old shown.
    fn rebuild(&mut self) {
        let cache = if self.demo {
            Arc::new(Cache::in_memory().expect("in-memory cache"))
        } else {
            Cache::open(&self.paths.cache).map(Arc::new).unwrap_or_else(|e| {
                log::warn!("cache: {e}");
                Arc::new(Cache::in_memory().expect("in-memory cache"))
            })
        };
        self.cache = cache.clone();
        *self.lib.write().unwrap() = Arc::new(build_library(&self.cfg, self.demo, &self.http, cache));
        self.player.stop();
        self.queue = PlayQueue::new();
        self.now = None;
        self.next = None;
        self.playlists.clear();
        self.albums.clear();
        self.pl_lists.clear();
        self.stats = None;
        self.stats_error = None;
        self.marks.clear();
        self.search = SearchState::default();
        self.blade = None;
        self.loaded.clear();
        self.sel = [0; CATS.len()];
        if let Some(g) = &mut self.gfx {
            for c in self.covers.values() {
                if let Cover::Ready(t) = c {
                    g.free(*t);
                }
            }
        }
        self.covers.clear();
        self.cover_lru.clear();
        self.load_cached();
        self.refresh_all();
    }

    /// Navidrome ids of the Discover-style playlists and of the Kept playlist.
    pub(crate) fn discover_ids(&self) -> (HashSet<String>, HashSet<String>) {
        let stem = |m: &str| -> String {
            let f = m.rsplit(['/', '\\']).next().unwrap_or(m);
            f.trim_end_matches(".m3u8").trim_end_matches(".m3u").to_lowercase()
        };
        let (mut dn, mut kn) = (HashSet::new(), HashSet::new());
        for p in &self.pl_lists {
            let set = if p.discover {
                &mut dn
            } else if p.kind == "kept" {
                &mut kn
            } else {
                continue;
            };
            set.insert(p.name.to_lowercase());
            if let Some(m) = &p.m3u {
                set.insert(stem(m));
            }
        }
        let (mut d, mut k) = (HashSet::new(), HashSet::new());
        for p in &self.playlists {
            let n = p.name.to_lowercase();
            if dn.contains(&n) || (self.pl_lists.is_empty() && n.starts_with("discover")) {
                d.insert(p.id.clone());
            } else if kn.contains(&n) {
                k.insert(p.id.clone());
            }
        }
        (d, k)
    }

    fn plsync_names(&self) -> HashSet<String> {
        let mut out = HashSet::new();
        for p in &self.pl_lists {
            out.insert(p.name.to_lowercase());
            if let Some(m) = &p.m3u {
                let f = m.rsplit(['/', '\\']).next().unwrap_or(m);
                out.insert(f.trim_end_matches(".m3u8").trim_end_matches(".m3u").to_lowercase());
            }
        }
        out
    }

    fn playlist_item(p: &Playlist, me: &str, ours: &HashSet<String>, sub: Option<String>) -> Item {
        let mut s = sub.unwrap_or_else(|| format!("{} · {}", songs(p.song_count), long_duration(p.duration)));
        if let Some(o) = p.owner.as_deref().filter(|o| o.to_lowercase() != me) {
            s.push_str(&format!(" · by {o}"));
        }
        let badge = if p.name.starts_with(PLSYNC_PREFIX) || ours.contains(&p.name.to_lowercase()) { Some("plsync".into()) } else { None };
        Item { title: p.name.clone(), sub: s, icon: "playlist", cover: p.cover_art.clone(), badge, act: Act::Playlist(p.id.clone()) }
    }

    /// The rows of a category.
    pub(crate) fn items(&self, cat: Cat) -> Vec<Item> {
        let loading = |what: &str, icon| vec![Item::text(&format!("Loading {what}…"), "", icon, Act::None)];
        let me = self.lib().navidrome().credentials().username.to_lowercase();
        match cat {
            Cat::Playing => {
                let mut v = Vec::new();
                if let Some(i) = self.queue.current_index() {
                    let badge = if self.ps.paused { "paused" } else { "now" };
                    v.push(Item::song(&self.queue.songs()[i], Some(badge), Act::QueueJump(i)));
                }
                for i in self.queue.upcoming_indices(300) {
                    v.push(Item::song(&self.queue.songs()[i], None, Act::QueueJump(i)));
                }
                if v.is_empty() {
                    v.push(Item::text("Nothing playing yet", "Open a playlist or an album and press Enter", "play", Act::None));
                }
                v
            }
            Cat::Playlists => {
                let (d, k) = self.discover_ids();
                let ours = self.plsync_names();
                let v: Vec<Item> = self
                    .playlists
                    .iter()
                    .filter(|p| !d.contains(&p.id) && !k.contains(&p.id))
                    .map(|p| Self::playlist_item(p, &me, &ours, None))
                    .collect();
                match (v.is_empty(), self.loaded.contains("playlists")) {
                    (true, false) => loading("playlists", "playlist"),
                    (true, true) => vec![Item::text("No playlists yet", "Make one in Navidrome, or save a song", "playlist", Act::None)],
                    _ => v,
                }
            }
            Cat::Albums => {
                let v: Vec<Item> = self
                    .albums
                    .iter()
                    .map(|a| Item {
                        title: a.name.clone(),
                        sub: match a.year {
                            Some(y) if y > 0 => format!("{} · {y}", a.artist),
                            _ => a.artist.clone(),
                        },
                        icon: "grid",
                        cover: a.cover_art.clone(),
                        badge: None,
                        act: Act::Album(a.id.clone()),
                    })
                    .collect();
                match (v.is_empty(), self.loaded.contains("albums")) {
                    (true, false) => loading("albums", "grid"),
                    (true, true) => vec![Item::text("No albums", "Navidrome hasn't found any music yet", "grid", Act::None)],
                    _ => v,
                }
            }
            Cat::Discover => {
                let (d, k) = self.discover_ids();
                let ours = HashSet::new();
                let mut v: Vec<Item> = Vec::new();
                for p in self.playlists.iter().filter(|p| d.contains(&p.id)) {
                    v.push(Self::playlist_item(p, &me, &ours, Some(format!("{} · changes every week", songs(p.song_count)))));
                }
                for p in self.playlists.iter().filter(|p| k.contains(&p.id)) {
                    let mut it = Self::playlist_item(p, &me, &ours, Some(format!("{} you kept", songs(p.song_count))));
                    it.icon = "check";
                    v.push(it);
                }
                if v.is_empty() {
                    let sub = if self.has_plsync() { "plsync makes them on its weekly run" } else { "Connect plsync to see them" };
                    v.push(Item::text("No Discover playlists", sub, "discover", Act::None));
                }
                v
            }
            Cat::Search => {
                let s = &self.search;
                let status = if s.busy {
                    "Searching…".to_string()
                } else if let Some(e) = &s.error {
                    e.clone()
                } else if let Some(r) = &s.results {
                    format!("{} songs · {} albums", r.songs.len(), r.albums.len())
                } else {
                    "Songs, albums, artists".to_string()
                };
                let title = if s.query.is_empty() { "Type to search…".to_string() } else { s.query.clone() };
                let mut v = vec![Item { title, sub: status, icon: "search", cover: None, badge: None, act: Act::SearchField }];
                if let Some(r) = &s.results {
                    for (i, song) in r.songs.iter().enumerate() {
                        v.push(Item::song(song, None, Act::SearchSong(i)));
                    }
                    for a in &r.albums {
                        v.push(Item {
                            title: a.name.clone(),
                            sub: format!("Album · {}", a.artist),
                            icon: "grid",
                            cover: a.cover_art.clone(),
                            badge: None,
                            act: Act::Album(a.id.clone()),
                        });
                    }
                }
                v
            }
            Cat::Visualizer => VisMode::ALL
                .iter()
                .enumerate()
                .map(|(i, m)| Item {
                    title: m.name().into(),
                    sub: m.about().into(),
                    icon: "monitor",
                    cover: None,
                    badge: (i == self.vis_mode).then(|| "on".into()),
                    act: Act::Vis(i),
                })
                .collect(),
            Cat::Soulseek => {
                if !self.has_plsync() {
                    return vec![Item::text("Connect plsync", "See what you give and take on Soulseek", "key", Act::Set(Setting::Plsync))];
                }
                let Some(st) = &self.stats else {
                    return match &self.stats_error {
                        Some(e) => vec![Item::text("Couldn't load the stats", e, "failed", Act::RefreshStats)],
                        None => loading("stats", "download"),
                    };
                };
                let stat = |title: &str, value: String, sub: String, icon| Item {
                    title: title.into(),
                    sub,
                    icon,
                    cover: None,
                    badge: Some(value),
                    act: Act::None,
                };
                vec![
                    stat("Given", st.uploaded.to_string(), format!("songs others took from you · {}", bytes(st.uploaded_bytes)), "owned"),
                    stat("Taken", st.downloaded.to_string(), "songs plsync downloaded".into(), "download"),
                    stat(
                        "Ratio",
                        st.ratio.map(|r| format!("{r:.2}")).unwrap_or_else(|| "–".into()),
                        verdict_text(&st.verdict).into(),
                        "sync",
                    ),
                    stat("People served", st.people_served.to_string(), "different people you shared with".into(), "check"),
                    stat(
                        "Shared",
                        st.shared_files.map(|f| f.to_string()).unwrap_or_else(|| "–".into()),
                        match st.shared_folders {
                            Some(d) => format!("files in {d} folders on the network"),
                            None => "files on the network".into(),
                        },
                        "folder",
                    ),
                    Item::text("Refresh", "Ask plsync again", "sync", Act::RefreshStats),
                ]
            }
            Cat::Settings => {
                let on = |b: bool| if b { "On" } else { "Off" };
                let host = |u: &str| u.split("://").nth(1).unwrap_or(u).trim_end_matches('/').to_string();
                let lib = self.lib();
                let nd = lib.navidrome().credentials();
                let (nd_sub, nd_badge) = if self.demo {
                    ("Demo library: connect your own".to_string(), "demo")
                } else {
                    (format!("{} @ {}", nd.username, host(&nd.server)), "connected")
                };
                let (pl_sub, pl_badge) = match (&self.cfg.plsync, self.demo) {
                    (Some(l), _) => (host(&l.server), "connected"),
                    (None, true) => ("Demo: connect your own (optional)".to_string(), "demo"),
                    (None, false) => ("Optional: Discover, Keep, Soulseek stats".to_string(), "off"),
                };
                let a = &self.cfg.audio;
                vec![
                    Item::setting("Navidrome", nd_sub, "home", nd_badge, Setting::Navidrome),
                    Item::setting("plsync", pl_sub, "sync", pl_badge, Setting::Plsync),
                    Item::setting("Theme", "The web UI's palettes".into(), "palette", self.theme.name, Setting::Theme),
                    Item::setting("Exclusive audio", "Bit-perfect: the player takes the device".into(), "key", on(a.exclusive), Setting::Exclusive),
                    Item::setting(
                        "Exclusive in fullscreen",
                        "Switch to exclusive audio in fullscreen".into(),
                        "monitor",
                        on(a.exclusive_in_fullscreen),
                        Setting::ExclusiveFullscreen,
                    ),
                    Item::setting("ReplayGain", "Even loudness from the tags".into(), "weekly", &a.replay_gain, Setting::ReplayGain),
                    Item::setting(
                        "Streaming quality",
                        "Ask Navidrome for smaller files".into(),
                        "download",
                        &a.max_kbps.map(|k| format!("{k}k")).unwrap_or_else(|| "original".into()),
                        Setting::Quality,
                    ),
                    Item::setting("C-90's comments", "The mascot's speech bubbles".into(), "discover", on(!self.cfg.quiet_mascot), Setting::Mascot),
                    Item::setting("Fullscreen", "F11 or Alt+Enter".into(), "grid", on(self.fullscreen), Setting::Fullscreen),
                    Item::setting("About", format!("plsync-player {}", plsync_core::VERSION), "folder", "", Setting::About),
                ]
            }
        }
    }

    fn current_act(&self) -> Act {
        let items = self.items(CATS[self.cat]);
        items.get(self.sel[self.cat]).map(|i| i.act.clone()).unwrap_or(Act::None)
    }

    /// The song the menu is about.
    fn selected_song(&self) -> Option<Song> {
        if let Some(b) = &self.blade {
            return b.songs.get(b.sel).cloned();
        }
        match self.current_act() {
            Act::QueueJump(i) => self.queue.songs().get(i).cloned(),
            Act::SearchSong(i) => self.search.results.as_ref().and_then(|r| r.songs.get(i).cloned()),
            _ => None,
        }
    }

    // -- playback -------------------------------------------------------------------------------

    fn load_for(&self, song: &Song) -> Load {
        let lib = self.lib();
        let a = &self.cfg.audio;
        // transcoded streams come as MP3 (the decoder has no Opus)
        let (url, ext) = match a.max_kbps {
            Some(k) => (lib.navidrome().stream_url(&song.id, Some(k), Some("mp3")), Some("mp3".to_string())),
            None => (lib.navidrome().stream_url(&song.id, None, None), song.suffix.clone()),
        };
        let rg = song.replay_gain.clone().unwrap_or_default();
        let gain = match a.replay_gain.as_str() {
            "track" => audio::decode::gain_factor(rg.track_gain, rg.track_peak),
            "album" => audio::decode::gain_factor(rg.album_gain.or(rg.track_gain), rg.album_peak.or(rg.track_peak)),
            _ => 1.0,
        };
        Load { media: Media::Url(url), ext, gain }
    }

    fn play_list(&mut self, songs: Vec<Song>, start: usize, source: String) {
        if songs.is_empty() {
            return;
        }
        self.queue.play(songs, start, source);
        self.fail_streak = 0;
        self.start_current();
    }

    fn start_current(&mut self) {
        let Some(song) = self.queue.current().cloned() else {
            self.player.stop();
            self.now = None;
            return;
        };
        let tid = self.player.play(self.load_for(&song));
        self.jobs.run(Job::NowPlaying(song.id.clone()));
        self.now = Some((tid, song));
        self.next = None;
        self.scrobbled = false;
        self.started_ms = now_ms();
        self.prefetch_next();
    }

    /// Tell the player what follows, so it can play on without a gap.
    fn prefetch_next(&mut self) {
        if self.now.is_none() {
            return;
        }
        match self.queue.peek_next_index() {
            Some(i) => {
                let song = self.queue.songs()[i].clone();
                let tid = self.player.queue_next(self.load_for(&song));
                self.next = Some((tid, i));
            }
            None => self.next = None,
        }
    }

    fn update_playback(&mut self) {
        self.ps = self.player.state();
        // the player moved on to the song we queued (gapless)
        if let (Some((tid, _)), Some(heard), Some((ntid, idx))) = (&self.now, self.ps.track, self.next) {
            if heard != *tid && heard == ntid {
                self.queue.jump(idx);
                let song = self.queue.songs()[idx].clone();
                self.jobs.run(Job::NowPlaying(song.id.clone()));
                self.now = Some((ntid, song));
                self.next = None;
                self.scrobbled = false;
                self.started_ms = now_ms();
                self.prefetch_next();
            }
        }
        if let Some(n) = self.ps.exclusive_note.clone() {
            if self.last_note.as_ref() != Some(&n) {
                self.toast(&n, true);
                self.last_note = Some(n);
            }
        }
        if let Some(e) = self.ps.ended {
            if self.handled_end != Some(e) && self.now.as_ref().map(|n| n.0) == Some(e) {
                self.handled_end = Some(e);
                if let Some(err) = self.ps.error.clone() {
                    let title = self.now.as_ref().map(|n| n.1.title.clone()).unwrap_or_default();
                    self.toast(&format!("Couldn't play “{title}”: {err}"), true);
                    self.fail_streak += 1;
                    if self.fail_streak < 4 && self.queue.skip_next().is_some() {
                        self.start_current();
                    }
                }
            }
        }
        if self.ps.playing && self.ps.pos_s > 2.0 {
            self.fail_streak = 0;
        }
        // scrobble at half the song (or 4 minutes)
        if !self.scrobbled && self.ps.playing {
            if let Some((_, song)) = &self.now {
                let d = self.ps.duration_s.max(song.duration as f64);
                if d > 30.0 && self.ps.pos_s >= (d / 2.0).min(240.0) {
                    self.jobs.run(Job::Played(song.id.clone(), self.started_ms));
                    self.scrobbled = true;
                }
            }
        }
    }

    pub(crate) fn song_ended(&self) -> bool {
        match (&self.now, self.ps.ended) {
            (Some((t, _)), Some(e)) => *t == e,
            (None, _) => true,
            _ => false,
        }
    }

    fn play_pause(&mut self) {
        if self.song_ended() {
            if self.queue.current().is_some() {
                self.start_current();
            } else if let Some(b) = &self.blade {
                let (songs, sel, title) = (b.songs.clone(), b.sel, b.title.clone());
                self.play_list(songs, sel, title);
            }
            return;
        }
        let p = !self.ps.paused;
        self.player.set_paused(p);
        self.ps.paused = p;
    }

    fn skip_next(&mut self) {
        if self.queue.skip_next().is_some() {
            self.start_current();
        } else {
            self.toast("That was the last song", false);
        }
    }

    fn skip_prev(&mut self) {
        if self.ps.pos_s > 3.0 && !self.song_ended() {
            self.player.seek(0.0);
        } else if self.queue.skip_prev().is_some() {
            self.start_current();
        }
    }

    fn seek_by(&mut self, d: f64) {
        if self.now.is_some() && !self.song_ended() {
            let to = (self.ps.pos_s + d).clamp(0.0, (self.ps.duration_s - 1.0).max(0.0));
            self.player.seek(to);
        }
    }

    fn apply_exclusive(&mut self) {
        let a = &self.cfg.audio;
        let on = a.exclusive || (self.fullscreen && a.exclusive_in_fullscreen);
        self.player.set_exclusive(on);
    }

    fn toggle_fullscreen(&mut self) {
        let Some(g) = &self.gfx else { return };
        self.fullscreen = !self.fullscreen;
        g.window.set_fullscreen(self.fullscreen.then_some(Fullscreen::Borderless(None)));
        self.apply_exclusive();
    }

    // -- opening things ---------------------------------------------------------------------------

    fn open_playlist(&mut self, id: &str) {
        let p = self.playlists.iter().find(|p| p.id == id).cloned().unwrap_or_default();
        let (d, _) = self.discover_ids();
        let songs = self.lib().cached_playlist(id).map(|c| c.value.songs).unwrap_or_default();
        let key = format!("pl:{id}");
        self.blade = Some(SongList {
            key: key.clone(),
            title: p.name.clone(),
            sub: format!("{} · {}", self::songs(p.song_count), long_duration(p.duration)),
            cover: p.cover_art.clone(),
            songs: songs.clone(),
            sel: 0,
            scroll: 0.0,
            loading: true,
            error: None,
            discover: d.contains(id),
        });
        self.blade_anim = 0.0;
        self.jobs.run(Job::Playlist { id: id.into(), changed: p.changed.clone() });
        self.ask_marks(songs);
    }

    fn open_album(&mut self, id: &str) {
        let a = self
            .albums
            .iter()
            .chain(self.search.results.iter().flat_map(|r| r.albums.iter()))
            .find(|a| a.id == id)
            .cloned()
            .unwrap_or_default();
        self.blade = Some(SongList {
            key: format!("al:{id}"),
            title: if a.name.is_empty() { "Album".into() } else { a.name.clone() },
            sub: a.artist.clone(),
            cover: a.cover_art.clone(),
            songs: Vec::new(),
            sel: 0,
            scroll: 0.0,
            loading: true,
            error: None,
            discover: false,
        });
        self.blade_anim = 0.0;
        self.jobs.run(Job::Album { id: id.into() });
    }

    fn ask_marks(&mut self, songs: Vec<Song>) {
        if !songs.is_empty() && self.has_plsync() {
            self.jobs.run(Job::Marks(songs));
        }
    }

    fn fill_blade(&mut self, key: &str, songs: Vec<Song>, title: Option<(String, String, Option<String>)>) {
        let Some(b) = self.blade.as_mut().filter(|b| b.key == key) else { return };
        b.songs = songs;
        b.loading = false;
        b.error = None;
        b.sel = b.sel.min(b.songs.len().saturating_sub(1));
        if let Some((t, s, c)) = title {
            b.title = t;
            b.sub = s;
            if c.is_some() {
                b.cover = c;
            }
        }
        let songs = b.songs.clone();
        self.ask_marks(songs);
    }

    fn run_search(&mut self) {
        let q = self.search.query.trim().to_string();
        if q.chars().count() < 2 {
            self.search.results = None;
            self.search.busy = false;
            return;
        }
        if q == self.search.sent && self.search.results.is_some() {
            return;
        }
        self.search.sent = q.clone();
        self.search.busy = true;
        self.jobs.run(Job::Search(q));
    }

    fn set_cat(&mut self, i: usize) {
        if i >= CATS.len() {
            return;
        }
        self.cat = i;
        self.blade = None;
        if CATS[i] == Cat::Soulseek && self.has_plsync() {
            if self.time() - self.stats_at > 60.0 {
                self.stats_at = self.time();
                self.jobs.run(Job::Stats);
            }
            self.say_stats();
        }
    }

    fn say_stats(&mut self) {
        if let Some(text) = self.stats.as_ref().and_then(|s| s.mascot.as_ref()).map(|m| m.text.clone()) {
            let tag = match self.stats.as_ref().map(|s| s.verdict.as_str()) {
                Some("praise") => "success",
                Some("leech") => "talk_angry",
                Some("nudge") => "explain",
                _ => "talk",
            };
            self.say(&text, tag, 9.0);
        }
    }

    fn maybe_leech(&mut self) {
        if self.leech_done || self.overlay.is_some() {
            return;
        }
        let leech = self.stats.as_ref().and_then(|s| s.mascot.as_ref()).and_then(|m| m.leech.clone());
        if let Some(l) = leech {
            self.leech_done = true;
            self.overlay = Some(Overlay::Leech { text: l.text, can_silence: l.can_silence, sel: 0, since: self.time() });
            self.jobs.run(Job::Mascot(MascotEvent::LeechSeen));
        }
    }

    // -- menus and sheets -------------------------------------------------------------------------

    fn open_menu(&mut self) {
        let Some(song) = self.selected_song() else { return };
        let mut items = vec![MenuItem::Play, MenuItem::PlayNext, MenuItem::AddToQueue, MenuItem::Save];
        if self.marks.get(&song.id).map(|m| m.can_keep()).unwrap_or(false) {
            items.push(MenuItem::Keep);
        }
        if self.has_plsync() {
            items.push(MenuItem::Wrong);
        }
        items.push(MenuItem::Star(!song.is_starred()));
        let in_album = self.blade.as_ref().map(|b| b.key.starts_with("al:")).unwrap_or(false);
        if song.album_id.is_some() && !in_album {
            items.push(MenuItem::GoToAlbum);
        }
        if self.blade.as_ref().map(|b| b.songs.len() > 1).unwrap_or(false) {
            items.push(MenuItem::Shuffle);
        }
        self.overlay = Some(Overlay::Menu { song, items, sel: 0 });
    }

    fn menu_do(&mut self, item: MenuItem, song: Song) {
        match item {
            MenuItem::Play => self.ok(),
            MenuItem::PlayNext => {
                let idle = self.song_ended();
                self.queue.play_next(song);
                if idle {
                    self.skip_or_start();
                } else {
                    self.prefetch_next();
                }
                self.toast("Plays next", false);
            }
            MenuItem::AddToQueue => {
                let idle = self.song_ended() && self.queue.is_empty();
                self.queue.append(song);
                if idle {
                    self.start_current();
                } else if self.next.is_none() {
                    self.prefetch_next();
                }
                self.toast("Added to the queue", false);
            }
            MenuItem::Save => {
                self.jobs.run(Job::SaveTargets(song.clone()));
                self.overlay = Some(Overlay::Save { song, targets: None, sel: 0, error: None });
            }
            MenuItem::Keep => self.jobs.run(Job::Keep(song)),
            MenuItem::Wrong => self.overlay = Some(Overlay::Wrong { song, sel: 0, field: String::new() }),
            MenuItem::Star(on) => {
                self.jobs.run(Job::Star(song.id.clone(), on));
                let mark = on.then(|| "now".to_string());
                if let Some(b) = &mut self.blade {
                    for s in b.songs.iter_mut().filter(|s| s.id == song.id) {
                        s.starred = mark.clone();
                    }
                }
            }
            MenuItem::GoToAlbum => {
                if let Some(id) = song.album_id {
                    self.open_album(&id);
                }
            }
            MenuItem::Shuffle => {
                if let Some(b) = &self.blade {
                    let (songs, title) = (b.songs.clone(), b.title.clone());
                    self.queue.set_shuffle(true);
                    let start = fastrand::usize(..songs.len());
                    self.play_list(songs, start, title);
                    self.toast("Shuffle on", false);
                }
            }
        }
    }

    /// After "play next" when nothing played: start at that song.
    fn skip_or_start(&mut self) {
        if self.now.is_some() {
            // the song that ended is still "current": step onto the new one
            let _ = self.queue.skip_next();
        }
        self.start_current();
    }

    fn form_navidrome(&self) -> Form {
        let (server, user) = match (&self.cfg.navidrome, self.demo) {
            (Some(c), _) => (c.server.clone(), c.username.clone()),
            _ => ("http://".into(), String::new()),
        };
        Form {
            kind: FormKind::Navidrome,
            fields: vec![
                Field::new("Server", server, false, "e.g. http://192.168.1.20:4533"),
                Field::new("User", user, false, ""),
                Field::new("Password", String::new(), true, "Kept as a salted token, never as the password"),
            ],
            sel: 0,
            busy: false,
            error: None,
        }
    }

    fn form_plsync(&self) -> Form {
        let server = self.cfg.plsync.as_ref().map(|l| l.server.clone()).unwrap_or_else(|| "http://".into());
        Form {
            kind: FormKind::Plsync,
            fields: vec![
                Field::new("plsync address", server, false, "The web UI's address"),
                Field::new("App token", String::new(), true, "plsync → Settings → Apps → New app token (empty: disconnect)"),
            ],
            sel: 0,
            busy: false,
            error: None,
        }
    }

    fn submit_form(&mut self, mut f: Form) -> Option<Form> {
        let val = |i: usize| f.fields.get(i).map(|x| x.value.trim().to_string()).unwrap_or_default();
        let server = |s: String| if s.contains("://") { s } else { format!("http://{s}") };
        match &f.kind {
            FormKind::Navidrome => {
                let (s, u, p) = (val(0), val(1), f.fields[2].value.clone());
                if s.trim_end_matches('/').ends_with("//") || s.is_empty() || u.is_empty() || p.is_empty() {
                    f.error = Some("Fill in the server, the user and the password.".into());
                    return Some(f);
                }
                self.jobs.run(Job::ConnectNavidrome { server: server(s), user: u, password: p });
                f.busy = true;
                f.error = None;
                Some(f)
            }
            FormKind::Plsync => {
                let (s, t) = (val(0), val(1));
                if t.is_empty() {
                    if self.cfg.plsync.take().is_some() {
                        self.save_cfg();
                        self.rebuild();
                        self.toast("plsync disconnected", false);
                    }
                    return None;
                }
                if s.trim_end_matches('/').ends_with("//") || s.is_empty() {
                    f.error = Some("Fill in plsync's address.".into());
                    return Some(f);
                }
                self.jobs.run(Job::ConnectPlsync { server: server(s), token: t });
                f.busy = true;
                f.error = None;
                Some(f)
            }
            FormKind::NewPlaylist(song) => {
                let name = val(0);
                if name.is_empty() {
                    f.error = Some("Give the playlist a name.".into());
                    return Some(f);
                }
                self.jobs.run(Job::SaveNew((**song).clone(), name));
                None
            }
        }
    }

    fn setting(&mut self, s: Setting) {
        match s {
            Setting::Navidrome => self.overlay = Some(Overlay::Form(self.form_navidrome())),
            Setting::Plsync => self.overlay = Some(Overlay::Form(self.form_plsync())),
            Setting::Theme => {
                self.theme = self.theme.next();
                self.cfg.theme = self.theme.name.into();
                self.save_cfg();
            }
            Setting::Exclusive => {
                self.cfg.audio.exclusive = !self.cfg.audio.exclusive;
                self.apply_exclusive();
                self.save_cfg();
            }
            Setting::ExclusiveFullscreen => {
                self.cfg.audio.exclusive_in_fullscreen = !self.cfg.audio.exclusive_in_fullscreen;
                self.apply_exclusive();
                self.save_cfg();
            }
            Setting::ReplayGain => {
                self.cfg.audio.replay_gain = match self.cfg.audio.replay_gain.as_str() {
                    "album" => "track",
                    "track" => "off",
                    _ => "album",
                }
                .into();
                self.save_cfg();
            }
            Setting::Quality => {
                self.cfg.audio.max_kbps = match self.cfg.audio.max_kbps {
                    None => Some(320),
                    Some(320) => Some(192),
                    Some(192) => Some(128),
                    _ => None,
                };
                self.save_cfg();
            }
            Setting::Mascot => {
                self.cfg.quiet_mascot = !self.cfg.quiet_mascot;
                if self.cfg.quiet_mascot {
                    self.mascot_say = None;
                }
                self.save_cfg();
            }
            Setting::Fullscreen => self.toggle_fullscreen(),
            Setting::About => {}
        }
    }

    // -- input ------------------------------------------------------------------------------------

    fn ok(&mut self) {
        if let Some(b) = &self.blade {
            if !b.songs.is_empty() {
                let (songs, sel, title) = (b.songs.clone(), b.sel, b.title.clone());
                self.play_list(songs, sel, title);
            }
            return;
        }
        match self.current_act() {
            Act::None => {}
            Act::Playlist(id) => self.open_playlist(&id),
            Act::Album(id) => self.open_album(&id),
            Act::QueueJump(i) => {
                if self.queue.jump(i).is_some() {
                    self.start_current();
                }
            }
            Act::SearchField => {
                self.search.sent.clear();
                self.run_search();
            }
            Act::SearchSong(i) => {
                if let Some(r) = &self.search.results {
                    let songs = r.songs.clone();
                    let src = format!("Search · {}", self.search.sent);
                    self.play_list(songs, i, src);
                }
            }
            Act::Vis(i) => {
                self.vis_mode = i;
                self.vis_full = true;
            }
            Act::Set(s) => self.setting(s),
            Act::RefreshStats => {
                self.stats_at = self.time();
                self.stats_error = None;
                self.jobs.run(Job::Stats);
            }
        }
    }

    fn move_sel(&mut self, d: i64) {
        if let Some(b) = &mut self.blade {
            let n = b.songs.len() as i64;
            if n > 0 {
                b.sel = (b.sel as i64 + d).clamp(0, n - 1) as usize;
            }
            return;
        }
        let n = self.items(CATS[self.cat]).len() as i64;
        let s = &mut self.sel[self.cat];
        *s = (*s as i64 + d).clamp(0, (n - 1).max(0)) as usize;
    }

    pub(crate) fn command(&mut self, c: Cmd) {
        self.busy_until = self.time() + 0.5;
        if self.boot_active() {
            self.boot_end = 0.0;
            return;
        }
        if self.overlay.is_some() {
            self.overlay_cmd(c);
            return;
        }
        if self.vis_full {
            match c {
                Cmd::Back | Cmd::Ok | Cmd::VisFull => {
                    self.vis_full = false;
                    return;
                }
                Cmd::Left | Cmd::Up => {
                    self.vis_mode = (self.vis_mode + VisMode::ALL.len() - 1) % VisMode::ALL.len();
                    return;
                }
                Cmd::Right | Cmd::Down => {
                    self.vis_mode = (self.vis_mode + 1) % VisMode::ALL.len();
                    return;
                }
                _ => {}
            }
        }
        match c {
            Cmd::Up => self.move_sel(-1),
            Cmd::Down => self.move_sel(1),
            Cmd::PageUp => self.move_sel(-8),
            Cmd::PageDown => self.move_sel(8),
            Cmd::Home => self.move_sel(-100_000),
            Cmd::End => self.move_sel(100_000),
            Cmd::Left => {
                if self.blade.is_some() {
                    self.blade = None;
                } else if self.cat > 0 {
                    self.set_cat(self.cat - 1);
                }
            }
            Cmd::Right => {
                if self.blade.is_none() && self.cat + 1 < CATS.len() {
                    self.set_cat(self.cat + 1);
                }
            }
            Cmd::Ok => self.ok(),
            Cmd::Back => {
                if self.blade.is_some() {
                    self.blade = None;
                } else if CATS[self.cat] == Cat::Search && !self.search.query.is_empty() && self.sel[self.cat] == 0 {
                    self.search.query.pop();
                    self.search_due = Some(self.time() + 0.35);
                }
            }
            Cmd::Menu => self.open_menu(),
            Cmd::PlayPause => self.play_pause(),
            Cmd::Next => self.skip_next(),
            Cmd::Prev => self.skip_prev(),
            Cmd::SeekBack => self.seek_by(-10.0),
            Cmd::SeekFwd => self.seek_by(10.0),
            Cmd::VolUp | Cmd::VolDown => {
                let d = if c == Cmd::VolUp { 0.05 } else { -0.05 };
                let v = ((self.player.volume() + d) * 20.0).round() / 20.0;
                self.player.set_volume(v.clamp(0.0, 1.0));
                self.cfg.audio.volume = self.player.volume();
                self.vol_shown = self.time();
            }
            Cmd::Fullscreen => self.toggle_fullscreen(),
            Cmd::Search => {
                self.set_cat(Cat::Search.index());
                self.sel[self.cat] = 0;
            }
            Cmd::Help => self.overlay = Some(Overlay::Help),
            Cmd::VisFull => self.vis_full = !self.vis_full,
            Cmd::Theme => self.setting(Setting::Theme),
            Cmd::Shuffle => {
                let on = !self.queue.shuffle();
                self.queue.set_shuffle(on);
                self.prefetch_next();
                self.toast(if on { "Shuffle on" } else { "Shuffle off" }, false);
            }
            Cmd::Repeat => {
                self.queue.repeat = match self.queue.repeat {
                    Repeat::Off => Repeat::All,
                    Repeat::All => Repeat::One,
                    Repeat::One => Repeat::Off,
                };
                self.prefetch_next();
                let msg = match self.queue.repeat {
                    Repeat::Off => "Repeat off",
                    Repeat::All => "Repeat all",
                    Repeat::One => "Repeat this song",
                };
                self.toast(msg, false);
            }
        }
    }

    fn overlay_rows(&self) -> usize {
        match &self.overlay {
            Some(Overlay::Menu { items, .. }) => items.len(),
            Some(Overlay::Save { targets, .. }) => 1 + targets.as_ref().map(|t| t.len()).unwrap_or(0),
            Some(Overlay::Wrong { .. }) => WRONG_ROWS,
            Some(Overlay::Form(f)) => f.rows(),
            Some(Overlay::Leech { can_silence, .. }) => 1 + *can_silence as usize,
            Some(Overlay::Help) | None => 1,
        }
    }

    fn overlay_sel(&mut self) -> Option<&mut usize> {
        match &mut self.overlay {
            Some(Overlay::Menu { sel, .. })
            | Some(Overlay::Save { sel, .. })
            | Some(Overlay::Wrong { sel, .. })
            | Some(Overlay::Leech { sel, .. }) => Some(sel),
            Some(Overlay::Form(f)) => Some(&mut f.sel),
            _ => None,
        }
    }

    fn overlay_cmd(&mut self, c: Cmd) {
        let rows = self.overlay_rows();
        match c {
            Cmd::Up | Cmd::Down => {
                if let Some(s) = self.overlay_sel() {
                    *s = if c == Cmd::Up { (*s + rows - 1) % rows } else { (*s + 1) % rows };
                }
                return;
            }
            Cmd::Back | Cmd::Menu => {
                self.overlay = None;
                return;
            }
            Cmd::Ok => {}
            Cmd::PlayPause => {
                // Space types in fields (handled before), elsewhere it still plays/pauses
                self.play_pause();
                return;
            }
            _ => {
                if matches!(self.overlay, Some(Overlay::Help)) {
                    self.overlay = None;
                }
                return;
            }
        }
        let Some(ov) = self.overlay.take() else { return };
        match ov {
            Overlay::Menu { song, items, sel } => {
                if let Some(&item) = items.get(sel) {
                    self.menu_do(item, song);
                }
            }
            Overlay::Save { song, targets, sel, error } => {
                if sel == 0 {
                    self.overlay = Some(Overlay::Form(Form {
                        kind: FormKind::NewPlaylist(Box::new(song)),
                        fields: vec![Field::new("Name", String::new(), false, "")],
                        sel: 0,
                        busy: false,
                        error: None,
                    }));
                    return;
                }
                match targets.as_ref().and_then(|t| t.get(sel - 1)) {
                    Some(t) if t.contains || !t.can_add => {
                        let already = format!("Already in “{}”", t.playlist.name);
                        self.toast(t.note.as_deref().filter(|_| !t.contains).unwrap_or(&already), false);
                        self.overlay = Some(Overlay::Save { song, targets, sel, error });
                    }
                    Some(t) => self.jobs.run(Job::Save(song, t.playlist.clone())),
                    None => self.overlay = Some(Overlay::Save { song, targets, sel, error }),
                }
            }
            Overlay::Wrong { song, sel, field } => match sel {
                0 => self.jobs.run(Job::Wrong(song, WrongAction::AnotherFile, None)),
                1 | 2 => {
                    let r = Some(field.trim().to_string()).filter(|s| !s.is_empty());
                    self.jobs.run(Job::Wrong(song, WrongAction::AnotherSong, r));
                }
                _ => {}
            },
            Overlay::Form(f) => {
                let n = f.fields.len();
                if f.sel < n {
                    let mut f = f;
                    f.sel += 1;
                    self.overlay = Some(Overlay::Form(f));
                } else if f.sel == n {
                    if f.busy {
                        self.overlay = Some(Overlay::Form(f));
                    } else {
                        self.overlay = self.submit_form(f).map(Overlay::Form);
                    }
                }
            }
            Overlay::Leech { sel, .. } => {
                if sel == 1 {
                    self.jobs.run(Job::Mascot(MascotEvent::LeechOff));
                    self.toast("C-90 won't bring it up again.", false);
                } else {
                    self.say("Thanks. Open that share folder and we're good.", "explain", 6.0);
                }
            }
            Overlay::Help => {}
        }
    }

    /// Where typed text goes, if anywhere.
    fn text_target(&mut self) -> Option<&mut String> {
        match &mut self.overlay {
            Some(Overlay::Form(f)) if !f.busy => {
                let sel = f.sel;
                f.fields.get_mut(sel).map(|x| &mut x.value)
            }
            Some(Overlay::Wrong { sel: 2, field, .. }) => Some(field),
            Some(_) => None,
            None if self.blade.is_none() && !self.vis_full && CATS[self.cat] == Cat::Search && self.sel[self.cat] == 0 => {
                Some(&mut self.search.query)
            }
            None => None,
        }
    }

    fn on_key(&mut self, ev: KeyEvent) {
        if ev.state != ElementState::Pressed {
            return;
        }
        let (ctrl, alt) = (self.mods.control_key(), self.mods.alt_key());
        if !self.boot_active() {
            let searching = self.overlay.is_none() && CATS[self.cat] == Cat::Search;
            let mut typed = false;
            if let Some(target) = self.text_target() {
                match &ev.logical_key {
                    Key::Named(NamedKey::Backspace) => {
                        target.pop();
                        typed = true;
                    }
                    Key::Character(c) if ctrl && c.eq_ignore_ascii_case("v") => {
                        if let Some(clip) = crate::sys::clipboard_text() {
                            target.push_str(clip.trim());
                        }
                        typed = true;
                    }
                    _ if !ctrl && !alt => {
                        if let Some(txt) = &ev.text {
                            let printable: String = txt.chars().filter(|c| !c.is_control()).collect();
                            if !printable.is_empty() {
                                target.push_str(&printable);
                                typed = true;
                            }
                        }
                    }
                    _ => {}
                }
            }
            if typed {
                self.busy_until = self.time() + 0.5;
                if searching {
                    self.search_due = Some(self.time() + 0.35);
                }
                return;
            }
        }
        if let Some(c) = self.key_cmd(&ev.logical_key) {
            self.command(c);
        }
    }

    fn key_cmd(&self, key: &Key) -> Option<Cmd> {
        let (shift, alt, ctrl) = (self.mods.shift_key(), self.mods.alt_key(), self.mods.control_key());
        Some(match key {
            Key::Named(n) => match n {
                NamedKey::ArrowUp => Cmd::Up,
                NamedKey::ArrowDown => Cmd::Down,
                NamedKey::ArrowLeft if shift => Cmd::SeekBack,
                NamedKey::ArrowRight if shift => Cmd::SeekFwd,
                NamedKey::ArrowLeft => Cmd::Left,
                NamedKey::ArrowRight => Cmd::Right,
                NamedKey::PageUp => Cmd::PageUp,
                NamedKey::PageDown => Cmd::PageDown,
                NamedKey::Home => Cmd::Home,
                NamedKey::End => Cmd::End,
                NamedKey::Enter if alt => Cmd::Fullscreen,
                NamedKey::Enter => Cmd::Ok,
                NamedKey::Escape | NamedKey::Backspace | NamedKey::BrowserBack => Cmd::Back,
                NamedKey::Space => Cmd::PlayPause,
                NamedKey::Tab | NamedKey::ContextMenu => Cmd::Menu,
                NamedKey::F11 => Cmd::Fullscreen,
                NamedKey::F1 => Cmd::Help,
                NamedKey::MediaPlayPause | NamedKey::MediaPlay | NamedKey::MediaPause => Cmd::PlayPause,
                NamedKey::MediaTrackNext => Cmd::Next,
                NamedKey::MediaTrackPrevious => Cmd::Prev,
                _ => return None,
            },
            Key::Character(_) if ctrl || alt => return None,
            Key::Character(c) => match c.as_str() {
                "n" | "N" => Cmd::Next,
                "p" | "P" => Cmd::Prev,
                "+" | "=" => Cmd::VolUp,
                "-" | "_" => Cmd::VolDown,
                "/" => Cmd::Search,
                "v" | "V" => Cmd::VisFull,
                "t" | "T" => Cmd::Theme,
                "s" | "S" => Cmd::Shuffle,
                "r" | "R" => Cmd::Repeat,
                "f" | "F" => Cmd::Fullscreen,
                "?" | "h" | "H" => Cmd::Help,
                _ => return None,
            },
            _ => return None,
        })
    }

    fn click(&mut self) {
        let (x, y) = self.mouse;
        let hit = self.hits.iter().rev().find(|(r, _)| r.contains(x, y)).copied();
        if self.boot_active() {
            self.boot_end = 0.0;
            return;
        }
        self.busy_until = self.time() + 0.5;
        if self.overlay.is_some() {
            match hit {
                Some((_, Hit::Row(i))) => {
                    if let Some(s) = self.overlay_sel() {
                        *s = i;
                    }
                    self.overlay_cmd(Cmd::Ok);
                }
                _ => self.overlay = None,
            }
            return;
        }
        let Some((r, hit)) = hit else { return };
        match hit {
            Hit::Cat(i) => self.set_cat(i),
            Hit::Item(i) => {
                self.blade = None;
                if self.sel[self.cat] == i {
                    self.ok();
                } else {
                    self.sel[self.cat] = i;
                }
            }
            Hit::Song(i) => match self.blade.as_ref().map(|b| b.sel == i) {
                Some(true) => self.ok(),
                Some(false) => {
                    if let Some(b) = &mut self.blade {
                        b.sel = i;
                    }
                }
                None => {}
            },
            Hit::Seek => {
                if self.now.is_some() && !self.song_ended() {
                    let f = ((x - r.x) / r.w).clamp(0.0, 1.0) as f64;
                    self.player.seek(f * self.ps.duration_s);
                }
            }
            Hit::PlayPause => self.play_pause(),
            Hit::Next => self.skip_next(),
            Hit::Prev => self.skip_prev(),
            Hit::CloseBlade => self.blade = None,
            Hit::LeaveVis => self.vis_full = false,
            Hit::Row(_) => {}
        }
    }

    fn pad_connected(&self) -> bool {
        self.gilrs.as_ref().map(|g| g.gamepads().next().is_some()).unwrap_or(false)
    }

    fn poll_pad(&mut self) {
        let mut cmds = Vec::new();
        let t = self.time();
        if let Some(g) = &mut self.gilrs {
            while let Some(ev) = g.next_event() {
                match ev.event {
                    EventType::ButtonPressed(b, _) => {
                        if let Some(c) = pad_cmd(b) {
                            cmds.push(c);
                            if matches!(c, Cmd::Up | Cmd::Down | Cmd::Left | Cmd::Right) {
                                self.held = Some((c, t + 0.35));
                            }
                        }
                    }
                    EventType::ButtonReleased(b, _) => {
                        if self.held.map(|h| Some(h.0) == pad_cmd(b)).unwrap_or(false) {
                            self.held = None;
                        }
                    }
                    EventType::AxisChanged(axis, v, _) => {
                        let dir = match axis {
                            Axis::LeftStickY if v > 0.6 => Some(Cmd::Up),
                            Axis::LeftStickY if v < -0.6 => Some(Cmd::Down),
                            Axis::LeftStickX if v > 0.6 => Some(Cmd::Right),
                            Axis::LeftStickX if v < -0.6 => Some(Cmd::Left),
                            Axis::LeftStickX | Axis::LeftStickY => None,
                            _ => continue,
                        };
                        if dir != self.stick {
                            self.stick = dir;
                            match dir {
                                Some(c) => {
                                    cmds.push(c);
                                    self.held = Some((c, t + 0.35));
                                }
                                None => self.held = None,
                            }
                        }
                    }
                    EventType::Connected => log::info!("gamepad connected"),
                    _ => {}
                }
            }
        }
        if let Some((c, at)) = self.held {
            if t >= at {
                cmds.push(c);
                self.held = Some((c, t + 0.08));
            }
        }
        if !cmds.is_empty() {
            for c in cmds {
                self.command(c);
            }
            self.redraw();
        }
    }

    // -- answers from the workers ---------------------------------------------------------------

    fn on_done(&mut self, d: Done) {
        match d {
            Done::Playlists(r) => {
                self.loaded.insert("playlists");
                match r {
                    Ok(v) => self.playlists = v,
                    Err(e) => self.toast(&format!("Playlists: {e}"), true),
                }
            }
            Done::Playlist(r) => match r {
                Ok(p) => {
                    let sub = format!("{} · {}", songs(p.songs.len() as u32), long_duration(p.duration));
                    let key = format!("pl:{}", p.id);
                    self.fill_blade(&key, p.songs, Some((p.name, sub, p.cover_art)));
                }
                Err(e) => self.blade_error(e.to_string()),
            },
            Done::Albums(r) => {
                self.loaded.insert("albums");
                match r {
                    Ok(v) => self.albums = v,
                    Err(e) => self.toast(&format!("Albums: {e}"), true),
                }
            }
            Done::Album(r) => match r {
                Ok(a) => {
                    let sub = match a.year {
                        Some(y) if y > 0 => format!("{} · {y} · {}", a.artist, songs(a.songs.len() as u32)),
                        _ => format!("{} · {}", a.artist, songs(a.songs.len() as u32)),
                    };
                    let key = format!("al:{}", a.id);
                    self.fill_blade(&key, a.songs, Some((a.name, sub, a.cover_art)));
                }
                Err(e) => self.blade_error(e.to_string()),
            },
            Done::Stats(r) => match r {
                Ok(s) => {
                    self.stats = Some(s);
                    self.stats_error = None;
                    self.maybe_leech();
                    if CATS[self.cat] == Cat::Soulseek {
                        self.say_stats();
                    }
                }
                Err(e) => self.stats_error = Some(e.to_string()),
            },
            Done::PlsyncPlaylists(r) => match r {
                Ok(v) => self.pl_lists = v,
                Err(e) => log::info!("plsync playlists: {e}"),
            },
            Done::Marks(m) => self.marks.extend(m),
            Done::SaveTargets(id, r) => {
                if let Some(Overlay::Save { song, targets, error, .. }) = &mut self.overlay {
                    if song.id == id {
                        match r {
                            Ok(v) => *targets = Some(v),
                            Err(e) => *error = Some(e.to_string()),
                        }
                    }
                }
            }
            Done::Said(r) => match r {
                Ok(m) => {
                    self.toast(&m, false);
                    self.say("", "success", 3.0);
                    self.after_change();
                }
                Err(e) => {
                    self.toast(&e.to_string(), true);
                    self.say("", "error", 3.0);
                }
            },
            Done::Search(q, r) => {
                if q == self.search.sent {
                    self.search.busy = false;
                    match r {
                        Ok(res) => {
                            self.search.results = Some(res);
                            self.search.error = None;
                        }
                        Err(e) => self.search.error = Some(e.to_string()),
                    }
                }
            }
            Done::Cover(id, img) => match (img, &mut self.gfx) {
                (Some((w, h, px)), Some(g)) => {
                    let tex = g.upload(w, h, &px, false);
                    if let Some(Cover::Ready(old)) = self.covers.insert(id.clone(), Cover::Ready(tex)) {
                        g.free(old);
                    }
                    self.cover_lru.push_back(id);
                    while self.cover_lru.len() > MAX_COVERS {
                        if let Some(old) = self.cover_lru.pop_front() {
                            if let Some(Cover::Ready(t)) = self.covers.remove(&old) {
                                g.free(t);
                            }
                        }
                    }
                }
                _ => {
                    self.covers.insert(id, Cover::Missing);
                }
            },
            Done::Navidrome(r) => match r {
                Ok((creds, version)) => {
                    self.cfg.navidrome = Some(creds);
                    self.demo = false;
                    self.save_cfg();
                    self.overlay = None;
                    self.rebuild();
                    self.mascot_say = None;
                    self.toast(&format!("Connected to Navidrome {version}"), false);
                    self.set_cat(Cat::Playlists.index());
                }
                Err(e) => self.form_error(e.to_string()),
            },
            Done::Plsync(r) => match r {
                Ok((login, version)) => {
                    self.cfg.plsync = Some(login);
                    self.save_cfg();
                    self.overlay = None;
                    self.rebuild();
                    self.toast(&format!("Connected to {version}"), false);
                }
                Err(e) => self.form_error(e.to_string()),
            },
        }
    }

    fn blade_error(&mut self, e: String) {
        if let Some(b) = &mut self.blade {
            b.loading = false;
            if b.songs.is_empty() {
                b.error = Some(e);
            } else {
                self.toast(&format!("Showing saved songs: {e}"), true);
            }
        }
    }

    fn form_error(&mut self, e: String) {
        if let Some(Overlay::Form(f)) = &mut self.overlay {
            f.busy = false;
            f.error = Some(e);
        }
    }

    /// A save, keep or "wrong song" went through: fetch what changed.
    fn after_change(&mut self) {
        self.jobs.run(Job::Playlists);
        if let Some(b) = &self.blade {
            if let Some(id) = b.key.strip_prefix("pl:") {
                self.jobs.run(Job::Playlist { id: id.into(), changed: None });
            }
            let s = b.songs.clone();
            self.ask_marks(s);
        }
    }

    // -- frames -----------------------------------------------------------------------------------

    /// One step of a test script at a time ("wait" spaces them out).
    fn run_script(&mut self) {
        while self.time() >= self.script_at {
            let Some(step) = self.script.pop_front() else { return };
            let (cmd, rest) = step.split_once(' ').unwrap_or((step.as_str(), ""));
            let t = self.time();
            match cmd {
                "wait" => self.script_at = t + rest.trim().parse::<f32>().unwrap_or(1.0),
                "key" => match script_cmd(rest.trim()) {
                    Some(c) => self.command(c),
                    None => log::warn!("script: no key {rest:?}"),
                },
                "type" => {
                    let searching = self.overlay.is_none() && CATS[self.cat] == Cat::Search;
                    if let Some(target) = self.text_target() {
                        target.push_str(rest);
                    }
                    if searching {
                        self.search_due = Some(t + 0.35);
                    }
                }
                "shot" => {
                    self.shot = Some(PathBuf::from(rest.trim()));
                    self.script_at = t + 0.05;
                    return;
                }
                "quit" => self.quitting = true,
                _ => log::warn!("script: unknown step {step:?}"),
            }
        }
    }

    fn tick(&mut self, dt: f32) {
        self.run_script();
        let t = self.time();
        self.update_playback();
        let rate = self.player.vis(&mut self.vis_buf);
        self.vis.update(&self.vis_buf, rate, dt, self.ps.playing && !self.ps.paused);
        let ease = |cur: &mut f32, target: f32, speed: f32| {
            *cur += (target - *cur) * (1.0 - (-dt * speed).exp());
            if (target - *cur).abs() < 0.001 {
                *cur = target;
            }
        };
        ease(&mut self.cat_anim, self.cat as f32, 12.0);
        ease(&mut self.blade_anim, if self.blade.is_some() { 1.0 } else { 0.0 }, 14.0);
        self.toasts.retain(|x| t - x.at < 4.0);
        if let Some(due) = self.search_due {
            if t >= due {
                self.search_due = None;
                self.run_search();
            }
        }
        if self.mascot_say.as_ref().map(|m| t > m.1).unwrap_or(false) {
            self.mascot_say = None;
        }
    }

    fn frame(&mut self) {
        let now = Instant::now();
        let dt = (now - self.last_frame).as_secs_f32().min(0.25);
        self.last_frame = now;
        self.tick(dt);
        let (Some(mut gfx), Some(assets)) = (self.gfx.take(), self.assets.take()) else { return };
        let mut b = std::mem::take(&mut self.batch);
        b.clear();
        self.hits.clear();
        self.draw(&mut gfx, &mut b, &assets);
        let pal = self.theme.palette();
        if let Some(path) = self.shot.take() {
            match gfx.capture(&b, self.time(), self.vis.energy, &pal) {
                Some((w, h, px)) => {
                    if let Err(e) = image::save_buffer(&path, &px, w, h, image::ColorType::Rgba8) {
                        log::warn!("screenshot {}: {e}", path.display());
                    }
                }
                None => log::warn!("screenshot failed"),
            }
        }
        if !gfx.render(&b, self.time(), self.vis.energy, &pal) {
            gfx.window.request_redraw();
        }
        if !self.shown {
            self.shown = true;
            gfx.window.set_visible(true);
            gfx.window.request_redraw();
        }
        self.batch = b;
        self.gfx = Some(gfx);
        self.assets = Some(assets);
    }

    /// How soon the next frame is needed (None: only on input).
    fn frame_interval(&self) -> Option<Duration> {
        let t = self.time();
        if !self.script.is_empty() {
            return Some(Duration::from_millis(16));
        }
        let moving = (self.cat_anim - self.cat as f32).abs() > 0.0 || (self.blade.is_some() && self.blade_anim < 1.0);
        let vis_on = self.vis_full || CATS[self.cat] == Cat::Visualizer;
        let playing = self.ps.playing && !self.ps.paused;
        if t < self.boot_end + 0.1
            || t < self.busy_until
            || moving
            || !self.toasts.is_empty()
            || self.search_due.is_some()
            || (vis_on && playing)
            || matches!(self.overlay, Some(Overlay::Leech { .. }))
        {
            return Some(Duration::ZERO);
        }
        let waiting = self.blade.as_ref().map(|b| b.loading).unwrap_or(false)
            || self.search.busy
            || matches!(&self.overlay, Some(Overlay::Form(f)) if f.busy)
            || matches!(&self.overlay, Some(Overlay::Save { targets: None, .. }));
        if playing || waiting || self.ps.buffering {
            return Some(Duration::from_millis(33));
        }
        if self.mascot_say.is_some() {
            return Some(Duration::from_millis(100));
        }
        // C-90's idle loop, the caret, the clock
        Some(Duration::from_millis(150))
    }

    fn quit(&mut self) {
        self.cfg.audio.volume = self.player.volume();
        if let Err(e) = self.cfg.save(&self.paths.config) {
            log::warn!("saving settings: {e}");
        }
        self.player.stop();
    }
}

fn script_cmd(name: &str) -> Option<Cmd> {
    Some(match name.to_ascii_lowercase().as_str() {
        "up" => Cmd::Up,
        "down" => Cmd::Down,
        "left" => Cmd::Left,
        "right" => Cmd::Right,
        "pageup" => Cmd::PageUp,
        "pagedown" => Cmd::PageDown,
        "enter" | "ok" => Cmd::Ok,
        "esc" | "back" => Cmd::Back,
        "tab" | "menu" => Cmd::Menu,
        "space" | "play" => Cmd::PlayPause,
        "next" => Cmd::Next,
        "prev" => Cmd::Prev,
        "seekfwd" => Cmd::SeekFwd,
        "seekback" => Cmd::SeekBack,
        "volup" => Cmd::VolUp,
        "voldown" => Cmd::VolDown,
        "fullscreen" => Cmd::Fullscreen,
        "search" => Cmd::Search,
        "help" => Cmd::Help,
        "vis" => Cmd::VisFull,
        "theme" => Cmd::Theme,
        "shuffle" => Cmd::Shuffle,
        "repeat" => Cmd::Repeat,
        _ => return None,
    })
}

fn pad_cmd(b: Button) -> Option<Cmd> {
    Some(match b {
        Button::South => Cmd::Ok,
        Button::East => Cmd::Back,
        Button::North => Cmd::Menu,
        Button::West => Cmd::PlayPause,
        Button::DPadUp => Cmd::Up,
        Button::DPadDown => Cmd::Down,
        Button::DPadLeft => Cmd::Left,
        Button::DPadRight => Cmd::Right,
        Button::LeftTrigger => Cmd::Prev,
        Button::RightTrigger => Cmd::Next,
        Button::LeftTrigger2 => Cmd::SeekBack,
        Button::RightTrigger2 => Cmd::SeekFwd,
        Button::Select => Cmd::VisFull,
        Button::Start => Cmd::Help,
        Button::Mode => Cmd::Fullscreen,
        _ => return None,
    })
}

fn window_icon() -> Option<Icon> {
    let img = image::load_from_memory(include_bytes!("../assets/sprites/mascot.png")).ok()?.to_rgba8();
    let frame = image::imageops::crop_imm(&img, 0, 0, 48, 48).to_image();
    Icon::from_rgba(frame.into_raw(), 48, 48).ok()
}

impl ApplicationHandler<Done> for App {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        if self.gfx.is_some() {
            return;
        }
        let attrs = Window::default_attributes()
            .with_title("plsync player")
            .with_inner_size(LogicalSize::new(1280.0, 720.0))
            .with_min_inner_size(LogicalSize::new(720.0, 450.0))
            .with_visible(false)
            .with_window_icon(window_icon());
        let window = match el.create_window(attrs) {
            Ok(w) => Arc::new(w),
            Err(e) => {
                log::error!("window: {e}");
                el.exit();
                return;
            }
        };
        match Gfx::new(window.clone()) {
            Ok(mut g) => {
                log::info!("graphics: {}", g.adapter_name);
                self.assets = Some(Assets::load(&mut g));
                self.gfx = Some(g);
            }
            Err(e) => {
                log::error!("graphics: {e}");
                eprintln!("plsync-player: no usable graphics ({e})");
                el.exit();
                return;
            }
        }
        if self.start_fullscreen {
            self.toggle_fullscreen();
        }
        self.frame();
    }

    fn window_event(&mut self, el: &ActiveEventLoop, _id: WindowId, ev: WindowEvent) {
        match ev {
            WindowEvent::CloseRequested => {
                self.quit();
                el.exit();
            }
            WindowEvent::Resized(size) => {
                if let Some(g) = &mut self.gfx {
                    g.resize(size.width, size.height);
                    g.window.request_redraw();
                }
            }
            WindowEvent::RedrawRequested => self.frame(),
            WindowEvent::ModifiersChanged(m) => self.mods = m.state(),
            WindowEvent::KeyboardInput { event, .. } => {
                self.on_key(event);
                self.redraw();
            }
            WindowEvent::CursorMoved { position, .. } => self.mouse = (position.x as f32, position.y as f32),
            WindowEvent::MouseInput { state: ElementState::Pressed, button, .. } => {
                match button {
                    MouseButton::Left => self.click(),
                    MouseButton::Right => self.command(Cmd::Menu),
                    MouseButton::Back => self.command(Cmd::Back),
                    _ => {}
                }
                self.redraw();
            }
            WindowEvent::MouseWheel { delta, .. } => {
                self.wheel += match delta {
                    MouseScrollDelta::LineDelta(_, y) => y,
                    MouseScrollDelta::PixelDelta(p) => (p.y / 40.0) as f32,
                };
                while self.wheel >= 1.0 {
                    self.wheel -= 1.0;
                    self.command(Cmd::Up);
                }
                while self.wheel <= -1.0 {
                    self.wheel += 1.0;
                    self.command(Cmd::Down);
                }
                self.redraw();
            }
            WindowEvent::Occluded(o) => {
                self.occluded = o;
                if !o {
                    self.redraw();
                }
            }
            _ => {}
        }
    }

    fn user_event(&mut self, _el: &ActiveEventLoop, d: Done) {
        self.on_done(d);
        self.redraw();
    }

    fn about_to_wait(&mut self, el: &ActiveEventLoop) {
        if self.quitting {
            self.quit();
            el.exit();
            return;
        }
        self.poll_pad();
        let Some(window) = self.gfx.as_ref().map(|g| g.window.clone()) else { return };
        let now = Instant::now();
        let pad = self.pad_connected().then(|| now + Duration::from_millis(40));
        if self.occluded {
            // nothing to draw: keep the queue moving (gapless switches, scrobbles)
            self.update_playback();
            el.set_control_flow(ControlFlow::WaitUntil(now + Duration::from_millis(250)));
            return;
        }
        match self.frame_interval() {
            Some(iv) => {
                let due = self.last_frame + iv;
                if due <= now {
                    window.request_redraw();
                    el.set_control_flow(ControlFlow::Wait);
                } else {
                    el.set_control_flow(ControlFlow::WaitUntil(pad.map_or(due, |p| p.min(due))));
                }
            }
            None => el.set_control_flow(pad.map_or(ControlFlow::Wait, ControlFlow::WaitUntil)),
        }
    }
}

// -- small helpers --------------------------------------------------------------------------------

pub fn mmss(secs: f64) -> String {
    let s = secs.max(0.0) as u64;
    format!("{}:{:02}", s / 60, s % 60)
}

pub fn songs(n: u32) -> String {
    if n == 1 {
        "1 song".into()
    } else {
        format!("{n} songs")
    }
}

pub fn long_duration(secs: u32) -> String {
    let m = secs / 60;
    if m >= 60 {
        format!("{} h {} min", m / 60, m % 60)
    } else {
        format!("{m} min")
    }
}

pub fn bytes(n: u64) -> String {
    let f = n as f64;
    if f >= 1e12 {
        format!("{:.1} TB", f / 1e12)
    } else if f >= 1e9 {
        format!("{:.1} GB", f / 1e9)
    } else if f >= 1e6 {
        format!("{:.0} MB", f / 1e6)
    } else {
        format!("{:.0} kB", f / 1e3)
    }
}

pub fn verdict_text(v: &str) -> &'static str {
    match v {
        "praise" => "You give more than you take",
        "fair" => "A fair trade",
        "nudge" => "You could share a bit more",
        "leech" => "You take far more than you give",
        _ => "Not enough to judge yet",
    }
}
