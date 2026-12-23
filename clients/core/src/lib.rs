//! Shared core of plsync's players (vision 9, future projects 1 and 2).
//!
//! * [`subsonic::Subsonic`]: Navidrome through the (Open)Subsonic API: browse,
//!   stream, playlists, stars, scrobbles.
//! * [`plsync::Plsync`]: plsync's client API v1 (`docs/client-api.md`): keep a
//!   Discover song, send a wrong song back, Soulseek stats, C-90's lines.
//! * [`cache::Cache`]: a small SQLite file, so an app opens on its last state
//!   at once and refreshes behind it; scrobbles made offline wait there.
//! * [`queue::PlayQueue`]: what plays next (shuffle, repeat, play next).
//! * [`library::Library`]: what the apps call. It ties the three together,
//!   e.g. "save to playlist" adds the song in Navidrome *and* tells plsync to
//!   keep it when it came from a Discover playlist.
//!
//! Every network call goes through [`http::Transport`], so tests (and the
//! apps' demo mode) run on recorded answers without a server.

pub mod cache;
pub mod config;
pub mod demo;
pub mod error;
pub mod http;
pub mod library;
pub mod models;
pub mod plsync;
pub mod queue;
pub mod subsonic;
mod text;

pub use error::{Error, Result};

/// Name the apps report to Navidrome (Subsonic `c=`), with this crate's version.
pub const CLIENT_NAME: &str = "plsync-player";
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
