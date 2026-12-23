//! Artists: the list, and one artist's page.

use std::cmp::Reverse;
use std::time::Duration;

use super::{Later, Library};
use crate::cache::Cached;
use crate::error::Result;
use crate::models::{Album, Artist, ArtistInfo, ArtistPage, Song};
use crate::text::{fold, plain_text};

/// Songs under "Top songs".
const TOP: usize = 10;
/// Similar artists asked for.
const SIMILAR: u32 = 12;
/// How long the page waits for its extras. The server may have to ask Last.fm.
const EXTRAS_WAIT: Duration = Duration::from_secs(3);
/// A biography is asked for again after this long.
const INFO_GOOD_FOR_S: u64 = 7 * 24 * 60 * 60;

impl Library {
    pub fn cached_artists(&self) -> Option<Cached<Vec<Artist>>> {
        self.cache.get("nd.artists")
    }

    /// Every artist by name; capitals and accents don't matter for the order.
    pub fn artists(&self) -> Result<Vec<Artist>> {
        let mut list = self.nd.artists()?;
        list.sort_by_cached_key(|a| (fold(&a.name), a.name.clone()));
        self.fetch("nd.artists", Ok(list))
    }

    /// An artist's page: albums (newest first), top songs, biography and similar
    /// artists. The last three are extras: the page opens without them too.
    /// Offline, the page as it was last time.
    pub fn artist(&self, id: &str) -> Result<ArtistPage> {
        let key = format!("nd.artist.{id}");
        self.fetch(&key, self.artist_page(id)).or_else(|e| self.cache.get(&key).map(|c| c.value).ok_or(e))
    }

    fn artist_page(&self, id: &str) -> Result<ArtistPage> {
        let info = self.artist_info(id);
        let mut artist = self.nd.artist(id)?;
        let mut albums = std::mem::take(&mut artist.albums);
        albums.sort_by_cached_key(|a| (Reverse(a.year), Reverse(a.created.clone()), fold(&a.name)));
        let top_songs = self.top_songs(&artist, &albums);
        let info = match info {
            Ok(known) => known,
            Err(asked) => asked.within(EXTRAS_WAIT).flatten().unwrap_or_default(),
        };
        Ok(ArtistPage {
            bio: info.biography.as_deref().map(plain_text).filter(|b| !b.is_empty()),
            similar: info.similar.into_iter().filter(|a| !a.id.is_empty() && a.id != artist.id).collect(),
            artist,
            albums,
            top_songs,
        })
    }

    /// Biography and similar artists: remembered, or being asked for.
    fn artist_info(&self, id: &str) -> std::result::Result<ArtistInfo, Later<Option<ArtistInfo>>> {
        let key = format!("nd.artistinfo.{id}");
        let last = self.cache.get::<ArtistInfo>(&key);
        if let Some(c) = last.as_ref().filter(|c| c.age_s < INFO_GOOD_FOR_S) {
            return Ok(c.value.clone());
        }
        let id = id.to_string();
        Err(self.later(move |lib| match lib.fetch(&key, lib.nd.artist_info(&id, SIMILAR)) {
            Ok(i) => Some(i),
            Err(e) => {
                log::info!("artist info: {e}");
                last.map(|c| c.value)
            }
        }))
    }

    /// The server's top songs. Without Last.fm it often has none: then the
    /// artist's songs you played most, or simply their first ones.
    fn top_songs(&self, artist: &Artist, albums: &[Album]) -> Vec<Song> {
        let name = artist.name.clone();
        let asked = self.later(move |lib| lib.nd.top_songs(&name, TOP as u32));
        match asked.within(EXTRAS_WAIT) {
            Some(Ok(songs)) if !songs.is_empty() => return songs.into_iter().take(TOP).collect(),
            Some(Err(e)) => log::info!("top songs: {e}"),
            _ => {}
        }
        let name = fold(&artist.name);
        let mut songs = self.nd.search(&artist.name, 0, 0, 100).map(|r| r.songs).unwrap_or_default();
        songs.retain(|s| s.artist_id.as_deref() == Some(artist.id.as_str()) || fold(&s.artist) == name);
        if songs.is_empty() {
            for a in albums.iter().take(2) {
                songs.extend(self.album(&a.id).map(|a| a.songs).unwrap_or_default());
            }
        }
        // Most played first; of equals the newest album's, in its order.
        songs.sort_by_key(|s| (Reverse(s.play_count), Reverse(s.year), s.album.clone(), s.disc_number, s.track));
        songs.truncate(TOP);
        songs
    }
}
