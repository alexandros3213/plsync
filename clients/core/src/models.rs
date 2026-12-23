//! What the apps show. Subsonic answers deserialize straight into these
//! (camelCase, every field optional so any server version reads).

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct ReplayGain {
    pub track_gain: Option<f32>,
    pub album_gain: Option<f32>,
    pub track_peak: Option<f32>,
    pub album_peak: Option<f32>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct Song {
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
    pub disc_number: Option<u32>,
    pub year: Option<u32>,
    pub genre: Option<String>,
    pub suffix: Option<String>,
    pub content_type: Option<String>,
    pub bit_rate: Option<u32>,
    pub bit_depth: Option<u32>,
    pub sampling_rate: Option<u32>,
    pub size: Option<u64>,
    /// Navidrome's path ("Artist/Album/01 - Title.flac" unless it reports real paths).
    pub path: Option<String>,
    /// OpenSubsonic: MusicBrainz recording id.
    pub music_brainz_id: Option<String>,
    /// When it was starred (Subsonic gives a time), None if not.
    pub starred: Option<String>,
    /// When it came into the library.
    pub created: Option<String>,
    pub play_count: Option<u64>,
    pub replay_gain: Option<ReplayGain>,
}

impl Song {
    pub fn is_starred(&self) -> bool {
        self.starred.is_some()
    }

    /// "FLAC 24/96" style label from what the server reports.
    pub fn quality(&self) -> String {
        let fmt = self.suffix.as_deref().unwrap_or("?").to_uppercase();
        match (self.bit_depth, self.sampling_rate) {
            (Some(b), Some(r)) if b > 0 && r > 0 => format!("{fmt} {b}/{}", fmt_khz(r)),
            _ => match self.bit_rate {
                Some(k) if k > 0 => format!("{fmt} {k}k"),
                _ => fmt,
            },
        }
    }

    /// How plsync finds this song (see docs/client-api.md, "Songs").
    pub fn song_ref(&self) -> SongRef {
        SongRef {
            id: None,
            navidrome_id: Some(self.id.clone()),
            artist: self.artist.clone(),
            title: self.title.clone(),
            path: self.path.clone().unwrap_or_default(),
            mbid: self.music_brainz_id.clone().unwrap_or_default(),
        }
    }
}

fn fmt_khz(hz: u32) -> String {
    if hz % 1000 == 0 {
        format!("{}", hz / 1000)
    } else {
        format!("{:.1}", hz as f32 / 1000.0)
    }
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct Album {
    pub id: String,
    pub name: String,
    pub artist: String,
    pub artist_id: Option<String>,
    pub cover_art: Option<String>,
    pub song_count: u32,
    pub duration: u32,
    pub year: Option<u32>,
    pub genre: Option<String>,
    pub created: Option<String>,
    pub starred: Option<String>,
    pub play_count: Option<u64>,
    /// Only in getAlbum answers.
    #[serde(rename = "song")]
    pub songs: Vec<Song>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct Artist {
    pub id: String,
    pub name: String,
    pub cover_art: Option<String>,
    pub album_count: u32,
    /// When it was starred, None if not.
    pub starred: Option<String>,
    /// Only in getArtist answers.
    #[serde(rename = "album")]
    pub albums: Vec<Album>,
}

/// `getArtistInfo2`: what the server looked up about an artist.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct ArtistInfo {
    /// May hold HTML (Last.fm's "Read more" link).
    pub biography: Option<String>,
    #[serde(rename = "similarArtist")]
    pub similar: Vec<Artist>,
}

/// Everything the artist page shows.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct ArtistPage {
    pub artist: Artist,
    /// Plain text; None when the server knows nothing.
    pub bio: Option<String>,
    /// Newest first.
    pub albums: Vec<Album>,
    pub top_songs: Vec<Song>,
    /// Only artists that are in the library.
    pub similar: Vec<Artist>,
}

/// One line of the lyrics. An empty text is a pause.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct LyricLine {
    /// Milliseconds into the song; None in lyrics without times.
    pub start_ms: Option<u64>,
    pub text: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Lyrics {
    /// Every line has its time.
    pub synced: bool,
    pub lines: Vec<LyricLine>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct Playlist {
    pub id: String,
    pub name: String,
    pub owner: Option<String>,
    pub song_count: u32,
    pub duration: u32,
    pub public: bool,
    pub cover_art: Option<String>,
    pub created: Option<String>,
    /// Changes whenever songs are added/removed: the cache key of its songs.
    pub changed: Option<String>,
    pub comment: Option<String>,
    /// OpenSubsonic: its songs can't be changed by you (someone else's, a smart
    /// playlist, or one Navidrome imports from a .m3u file). Older servers leave it out.
    pub readonly: bool,
    /// Only in getPlaylist answers.
    #[serde(rename = "entry")]
    pub songs: Vec<Song>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SearchResults {
    #[serde(rename = "artist")]
    pub artists: Vec<Artist>,
    #[serde(rename = "album")]
    pub albums: Vec<Album>,
    #[serde(rename = "song")]
    pub songs: Vec<Song>,
}

/// Which albums `getAlbumList2` returns.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum AlbumList {
    Newest,
    Recent,
    Frequent,
    Random,
    Starred,
    ByName,
}

impl AlbumList {
    pub fn as_param(self) -> &'static str {
        match self {
            AlbumList::Newest => "newest",
            AlbumList::Recent => "recent",
            AlbumList::Frequent => "frequent",
            AlbumList::Random => "random",
            AlbumList::Starred => "starred",
            AlbumList::ByName => "alphabeticalByName",
        }
    }
}

// -- plsync (client API v1) -------------------------------------------------------------------

/// A song as plsync matches it: its own id if known, else Navidrome's view of it.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct SongRef {
    pub id: Option<String>,
    pub navidrome_id: Option<String>,
    pub artist: String,
    pub title: String,
    pub path: String,
    pub mbid: String,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PlsyncInfo {
    pub plsync: String,
    pub api: u32,
    pub schema: u32,
    pub features: Vec<String>,
    pub navidrome_url: Option<String>,
    pub sync_running: bool,
    pub wrong_playlist: String,
    pub kept_playlist: String,
}

impl PlsyncInfo {
    pub fn has(&self, feature: &str) -> bool {
        self.features.iter().any(|f| f == feature)
    }
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PlsyncPlaylist {
    pub id: String,
    pub name: String,
    pub kind: String,
    pub songs: u32,
    pub share: bool,
    pub m3u: Option<String>,
    /// Discover, sister-mix or weekly: songs come and go.
    pub discover: bool,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PlaylistRef {
    pub id: String,
    pub name: String,
    pub kind: String,
}

/// How a playlist that Navidrome fills from a file can be changed
/// (`editable-playlists`). One that isn't listed is a normal Navidrome playlist.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct EditablePlaylist {
    /// plsync's id for it, sent back with an edit.
    pub id: String,
    /// Navidrome's id, when plsync knows it.
    pub navidrome_id: Option<String>,
    pub name: String,
    /// plsync | file | smart
    pub kind: String,
    pub add: bool,
    pub remove: bool,
    /// Why not, as a sentence for the user. Empty when there is nothing to say.
    pub note: String,
}

/// What `playlist-edit` did. `done == false`: a sync is running and the change
/// is applied when it ends.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct EditAnswer {
    pub done: bool,
    pub message: String,
    pub changed: u32,
    /// Seconds until Navidrome has read the file again.
    pub reload_after_s: u32,
}

/// What plsync knows about a song (`lookup`).
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SongInfo {
    pub id: String,
    pub title: String,
    pub status: String,
    pub quality: Option<String>,
    pub file: Option<String>,
    pub kept: bool,
    /// Only in Discover-style playlists (may leave with the next rotation).
    pub discover: bool,
    /// Why plsync thinks the file may be the wrong song.
    pub suspect: Option<String>,
    pub playlists: Vec<PlaylistRef>,
}

impl SongInfo {
    /// Show a "Keep" button.
    pub fn can_keep(&self) -> bool {
        self.discover && !self.kept
    }
}

/// `{done, message}`: `done == false` means a sync is running and the change
/// is applied when it ends.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct ActionAnswer {
    pub done: bool,
    pub message: String,
    pub song: Option<SongInfo>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WrongAction {
    /// The file is the wrong version: delete it and search again.
    AnotherFile,
    /// The playlist should have had another song.
    AnotherSong,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SoulseekFile {
    pub username: String,
    pub filename: String,
    pub quality: Option<String>,
    pub ok: bool,
    pub reason: Option<String>,
    pub size: Option<u64>,
    pub length_s: Option<f64>,
    pub score: Option<f64>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SoulseekSearch {
    pub id: String,
    pub query: String,
    pub peers: u32,
    pub files: u32,
    pub results: Vec<SoulseekFile>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct TopShared {
    pub name: String,
    pub file: Option<String>,
    pub times: u32,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct TopPeer {
    pub user: String,
    pub songs: u32,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Leech {
    pub text: String,
    pub can_silence: bool,
    pub times: u32,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct MascotLine {
    pub verdict: String,
    pub text: String,
    /// C-90's protest: show it (and report `leech_seen`).
    pub leech: Option<Leech>,
}

/// Your Soulseek give and take (`GET stats`).
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SoulseekStats {
    pub downloaded: u64,
    pub uploaded: u64,
    pub uploaded_bytes: u64,
    pub people_served: u64,
    pub shared_files: Option<u64>,
    pub shared_folders: Option<u64>,
    pub ratio: Option<f64>,
    pub top_shared: Vec<TopShared>,
    pub top_peers: Vec<TopPeer>,
    pub since: Option<String>,
    /// new | praise | fair | nudge | leech
    pub verdict: String,
    pub mascot: Option<MascotLine>,
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct SyncProgress {
    pub running: bool,
    pub phase: Option<String>,
    pub step: Option<String>,
    pub done: Option<u64>,
    pub total: Option<u64>,
}
