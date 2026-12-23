//! Everything that waits on the network runs here, on a few worker threads;
//! results come back to the UI as events (the window never freezes).

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::{Arc, Mutex, RwLock};

use plsync_core::http::{Request, Transport};
use plsync_core::library::{Library, SaveTarget};
use plsync_core::models::{
    Album, AlbumList, Playlist, PlsyncPlaylist, SearchResults, Song, SongInfo, SoulseekStats, WrongAction,
};
use plsync_core::plsync::{MascotEvent, Plsync, PlsyncLogin};
use plsync_core::subsonic::{Credentials, Subsonic};
use plsync_core::Result;
use winit::event_loop::EventLoopProxy;

pub enum Job {
    Playlists,
    Playlist { id: String, changed: Option<String> },
    Albums,
    Album { id: String },
    Stats,
    PlsyncPlaylists,
    Marks(Vec<Song>),
    SaveTargets(Song),
    Save(Song, Playlist),
    SaveNew(Song, String),
    Keep(Song),
    Wrong(Song, WrongAction, Option<String>),
    Star(String, bool),
    Search(String),
    Cover(String),
    NowPlaying(String),
    Played(String, u64),
    Mascot(MascotEvent),
    /// Send the plays that waited for the network.
    FlushScrobbles,
    ConnectNavidrome { server: String, user: String, password: String },
    ConnectPlsync { server: String, token: String },
}

pub enum Done {
    Playlists(Result<Vec<Playlist>>),
    Playlist(Result<Playlist>),
    Albums(Result<Vec<Album>>),
    Album(Result<Album>),
    Stats(Result<SoulseekStats>),
    PlsyncPlaylists(Result<Vec<PlsyncPlaylist>>),
    Marks(HashMap<String, SongInfo>),
    SaveTargets(String, Result<Vec<SaveTarget>>),
    /// A sentence for a toast (or the error).
    Said(Result<String>),
    Search(String, Result<SearchResults>),
    Cover(String, Option<(u32, u32, Vec<u8>)>),
    Navidrome(Result<(Credentials, String)>),
    Plsync(Result<(PlsyncLogin, String)>),
}

pub type Shared = Arc<RwLock<Arc<Library>>>;

pub struct Jobs {
    tx: Sender<Job>,
}

impl Jobs {
    pub fn new(lib: Shared, http: Arc<dyn Transport>, covers: PathBuf, proxy: EventLoopProxy<Done>) -> Jobs {
        let (tx, rx) = channel::<Job>();
        let rx = Arc::new(Mutex::new(rx));
        for i in 0..3 {
            let (rx, lib, http, covers, proxy) = (rx.clone(), lib.clone(), http.clone(), covers.clone(), proxy.clone());
            std::thread::Builder::new()
                .name(format!("jobs-{i}"))
                .spawn(move || worker(rx, lib, http, covers, proxy))
                .expect("worker thread");
        }
        Jobs { tx }
    }

    pub fn run(&self, job: Job) {
        let _ = self.tx.send(job);
    }
}

fn worker(rx: Arc<Mutex<Receiver<Job>>>, lib: Shared, http: Arc<dyn Transport>, covers: PathBuf, proxy: EventLoopProxy<Done>) {
    loop {
        let job = match rx.lock().unwrap().recv() {
            Ok(j) => j,
            Err(_) => return,
        };
        let l = lib.read().unwrap().clone();
        let done = match job {
            Job::Playlists => Done::Playlists(l.playlists()),
            Job::Playlist { id, changed } => Done::Playlist(l.playlist(&id, changed.as_deref())),
            Job::Albums => Done::Albums(l.albums(AlbumList::Newest, 120)),
            Job::Album { id } => Done::Album(l.album(&id)),
            Job::Stats => Done::Stats(l.stats()),
            Job::PlsyncPlaylists => Done::PlsyncPlaylists(match l.plsync() {
                Some(p) => p.playlists(),
                None => Ok(Vec::new()),
            }),
            Job::Marks(songs) => Done::Marks(l.plsync_marks(&songs).unwrap_or_default()),
            Job::SaveTargets(song) => Done::SaveTargets(song.id.clone(), l.save_targets(&song)),
            Job::Save(song, p) => Done::Said(l.save_to_playlist(&song, &p).map(|s| s.message)),
            Job::SaveNew(song, name) => Done::Said(l.save_to_new_playlist(&song, &name).map(|s| s.message)),
            Job::Keep(song) => Done::Said(l.keep(&song).map(|a| a.message)),
            Job::Wrong(song, action, replacement) => Done::Said(l.wrong(&song, action, replacement.as_deref()).map(|a| a.message)),
            Job::Star(id, on) => Done::Said(l.star(&id, on).map(|_| if on { "Starred".into() } else { "Unstarred".into() })),
            Job::Search(q) => Done::Search(q.clone(), l.search(&q)),
            Job::Cover(id) => Done::Cover(id.clone(), cover(&l, &http, &covers, &id)),
            Job::NowPlaying(id) => {
                l.now_playing(&id);
                continue;
            }
            Job::Played(id, at) => {
                l.played(&id, at);
                continue;
            }
            Job::Mascot(kind) => {
                if let Some(p) = l.plsync() {
                    let _ = p.mascot_event(kind);
                }
                continue;
            }
            Job::FlushScrobbles => {
                let n = l.flush_scrobbles();
                if n > 0 {
                    log::info!("sent {n} plays that waited for the network");
                }
                continue;
            }
            Job::ConnectNavidrome { server, user, password } => {
                let creds = Credentials::from_password(&server, &user, &password);
                let nd = Subsonic::new(creds.clone(), http.clone());
                Done::Navidrome(nd.ping().map(|v| (creds, v)))
            }
            Job::ConnectPlsync { server, token } => {
                let login = PlsyncLogin { server, token };
                let p = Plsync::new(login, http.clone());
                Done::Plsync(p.info().map(|i| (p.login().clone(), format!("plsync {}", i.plsync))))
            }
        };
        if proxy.send_event(done).is_err() {
            return; // the window is gone
        }
    }
}

fn cover(l: &Library, http: &Arc<dyn Transport>, dir: &std::path::Path, id: &str) -> Option<(u32, u32, Vec<u8>)> {
    let safe = |s: &str| -> String { s.chars().map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' { c } else { '_' }).collect() };
    // one folder per server: ids from two servers may look alike
    let dir = dir.join(safe(&l.navidrome().credentials().server));
    let path = dir.join(format!("{}.img", safe(id)));
    let bytes = match std::fs::read(&path) {
        Ok(b) => b,
        Err(_) => {
            let url = l.navidrome().cover_url(id, 300);
            let r = http.send(Request::get(url)).ok()?;
            if r.status != 200 || r.body.is_empty() {
                return None;
            }
            let _ = std::fs::create_dir_all(&dir);
            let _ = std::fs::write(&path, &r.body);
            r.body
        }
    };
    let img = image::load_from_memory(&bytes).ok()?;
    let img = if img.width() > 256 { img.thumbnail(256, 256) } else { img };
    let rgba = img.to_rgba8();
    Some((rgba.width(), rgba.height(), rgba.into_raw()))
}
