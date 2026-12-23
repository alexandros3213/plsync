//! Starred songs (the heart), and a handful of random ones.

use std::collections::HashMap;

use serde_json::Value;

use super::Library;
use crate::cache::{now_ms, Cached};
use crate::error::Result;
use crate::models::Song;
use crate::text::iso_utc;

const KEY: &str = "nd.starred";

impl Library {
    pub fn cached_starred_songs(&self) -> Option<Cached<Vec<Song>>> {
        self.cache.get(KEY)
    }

    /// Your starred songs, last starred first.
    pub fn starred_songs(&self) -> Result<Vec<Song>> {
        let mut songs = self.nd.starred()?.songs;
        for s in &mut songs {
            s.starred.get_or_insert_default(); // a server may leave the time out
        }
        songs.sort_by(|a, b| b.starred.cmp(&a.starred));
        self.fetch(KEY, Ok(songs))
    }

    /// Hearts for songs from a cached answer: when the starred songs were read
    /// after it, those know better (a star set in another app).
    pub(super) fn renew_stars(&self, songs: &mut [Song], age_s: u64) {
        if self.cache.age_s(KEY).is_none_or(|a| a >= age_s) {
            return;
        }
        let list = self.cached_starred_songs().map(|c| c.value).unwrap_or_default();
        let since: HashMap<&str, &Option<String>> = list.iter().map(|s| (s.id.as_str(), &s.starred)).collect();
        for s in songs {
            s.starred = since.get(s.id.as_str()).and_then(|at| (*at).clone());
        }
    }

    /// Star a song, or take the star away. The cached lists follow, so the heart
    /// stays as you left it when a list opens from the cache.
    pub fn star(&self, song_id: &str, on: bool) -> Result<()> {
        self.nd.star(song_id, on)?;
        let mark = if on { Value::String(iso_utc(now_ms())) } else { Value::Null };
        let mut song = None;
        let found = self.cache.change_all("nd.", &format!("\"id\":{}", Value::from(song_id)), |answer| {
            set_star(answer, song_id, &mark, &mut song);
        });
        if let Err(e) = found {
            log::warn!("cached stars: {e}");
        }
        if let Some(mut list) = self.cached_starred_songs().map(|c| c.value) {
            list.retain(|s| s.id != song_id);
            if let Some(s) = song.filter(|_| on) {
                list.insert(0, s);
            }
            let _ = self.cache.put(KEY, &list);
        }
        Ok(())
    }

    /// Songs picked by the server.
    pub fn random_songs(&self, size: u32) -> Result<Vec<Song>> {
        self.nd.random_songs(size)
    }
}

/// Every copy of the song in a cached answer gets the mark; one is handed out.
fn set_star(v: &mut Value, id: &str, mark: &Value, out: &mut Option<Song>) {
    match v {
        Value::Array(list) => list.iter_mut().for_each(|v| set_star(v, id, mark, out)),
        Value::Object(o) if o.contains_key("title") => {
            if o.get("id").and_then(Value::as_str) == Some(id) {
                o.insert("starred".into(), mark.clone());
                if out.is_none() {
                    *out = serde_json::from_value(Value::Object(o.clone())).ok();
                }
            }
        }
        Value::Object(o) => o.values_mut().for_each(|v| set_star(v, id, mark, out)),
        _ => {}
    }
}
