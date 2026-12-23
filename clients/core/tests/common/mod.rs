//! Libraries to test with: the demo server, or answers made up on the spot.
#![allow(dead_code)] // every test file uses some of it

use std::sync::{Arc, Mutex};

use plsync_core::cache::Cache;
use plsync_core::demo::{DemoServer, USER};
use plsync_core::http::{Request, Response, Transport};
use plsync_core::library::Library;
use plsync_core::models::{Playlist, Song};
use plsync_core::plsync::{Plsync, PlsyncLogin};
use plsync_core::subsonic::{Credentials, Subsonic};
use plsync_core::{Error, Result};

/// Answers for a request, or None: the demo server answers.
type Answer = dyn Fn(&Request) -> Option<Result<Response>> + Send + Sync;

/// The demo server, with some answers changed. Remembers what was asked.
#[derive(Clone)]
pub struct Bent {
    demo: Arc<DemoServer>,
    answer: Arc<Mutex<Arc<Answer>>>,
    pub asked: Arc<Mutex<Vec<String>>>,
}

impl Bent {
    pub fn new(answer: impl Fn(&Request) -> Option<Result<Response>> + Send + Sync + 'static) -> Self {
        Bent { demo: Arc::default(), answer: Arc::new(Mutex::new(Arc::new(answer))), asked: Arc::default() }
    }

    pub fn change(&self, answer: impl Fn(&Request) -> Option<Result<Response>> + Send + Sync + 'static) {
        *self.answer.lock().unwrap() = Arc::new(answer);
    }

    /// No connection from now on.
    pub fn cut_off(&self) {
        self.change(|_| Some(Err(Error::Network("cut off".into()))));
    }

    /// How often this call was made.
    pub fn count(&self, call: &str) -> usize {
        self.asked.lock().unwrap().iter().filter(|c| *c == call).count()
    }
}

/// The last part of a request's address: `getPlaylist`, `playlist-edit`.
pub fn call(req: &Request) -> &str {
    req.path().rsplit('/').next().unwrap_or("")
}

impl Transport for Bent {
    fn send(&self, req: Request) -> Result<Response> {
        self.asked.lock().unwrap().push(call(&req).to_string());
        let answer = self.answer.lock().unwrap().clone();
        answer(&req).unwrap_or_else(|| self.demo.send(req))
    }
}

pub fn json(status: u16, body: &str) -> Option<Result<Response>> {
    Some(Ok(Response { status, body: body.into() }))
}

/// A Subsonic answer with this inside.
pub fn subsonic(inside: &str) -> Option<Result<Response>> {
    let comma = if inside.is_empty() { "" } else { "," };
    json(200, &format!(r#"{{"subsonic-response":{{"status":"ok","version":"1.16.1"{comma}{inside}}}}}"#))
}

pub fn library_on(http: Arc<dyn Transport>, with_plsync: bool) -> Library {
    let nd = Subsonic::new(Credentials::from_password("http://demo", USER, "pw"), http.clone());
    let pl =
        with_plsync.then(|| Plsync::new(PlsyncLogin { server: "http://demo".into(), token: "pls_demo".into() }, http));
    Library::new(nd, pl, Arc::new(Cache::in_memory().unwrap()))
}

pub fn demo_library(with_plsync: bool) -> Library {
    library_on(Arc::new(DemoServer::new()), with_plsync)
}

/// plsync 4.3.1: it only names the playlists that come from files.
pub fn before_4_4() -> Bent {
    Bent::new(|req| match call(req) {
        "info" => json(
            200,
            r#"{"plsync": "4.3.1", "api": 1, "features": ["keep", "lookup", "file_playlists"],
                              "wrong_playlist": "plsync · wrong songs", "kept_playlist": "Kept"}"#,
        ),
        "editable-playlists" | "playlist-edit" => json(404, r#"{"detail": "Not Found"}"#),
        _ => None,
    })
}

pub fn list(lib: &Library, name: &str) -> Playlist {
    lib.playlists().unwrap().into_iter().find(|p| p.name == name).unwrap_or_else(|| panic!("no playlist {name}"))
}

pub fn songs_of(lib: &Library, name: &str) -> Vec<Song> {
    lib.playlist(&list(lib, name).id, None).unwrap().songs
}

pub fn ids(songs: &[Song]) -> Vec<&str> {
    songs.iter().map(|s| s.id.as_str()).collect()
}
