#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
//! plsync-player: plsync's desktop player (vision 9, future project 2).
//!
//! `plsync-player [--fullscreen] [--demo] [--data <folder>] [--script "wait 2; key right; shot a.png; quit"]`
//! `plsync-player --play <file> [--exclusive] [--volume v] [--secs n]` plays a file without a window (a test).

mod app;
mod assets;
mod audio;
mod gfx;
mod jobs;
mod sys;
mod text;
mod theme;
mod ui;
mod vis;

use std::io::Write;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, RwLock};
use std::time::Duration;

use plsync_core::cache::Cache;
use plsync_core::config::Config;
use plsync_core::demo::DemoServer;
use plsync_core::http::{Request, Response, Streaming, Transport, UreqTransport};
use winit::event_loop::EventLoop;

/// The demo library's requests go to the built-in demo, everything else to the network.
struct AppTransport {
    demo: DemoServer,
    net: UreqTransport,
}

fn is_demo(url: &str) -> bool {
    url == app::DEMO_SERVER || url.starts_with("http://demo/")
}

impl Transport for AppTransport {
    fn send(&self, req: Request) -> plsync_core::Result<Response> {
        if is_demo(&req.url) {
            self.demo.send(req)
        } else {
            self.net.send(req)
        }
    }

    fn open(&self, req: Request) -> plsync_core::Result<Streaming> {
        if is_demo(&req.url) {
            self.demo.open(req)
        } else {
            self.net.open(req)
        }
    }
}

/// A plain log file next to the cache (replaced at every start).
struct FileLog {
    file: Mutex<std::fs::File>,
    level: log::LevelFilter,
}

impl log::Log for FileLog {
    fn enabled(&self, m: &log::Metadata) -> bool {
        m.level() <= self.level
    }

    fn log(&self, r: &log::Record) {
        if !self.enabled(r.metadata()) {
            return;
        }
        // other crates only when something is wrong
        if !r.target().starts_with("plsync") && r.level() > log::Level::Warn {
            return;
        }
        let (h, m) = sys::local_time();
        if let Ok(mut f) = self.file.lock() {
            let _ = writeln!(f, "{h:02}:{m:02} {:5} {}: {}", r.level(), r.target(), r.args());
        }
    }

    fn flush(&self) {}
}

fn app_dir(var: &str) -> PathBuf {
    std::env::var_os(var).map(PathBuf::from).unwrap_or_else(std::env::temp_dir).join("plsync-player")
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let arg = |name: &str| args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned();
    let flag = |name: &str| args.iter().any(|a| a == name);

    if let Some(path) = arg("--play") {
        play_file(PathBuf::from(path), flag("--exclusive"), arg("--volume"), arg("--secs"));
        return;
    }

    let (cfg_dir, cache_dir) = match arg("--data").map(PathBuf::from) {
        Some(d) => (d.clone(), d.join("cache")),
        None => (app_dir("APPDATA"), app_dir("LOCALAPPDATA")),
    };
    let _ = std::fs::create_dir_all(&cfg_dir);
    let _ = std::fs::create_dir_all(cache_dir.join("tmp"));
    if let Ok(f) = std::fs::File::create(cache_dir.join("player.log")) {
        let level = if flag("--verbose") { log::LevelFilter::Debug } else { log::LevelFilter::Info };
        let logger: &'static FileLog = Box::leak(Box::new(FileLog { file: Mutex::new(f), level }));
        if log::set_logger(logger).is_ok() {
            log::set_max_level(level);
        }
    }
    log::info!("plsync-player {}", plsync_core::VERSION);

    let cfg_path = cfg_dir.join("config.json");
    let (cfg, notice) = match Config::load(&cfg_path) {
        Ok(c) => (c, None),
        Err(e) => {
            // never overwrite a file we couldn't read: set it aside
            let _ = std::fs::rename(&cfg_path, cfg_dir.join("config.broken.json"));
            log::warn!("settings: {e}");
            (Config::default(), Some("The settings file was unreadable; it was set aside as config.broken.json.".to_string()))
        }
    };
    let demo = cfg.navidrome.is_none() || flag("--demo");
    let http: Arc<dyn Transport> = Arc::new(AppTransport { demo: DemoServer::new(), net: UreqTransport::new(Duration::from_secs(20)) });
    let cache_path = cache_dir.join("cache.sqlite");
    let cache = if demo {
        None
    } else {
        Cache::open(&cache_path).map_err(|e| log::warn!("cache: {e}")).ok()
    };
    let cache = Arc::new(cache.unwrap_or_else(|| Cache::in_memory().expect("in-memory cache")));
    let lib = Arc::new(RwLock::new(Arc::new(app::build_library(&cfg, demo, &http, cache.clone()))));

    let event_loop = match EventLoop::<jobs::Done>::with_user_event().build() {
        Ok(e) => e,
        Err(e) => {
            log::error!("event loop: {e}");
            eprintln!("plsync-player: {e}");
            return;
        }
    };
    let jobs = jobs::Jobs::new(lib.clone(), http.clone(), cache_dir.join("covers"), event_loop.create_proxy());
    let start = app::Start {
        cfg,
        paths: app::Paths { config: cfg_path, cache: cache_path, tmp: cache_dir.join("tmp") },
        lib,
        cache,
        http,
        demo,
        fullscreen: flag("--fullscreen"),
        show_leech: flag("--show-leech"),
        notice,
        script: arg("--script"),
    };
    let mut app = app::App::new(start, jobs);
    if let Err(e) = event_loop.run_app(&mut app) {
        log::error!("{e}");
    }
}

/// `--play`: the audio engine alone, printing its state (for testing outputs).
fn play_file(path: PathBuf, exclusive: bool, volume: Option<String>, secs: Option<String>) {
    let http: Arc<dyn Transport> = Arc::new(DemoServer::new());
    let vol = volume.and_then(|v| v.parse().ok()).unwrap_or(0.0);
    let secs: usize = secs.and_then(|s| s.parse().ok()).unwrap_or(3);
    let mut p = audio::Player::new(http, std::env::temp_dir().join("plsync-player"), vol, exclusive);
    let ext = path.extension().map(|e| e.to_string_lossy().to_string());
    p.play(audio::Load { media: audio::Media::File(path), ext, gain: 1.0 });
    for _ in 0..secs * 4 {
        std::thread::sleep(Duration::from_millis(250));
        let s = p.state();
        println!(
            "{:.2}/{:.2}s {} {} playing={} ended={:?} err={:?} note={:?}",
            s.pos_s, s.duration_s, s.format, s.output, s.playing, s.ended, s.error, s.exclusive_note
        );
        if s.ended.is_some() {
            break;
        }
    }
}
