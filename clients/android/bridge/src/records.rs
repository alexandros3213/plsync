//! The records Kotlin sees, made from plsync-core's models.

use plsync_core::library::{self, PlaylistRules};
use plsync_core::models::{self, AlbumList, ReplayGain, Song};

/// What signs in: the password is hashed at once and not kept.
#[derive(Debug, Clone, uniffi::Record)]
pub struct Login {
    pub navidrome_url: String,
    pub user: String,
    pub password: String,
    /// plsync's address and an app token (`pls_…`, Settings → Apps); both or neither.
    pub plsync_url: Option<String>,
    pub plsync_token: Option<String>,
}

/// What the app stores to sign in again (no password: Subsonic's salt + token).
#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct SavedLogin {
    pub navidrome_url: String,
    pub user: String,
    pub salt: String,
    pub token: String,
    pub plsync_url: Option<String>,
    pub plsync_token: Option<String>,
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct Track {
    pub id: String,
    pub title: String,
    pub artist: String,
    pub album: String,
    pub album_id: Option<String>,
    pub artist_id: Option<String>,
    pub cover_art: Option<String>,
    /// Seconds.
    pub duration: u32,
    pub track: Option<u32>,
    pub disc: Option<u32>,
    pub year: Option<u32>,
    pub genre: Option<String>,
    pub suffix: Option<String>,
    pub content_type: Option<String>,
    pub bit_rate: Option<u32>,
    pub bit_depth: Option<u32>,
    pub sampling_rate: Option<u32>,
    pub size: Option<u64>,
    pub path: Option<String>,
    pub mbid: Option<String>,
    pub starred: bool,
    pub track_gain: Option<f32>,
    pub album_gain: Option<f32>,
    /// When it came into the library (ISO 8601, sorts as text).
    pub created: Option<String>,
    pub play_count: Option<u32>,
}

impl From<&Song> for Track {
    fn from(s: &Song) -> Self {
        let rg = s.replay_gain.as_ref();
        Track {
            id: s.id.clone(),
            title: s.title.clone(),
            artist: s.artist.clone(),
            album: s.album.clone(),
            album_id: s.album_id.clone(),
            artist_id: s.artist_id.clone(),
            cover_art: s.cover_art.clone(),
            duration: s.duration,
            track: s.track,
            disc: s.disc_number,
            year: s.year,
            genre: s.genre.clone(),
            suffix: s.suffix.clone(),
            content_type: s.content_type.clone(),
            bit_rate: s.bit_rate,
            bit_depth: s.bit_depth,
            sampling_rate: s.sampling_rate,
            size: s.size,
            path: s.path.clone(),
            mbid: s.music_brainz_id.clone(),
            starred: s.starred.is_some(),
            track_gain: rg.and_then(|g| g.track_gain),
            album_gain: rg.and_then(|g| g.album_gain),
            created: s.created.clone(),
            play_count: s.play_count.map(|n| n.min(u32::MAX as u64) as u32),
        }
    }
}

impl From<&Track> for Song {
    fn from(t: &Track) -> Self {
        let rg = (t.track_gain.is_some() || t.album_gain.is_some()).then(|| ReplayGain {
            track_gain: t.track_gain,
            album_gain: t.album_gain,
            ..Default::default()
        });
        Song {
            id: t.id.clone(),
            title: t.title.clone(),
            artist: t.artist.clone(),
            album: t.album.clone(),
            album_id: t.album_id.clone(),
            artist_id: t.artist_id.clone(),
            cover_art: t.cover_art.clone(),
            duration: t.duration,
            track: t.track,
            disc_number: t.disc,
            year: t.year,
            genre: t.genre.clone(),
            suffix: t.suffix.clone(),
            content_type: t.content_type.clone(),
            bit_rate: t.bit_rate,
            bit_depth: t.bit_depth,
            sampling_rate: t.sampling_rate,
            size: t.size,
            path: t.path.clone(),
            music_brainz_id: t.mbid.clone(),
            starred: t.starred.then(String::new),
            created: t.created.clone(),
            play_count: t.play_count.map(u64::from),
            replay_gain: rg,
        }
    }
}

pub(crate) fn tracks(songs: &[Song]) -> Vec<Track> {
    songs.iter().map(Track::from).collect()
}

/// What a playlist is to plsync.
#[derive(Debug, Clone, Copy, PartialEq, Eq, uniffi::Enum)]
pub enum PlaylistKind {
    /// One of yours.
    Own,
    /// Discover / weekly / sister mix: songs come and go unless you keep them.
    Discover,
    /// plsync's "Kept" playlist.
    Kept,
    /// plsync's own lists ("plsync · wrong songs").
    Plsync,
    /// Someone else's.
    Shared,
}

impl From<library::PlaylistKind> for PlaylistKind {
    fn from(k: library::PlaylistKind) -> Self {
        use library::PlaylistKind as K;
        match k {
            K::Own => PlaylistKind::Own,
            K::Discover => PlaylistKind::Discover,
            K::Kept => PlaylistKind::Kept,
            K::Plsync => PlaylistKind::Plsync,
            K::Shared => PlaylistKind::Shared,
        }
    }
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct PlaylistInfo {
    pub id: String,
    pub name: String,
    pub owner: Option<String>,
    pub song_count: u32,
    pub duration: u32,
    pub cover_art: Option<String>,
    pub changed: Option<String>,
    pub comment: Option<String>,
    pub kind: PlaylistKind,
    /// Empty in lists; filled by [`Client::playlist`].
    pub songs: Vec<Track>,
    /// Songs can be taken out ([`Client::remove_from_playlist`]). Whether it takes
    /// new ones: [`SaveTargetInfo::can_add`].
    pub can_edit: bool,
    /// Why not (or what to know about it), as a sentence for the user.
    pub edit_note: Option<String>,
}

impl PlaylistInfo {
    pub(crate) fn new(p: &models::Playlist, rules: &PlaylistRules) -> Self {
        let rule = rules.of(p);
        PlaylistInfo {
            id: p.id.clone(),
            name: p.name.clone(),
            owner: p.owner.clone(),
            song_count: p.song_count,
            duration: p.duration,
            cover_art: p.cover_art.clone(),
            changed: p.changed.clone(),
            comment: p.comment.clone(),
            kind: rule.kind.into(),
            songs: tracks(&p.songs),
            can_edit: rule.remove,
            edit_note: rule.note,
        }
    }
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct AlbumInfo {
    pub id: String,
    pub name: String,
    pub artist: String,
    pub cover_art: Option<String>,
    pub song_count: u32,
    pub duration: u32,
    pub year: Option<u32>,
    pub genre: Option<String>,
    /// Empty in lists; filled by [`Client::album`].
    pub songs: Vec<Track>,
}

impl From<&models::Album> for AlbumInfo {
    fn from(a: &models::Album) -> Self {
        AlbumInfo {
            id: a.id.clone(),
            name: a.name.clone(),
            artist: a.artist.clone(),
            cover_art: a.cover_art.clone(),
            song_count: a.song_count,
            duration: a.duration,
            year: a.year,
            genre: a.genre.clone(),
            songs: tracks(&a.songs),
        }
    }
}

pub(crate) fn albums(list: &[models::Album]) -> Vec<AlbumInfo> {
    list.iter().map(AlbumInfo::from).collect()
}

#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct ArtistInfo {
    pub id: String,
    pub name: String,
    pub album_count: u32,
    pub cover_art: Option<String>,
    pub starred: bool,
}

impl From<&models::Artist> for ArtistInfo {
    fn from(a: &models::Artist) -> Self {
        ArtistInfo {
            id: a.id.clone(),
            name: a.name.clone(),
            album_count: a.album_count,
            cover_art: a.cover_art.clone(),
            starred: a.starred.is_some(),
        }
    }
}

pub(crate) fn artists(list: &[models::Artist]) -> Vec<ArtistInfo> {
    list.iter().map(ArtistInfo::from).collect()
}

/// Everything on an artist's page.
#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct ArtistPage {
    pub artist: ArtistInfo,
    /// Plain text, no HTML. None when the server knows nothing.
    pub bio: Option<String>,
    /// Newest first.
    pub albums: Vec<AlbumInfo>,
    pub top_songs: Vec<Track>,
    /// Only artists that are in the library.
    pub similar: Vec<ArtistInfo>,
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct SearchHits {
    pub artists: Vec<ArtistInfo>,
    pub albums: Vec<AlbumInfo>,
    pub songs: Vec<Track>,
}

/// One line of the lyrics; an empty text is a pause.
#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct LyricLine {
    /// Milliseconds into the song; None when the lyrics have no times.
    pub start_ms: Option<u64>,
    pub text: String,
}

#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct LyricsInfo {
    /// Every line has its time.
    pub synced: bool,
    pub lines: Vec<LyricLine>,
}

impl From<models::Lyrics> for LyricsInfo {
    fn from(l: models::Lyrics) -> Self {
        let line = |l: models::LyricLine| LyricLine { start_ms: l.start_ms, text: l.text };
        LyricsInfo { synced: l.synced, lines: l.lines.into_iter().map(line).collect() }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, uniffi::Enum)]
pub enum AlbumSort {
    Newest,
    Recent,
    Frequent,
    Random,
    Starred,
    ByName,
}

impl From<AlbumSort> for AlbumList {
    fn from(s: AlbumSort) -> Self {
        match s {
            AlbumSort::Newest => AlbumList::Newest,
            AlbumSort::Recent => AlbumList::Recent,
            AlbumSort::Frequent => AlbumList::Frequent,
            AlbumSort::Random => AlbumList::Random,
            AlbumSort::Starred => AlbumList::Starred,
            AlbumSort::ByName => AlbumList::ByName,
        }
    }
}

/// A playlist in the "Save to playlist" sheet.
#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct SaveTargetInfo {
    pub playlist_id: String,
    pub name: String,
    /// Already in it.
    pub contains: bool,
    /// It takes songs; if not, `note` says why.
    pub can_add: bool,
    pub note: Option<String>,
    pub song_count: u32,
    pub cover_art: Option<String>,
}

impl From<library::SaveTarget> for SaveTargetInfo {
    fn from(t: library::SaveTarget) -> Self {
        SaveTargetInfo {
            playlist_id: t.playlist.id,
            name: t.playlist.name,
            contains: t.contains,
            can_add: t.can_add,
            note: t.note,
            song_count: t.playlist.song_count,
            cover_art: t.playlist.cover_art,
        }
    }
}

/// What a change to a playlist did.
#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct EditResult {
    /// One sentence for the user.
    pub message: String,
    /// Songs added or taken out.
    pub changed: u32,
    /// False: plsync is syncing and applies the change when that ends.
    pub done: bool,
    /// Read the playlist again after this many seconds (0: now).
    pub reload_after_s: u32,
}

impl From<library::Edited> for EditResult {
    fn from(e: library::Edited) -> Self {
        EditResult { message: e.message, changed: e.changed, done: e.done, reload_after_s: e.reload_after_s }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct SaveResult {
    pub message: String,
    /// plsync keeps it now (it came from a Discover playlist).
    pub kept: bool,
}

/// `done == false`: a sync is running and plsync applies it when it ends.
#[derive(Debug, Clone, PartialEq, Eq, uniffi::Record)]
pub struct Answer {
    pub done: bool,
    pub message: String,
}

impl From<models::ActionAnswer> for Answer {
    fn from(a: models::ActionAnswer) -> Self {
        Answer { done: a.done, message: a.message }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, uniffi::Enum)]
pub enum WrongKind {
    /// The right song, a bad file: plsync looks for another file of it.
    AnotherFile,
    /// The wrong song: plsync looks for the one you name.
    AnotherSong,
}

/// What plsync knows about a song (the marks next to it).
#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct SongMark {
    pub status: String,
    pub quality: Option<String>,
    pub kept: bool,
    pub discover: bool,
    pub can_keep: bool,
    /// Why plsync thinks the file may be the wrong song.
    pub suspect: Option<String>,
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct TopSharedInfo {
    pub name: String,
    pub times: u32,
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct LeechInfo {
    pub text: String,
    pub can_silence: bool,
}

#[derive(Debug, Clone, PartialEq, uniffi::Record)]
pub struct StatsInfo {
    pub downloaded: u64,
    pub uploaded: u64,
    pub uploaded_bytes: u64,
    pub people_served: u64,
    pub shared_files: Option<u64>,
    pub ratio: Option<f64>,
    pub top_shared: Vec<TopSharedInfo>,
    /// "great", "ok", "leech", …
    pub verdict: String,
    /// C-90's line about it, and its animation ("success", "talk_angry", …).
    pub mascot_text: Option<String>,
    pub mascot_mood: Option<String>,
    /// Set when C-90 should make its anti-leech scene.
    pub leech: Option<LeechInfo>,
}

impl From<models::SoulseekStats> for StatsInfo {
    fn from(s: models::SoulseekStats) -> Self {
        let m = s.mascot.as_ref();
        StatsInfo {
            downloaded: s.downloaded,
            uploaded: s.uploaded,
            uploaded_bytes: s.uploaded_bytes,
            people_served: s.people_served,
            shared_files: s.shared_files,
            ratio: s.ratio,
            top_shared: s.top_shared.iter().map(|t| TopSharedInfo { name: t.name.clone(), times: t.times }).collect(),
            mascot_text: m.map(|m| m.text.clone()).filter(|t| !t.is_empty()),
            mascot_mood: m.map(|m| m.verdict.clone()).filter(|t| !t.is_empty()),
            leech: m
                .and_then(|m| m.leech.as_ref())
                .map(|l| LeechInfo { text: l.text.clone(), can_silence: l.can_silence }),
            verdict: s.verdict,
        }
    }
}
