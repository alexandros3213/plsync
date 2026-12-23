//! The one object Kotlin calls.

use std::collections::HashMap;
use std::sync::Arc;

use plsync_core::cache::Cache;
use plsync_core::http::{Request, Transport};
use plsync_core::library::Library;
use plsync_core::models::{Song, WrongAction};
use plsync_core::plsync::{MascotEvent, Plsync, PlsyncLogin};
use plsync_core::subsonic::{self, Credentials, Subsonic};

use crate::error::{CoreError, R};
use crate::login::{open_cache, plsync_from_form, plsync_login, Found};
use crate::records::*;
use crate::transport::{is_demo, transport, DEMO_SERVER, DEMO_TOKEN};

#[derive(uniffi::Object)]
pub struct Client {
    lib: Library,
    http: Arc<dyn Transport>,
    demo: bool,
}

impl Client {
    /// A client whose servers answered: Navidrome, and plsync when given.
    fn checked(creds: Credentials, pl: Option<PlsyncLogin>, cache_dir: &str) -> R<Arc<Self>> {
        let cache = open_cache(cache_dir, &creds, Found::Leave)?;
        let c = Client::build(creds, pl, cache, false);
        c.lib.navidrome().ping()?;
        if c.lib.plsync().is_some() {
            c.lib.plsync_info().map_err(|e| CoreError::from(e).prefixed("plsync: "))?;
        }
        Ok(Arc::new(c))
    }

    fn build(creds: Credentials, pl: Option<PlsyncLogin>, cache: Arc<Cache>, demo: bool) -> Self {
        let http = transport();
        let nd = Subsonic::new(creds, http.clone());
        let pl = pl.map(|l| Plsync::new(l, http.clone()));
        Client { lib: Library::new(nd, pl, cache), http, demo }
    }
}

#[uniffi::export]
impl Client {
    /// Sign in to Navidrome (and plsync, when given). Checks both answer, so a
    /// typo shows in the form instead of on the first screen.
    #[uniffi::constructor]
    pub fn connect(login: Login, cache_dir: String) -> R<Arc<Self>> {
        let pl = plsync_from_form(login.plsync_url, login.plsync_token)?;
        let creds = Credentials::from_password(&login.navidrome_url, &login.user, &login.password);
        Client::checked(creds, pl, &cache_dir)
    }

    /// Keep the saved Navidrome sign-in (its token: no password needed) and set
    /// plsync's address and app token, or take plsync away with both empty.
    /// Checks both answer, like [`Client::connect`].
    #[uniffi::constructor]
    pub fn with_plsync(
        saved: SavedLogin,
        plsync_url: Option<String>,
        plsync_token: Option<String>,
        cache_dir: String,
    ) -> R<Arc<Self>> {
        if is_demo(&saved.navidrome_url) {
            return Err(CoreError::Other("Sign in to your Navidrome first.".into()));
        }
        let pl = plsync_from_form(plsync_url, plsync_token)?;
        let creds =
            Credentials { server: saved.navidrome_url, username: saved.user, salt: saved.salt, token: saved.token };
        Client::checked(creds, pl, &cache_dir)
    }

    /// Sign in again with what [`Client::saved_login`] returned (no network).
    #[uniffi::constructor]
    pub fn resume(saved: SavedLogin, cache_dir: String) -> R<Arc<Self>> {
        let creds =
            Credentials { server: saved.navidrome_url, username: saved.user, salt: saved.salt, token: saved.token };
        let demo = is_demo(&creds.server);
        let pl = plsync_login(saved.plsync_url, saved.plsync_token);
        let cache = if demo { Arc::new(Cache::in_memory()?) } else { open_cache(&cache_dir, &creds, Found::TakeOver)? };
        Ok(Arc::new(Client::build(creds, pl, cache, demo)))
    }

    /// The built-in demo library (playlists, a Discover list, songs that play).
    /// It lives in memory, its cache too: every start is a fresh one.
    #[uniffi::constructor]
    pub fn demo(cache_dir: String) -> R<Arc<Self>> {
        let _ = cache_dir;
        let creds = Credentials::from_password(DEMO_SERVER, plsync_core::demo::USER, "demo");
        let pl = Some(PlsyncLogin { server: DEMO_SERVER.into(), token: DEMO_TOKEN.into() });
        Ok(Arc::new(Client::build(creds, pl, Arc::new(Cache::in_memory()?), true)))
    }

    pub fn is_demo(&self) -> bool {
        self.demo
    }

    pub fn has_plsync(&self) -> bool {
        self.lib.plsync().is_some()
    }

    pub fn saved_login(&self) -> SavedLogin {
        let c = self.lib.navidrome().credentials();
        let pl = self.lib.plsync().map(|p| p.login().clone());
        SavedLogin {
            navidrome_url: c.server.clone(),
            user: c.username.clone(),
            salt: c.salt.clone(),
            token: c.token.clone(),
            plsync_url: pl.as_ref().map(|l| l.server.clone()),
            plsync_token: pl.map(|l| l.token),
        }
    }

    // -- browsing -----------------------------------------------------------------------------------

    /// The last list seen, at once (no network); then call [`Client::playlists`].
    pub fn cached_playlists(&self) -> Option<Vec<PlaylistInfo>> {
        let (list, rules) = self.lib.cached_playlists_with_rules()?;
        Some(list.iter().map(|p| PlaylistInfo::new(p, &rules)).collect())
    }

    pub fn playlists(&self) -> R<Vec<PlaylistInfo>> {
        let (list, rules) = self.lib.playlists_with_rules()?;
        Ok(list.iter().map(|p| PlaylistInfo::new(p, &rules)).collect())
    }

    /// A playlist as it was last seen, with its songs (no network). After an edit
    /// it shows the change at once.
    pub fn cached_playlist(&self, id: String) -> Option<PlaylistInfo> {
        self.lib.cached_playlist(&id).map(|c| PlaylistInfo::new(&c.value, &self.lib.cached_playlist_rules()))
    }

    /// A playlist with its songs. `changed` (from the list) lets the cache answer.
    pub fn playlist(&self, id: String, changed: Option<String>) -> R<PlaylistInfo> {
        let (p, rules) = self.lib.playlist_with_rules(&id, changed.as_deref())?;
        Ok(PlaylistInfo::new(&p, &rules))
    }

    pub fn cached_albums(&self, sort: AlbumSort) -> Option<Vec<AlbumInfo>> {
        self.lib.cached_albums(sort.into()).map(|c| albums(&c.value))
    }

    pub fn albums(&self, sort: AlbumSort, size: u32) -> R<Vec<AlbumInfo>> {
        Ok(albums(&self.lib.albums(sort.into(), size)?))
    }

    pub fn album(&self, id: String) -> R<AlbumInfo> {
        Ok(AlbumInfo::from(&self.lib.album(&id)?))
    }

    pub fn cached_artists(&self) -> Option<Vec<ArtistInfo>> {
        self.lib.cached_artists().map(|c| artists(&c.value))
    }

    /// Every artist, by name.
    pub fn artists(&self) -> R<Vec<ArtistInfo>> {
        Ok(artists(&self.lib.artists()?))
    }

    /// An artist's page (offline: as it was last time).
    pub fn artist(&self, id: String) -> R<ArtistPage> {
        let p = self.lib.artist(&id)?;
        Ok(ArtistPage {
            artist: ArtistInfo::from(&p.artist),
            bio: p.bio,
            albums: albums(&p.albums),
            top_songs: tracks(&p.top_songs),
            similar: artists(&p.similar),
        })
    }

    pub fn cached_starred_songs(&self) -> Option<Vec<Track>> {
        self.lib.cached_starred_songs().map(|c| tracks(&c.value))
    }

    /// Your starred songs, last starred first.
    pub fn starred_songs(&self) -> R<Vec<Track>> {
        Ok(tracks(&self.lib.starred_songs()?))
    }

    /// Star a song (the heart), or take the star away.
    pub fn star(&self, song_id: String, on: bool) -> R<()> {
        Ok(self.lib.star(&song_id, on)?)
    }

    pub fn random_songs(&self, size: u32) -> R<Vec<Track>> {
        Ok(tracks(&self.lib.random_songs(size)?))
    }

    pub fn search(&self, query: String) -> R<SearchHits> {
        let r = self.lib.search(&query)?;
        Ok(SearchHits { artists: artists(&r.artists), albums: albums(&r.albums), songs: tracks(&r.songs) })
    }

    /// The song's lyrics; None when there are none. Remembered for offline.
    pub fn lyrics(&self, song: Track) -> R<Option<LyricsInfo>> {
        Ok(self.lib.lyrics(&Song::from(&song))?.map(LyricsInfo::from))
    }

    /// Where ExoPlayer streams the song from. `max_kbps`: transcode on mobile data.
    pub fn stream_url(&self, song_id: String, max_kbps: Option<u32>) -> String {
        let format = max_kbps.map(|_| "mp3");
        self.lib.navidrome().stream_url(&song_id, max_kbps, format)
    }

    pub fn cover_url(&self, cover_id: String, size: u32) -> String {
        self.lib.navidrome().cover_url(&cover_id, size)
    }

    /// The bytes behind an address (covers; demo songs, which have no real server).
    pub fn fetch(&self, url: String) -> R<Vec<u8>> {
        let r = self.http.send(Request::get(url))?;
        if let Some(why) = subsonic::error_in(&r.body) {
            return Err(CoreError::Server(why));
        }
        if r.status >= 400 {
            return Err(CoreError::Server(format!("the server answered {}", r.status)));
        }
        Ok(r.body)
    }

    // -- save, keep, wrong song ---------------------------------------------------------------------

    /// Every playlist to save the song into: first those that can take it (last
    /// changed first), then those that have it, then those that can't be changed.
    pub fn save_targets(&self, song: Track) -> R<Vec<SaveTargetInfo>> {
        Ok(self.lib.save_targets(&Song::from(&song))?.into_iter().map(SaveTargetInfo::from).collect())
    }

    /// Add to one of your playlists; a Discover song is kept by plsync too.
    pub fn save_to_playlist(&self, song: Track, playlist_id: String) -> R<SaveResult> {
        let e = self.lib.add_to_playlist(&playlist_id, &[Song::from(&song)])?;
        Ok(SaveResult { message: e.message, kept: e.kept })
    }

    /// Add songs to one of your playlists (Discover songs are kept by plsync too).
    pub fn add_to_playlist(&self, playlist_id: String, songs: Vec<Track>) -> R<EditResult> {
        let songs: Vec<Song> = songs.iter().map(Song::from).collect();
        Ok(self.lib.add_to_playlist(&playlist_id, &songs)?.into())
    }

    /// Take a song out of a playlist. `position` (0-based) says which copy.
    pub fn remove_from_playlist(&self, playlist_id: String, song: Track, position: u32) -> R<EditResult> {
        Ok(self.lib.remove_from_playlist(&playlist_id, &Song::from(&song), position)?.into())
    }

    /// A new, empty playlist.
    pub fn create_playlist(&self, name: String) -> R<PlaylistInfo> {
        let p = self.lib.create_playlist(&name)?;
        Ok(PlaylistInfo::new(&p, &self.lib.cached_playlist_rules()))
    }

    pub fn save_to_new_playlist(&self, song: Track, name: String) -> R<SaveResult> {
        let s = self.lib.save_to_new_playlist(&Song::from(&song), &name)?;
        Ok(SaveResult { message: s.message, kept: s.kept })
    }

    /// Keep a Discover song without adding it to a playlist.
    pub fn keep(&self, song: Track) -> R<Answer> {
        Ok(self.lib.keep(&Song::from(&song))?.into())
    }

    /// Send a wrong song back: another file of it, or the song you name
    /// (`replacement`: a Spotify/Deezer link or "Artist - Title").
    pub fn wrong(&self, song: Track, kind: WrongKind, replacement: Option<String>) -> R<Answer> {
        let action = match kind {
            WrongKind::AnotherFile => WrongAction::AnotherFile,
            WrongKind::AnotherSong => WrongAction::AnotherSong,
        };
        Ok(self.lib.wrong(&Song::from(&song), action, replacement.as_deref())?.into())
    }

    /// plsync's marks for these songs, by song id (empty without plsync).
    pub fn marks(&self, songs: Vec<Track>) -> R<HashMap<String, SongMark>> {
        let songs: Vec<Song> = songs.iter().map(Song::from).collect();
        Ok(self
            .lib
            .plsync_marks(&songs)?
            .into_iter()
            .map(|(id, i)| {
                let can_keep = i.can_keep();
                (
                    id,
                    SongMark {
                        status: i.status,
                        quality: i.quality,
                        kept: i.kept,
                        discover: i.discover,
                        can_keep,
                        suspect: i.suspect,
                    },
                )
            })
            .collect())
    }

    // -- Soulseek stats and C-90 --------------------------------------------------------------------

    pub fn cached_stats(&self) -> Option<StatsInfo> {
        self.lib.cached_stats().map(|c| c.value.into())
    }

    pub fn stats(&self) -> R<StatsInfo> {
        Ok(self.lib.stats()?.into())
    }

    /// The anti-leech scene was shown (plsync counts, to space them out).
    pub fn leech_seen(&self) -> R<()> {
        self.mascot(MascotEvent::LeechSeen)
    }

    /// "Don't show this again" (for every plsync app, the web UI included).
    pub fn leech_off(&self) -> R<()> {
        self.mascot(MascotEvent::LeechOff)
    }

    // -- scrobbles ----------------------------------------------------------------------------------

    pub fn now_playing(&self, song_id: String) {
        self.lib.now_playing(&song_id)
    }

    /// Half the song (or 4 minutes) was played; waits in the cache when offline.
    pub fn played(&self, song_id: String, time_ms: u64) {
        self.lib.played(&song_id, time_ms)
    }

    pub fn flush_scrobbles(&self) -> u32 {
        self.lib.flush_scrobbles() as u32
    }
}

impl Client {
    fn mascot(&self, e: MascotEvent) -> R<()> {
        let pl = self.lib.plsync().ok_or_else(|| CoreError::Server("Connect plsync first.".into()))?;
        Ok(pl.mascot_event(e)?)
    }
}
