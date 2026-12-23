//! plsync-core for the Android app, through UniFFI.
//!
//! The Kotlin app calls one object, [`Client`]: Navidrome browsing and
//! streaming addresses, artists, lyrics, stars, playlists (songs in and out;
//! a Discover song saved to one is kept by plsync), wrong songs, Soulseek stats
//! and scrobbles. Every call blocks, so Kotlin calls it on `Dispatchers.IO`.
//!
//! Records are flat copies of plsync-core's models with what the app shows;
//! [`Track`] carries everything plsync needs to find a song again (path,
//! MusicBrainz id), so a track the app got from here can be handed back.

uniffi::setup_scaffolding!();

mod client;
mod error;
mod login;
mod records;
mod transport;

#[cfg(test)]
mod tests;

pub use client::Client;
pub use error::CoreError;
pub use records::*;
pub use transport::DEMO_SERVER;
