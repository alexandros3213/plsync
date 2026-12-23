//! A small SQLite file next to the app's settings:
//!
//! * `kv`: the last answer of each screen (playlists, albums, stats, ...) as
//!   JSON, so the app opens on it at once and refreshes behind it;
//! * `scrobbles`: plays made while Navidrome was unreachable, sent later.

use std::path::Path;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

use rusqlite::{params, Connection, OptionalExtension};
use serde::de::DeserializeOwned;
use serde::Serialize;
use serde_json::Value;

use crate::error::{Error, Result};

const SCHEMA: i64 = 1;

pub struct Cache {
    conn: Mutex<Connection>,
}

/// A cached value and how old it is.
#[derive(Debug, Clone, PartialEq)]
pub struct Cached<T> {
    pub value: T,
    pub age_s: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PendingScrobble {
    pub song_id: String,
    pub time_ms: u64,
}

pub fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

impl Cache {
    pub fn open(path: &Path) -> Result<Self> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir).map_err(|e| Error::Cache(format!("{}: {e}", dir.display())))?;
        }
        Self::setup(Connection::open(path)?)
    }

    /// For tests and demo mode.
    pub fn in_memory() -> Result<Self> {
        Self::setup(Connection::open_in_memory()?)
    }

    fn setup(conn: Connection) -> Result<Self> {
        conn.execute_batch(
            "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
             CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, saved_ms INTEGER NOT NULL);
             CREATE TABLE IF NOT EXISTS scrobbles (id INTEGER PRIMARY KEY, song_id TEXT NOT NULL,
                                                   time_ms INTEGER NOT NULL);",
        )?;
        let v: i64 = conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        if v < SCHEMA {
            conn.execute_batch(&format!("PRAGMA user_version={SCHEMA}"))?;
        }
        Ok(Cache { conn: Mutex::new(conn) })
    }

    fn conn(&self) -> std::sync::MutexGuard<'_, Connection> {
        // A panic while holding the lock leaves a usable connection: carry on.
        self.conn.lock().unwrap_or_else(|p| p.into_inner())
    }

    pub fn put<T: Serialize + ?Sized>(&self, key: &str, value: &T) -> Result<()> {
        let json = serde_json::to_string(value).map_err(|e| Error::Cache(e.to_string()))?;
        self.conn().execute(
            "INSERT INTO kv (key, value, saved_ms) VALUES (?1, ?2, ?3)
             ON CONFLICT(key) DO UPDATE SET value=excluded.value, saved_ms=excluded.saved_ms",
            params![key, json, now_ms() as i64],
        )?;
        Ok(())
    }

    /// The cached value; None if missing or unreadable (e.g. after an app update
    /// changed its shape: it is simply fetched again).
    pub fn get<T: DeserializeOwned>(&self, key: &str) -> Option<Cached<T>> {
        let row: Option<(String, i64)> = self
            .conn()
            .query_row("SELECT value, saved_ms FROM kv WHERE key=?1", params![key], |r| Ok((r.get(0)?, r.get(1)?)))
            .optional()
            .ok()
            .flatten();
        let (json, saved) = row?;
        let value = serde_json::from_str(&json).ok()?;
        Some(Cached { value, age_s: now_ms().saturating_sub(saved as u64) / 1000 })
    }

    /// How old the cached value is, without reading it.
    pub fn age_s(&self, key: &str) -> Option<u64> {
        let saved = self.conn().query_row("SELECT saved_ms FROM kv WHERE key=?1", params![key], |r| r.get::<_, i64>(0));
        Some(now_ms().saturating_sub(saved.ok()? as u64) / 1000)
    }

    /// Edit every value under `key_prefix` that contains `needle` (a piece of its
    /// JSON). They stay as old as they are.
    pub fn change_all(&self, key_prefix: &str, needle: &str, mut change: impl FnMut(&mut Value)) -> Result<()> {
        let c = self.conn();
        let mut st = c.prepare("SELECT key, value FROM kv WHERE key LIKE ?1 || '%' AND instr(value, ?2) > 0")?;
        let rows = st.query_map(params![key_prefix, needle], |r| Ok((r.get(0)?, r.get(1)?)))?;
        for (key, json) in rows.collect::<std::result::Result<Vec<(String, String)>, _>>()? {
            let Ok(mut value) = serde_json::from_str::<Value>(&json) else { continue };
            change(&mut value);
            c.execute("UPDATE kv SET value=?2 WHERE key=?1", params![key, value.to_string()])?;
        }
        Ok(())
    }

    pub fn forget_one(&self, key: &str) -> Result<()> {
        self.conn().execute("DELETE FROM kv WHERE key=?1", params![key])?;
        Ok(())
    }

    pub fn forget(&self, key_prefix: &str) -> Result<()> {
        self.conn().execute("DELETE FROM kv WHERE key LIKE ?1 || '%'", params![key_prefix])?;
        Ok(())
    }

    // -- offline scrobbles -----------------------------------------------------------------------

    pub fn queue_scrobble(&self, song_id: &str, time_ms: u64) -> Result<()> {
        let c = self.conn();
        c.execute("INSERT INTO scrobbles (song_id, time_ms) VALUES (?1, ?2)", params![song_id, time_ms as i64])?;
        // Keep it bounded: a phone offline for months shouldn't grow without end.
        c.execute("DELETE FROM scrobbles WHERE id NOT IN (SELECT id FROM scrobbles ORDER BY id DESC LIMIT 5000)", [])?;
        Ok(())
    }

    pub fn pending_scrobbles(&self, limit: usize) -> Result<Vec<(i64, PendingScrobble)>> {
        let c = self.conn();
        let mut st = c.prepare("SELECT id, song_id, time_ms FROM scrobbles ORDER BY id LIMIT ?1")?;
        let rows = st.query_map(params![limit as i64], |r| {
            Ok((r.get::<_, i64>(0)?, PendingScrobble { song_id: r.get(1)?, time_ms: r.get::<_, i64>(2)? as u64 }))
        })?;
        Ok(rows.collect::<std::result::Result<_, _>>()?)
    }

    pub fn drop_scrobble(&self, id: i64) -> Result<()> {
        self.conn().execute("DELETE FROM scrobbles WHERE id=?1", params![id])?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn put_get_and_bad_shapes() {
        let c = Cache::in_memory().unwrap();
        c.put("a", &vec![1, 2, 3]).unwrap();
        assert_eq!(c.get::<Vec<i32>>("a").unwrap().value, vec![1, 2, 3]);
        assert!(c.get::<String>("a").is_none()); // another shape: treated as missing
        c.forget("a").unwrap();
        assert!(c.get::<Vec<i32>>("a").is_none());
    }

    #[test]
    fn changes_only_the_answers_with_the_needle() {
        let c = Cache::in_memory().unwrap();
        for (key, title) in [("nd.a", "one"), ("nd.b", "two"), ("pl.a", "one")] {
            c.put(key, &serde_json::json!({ "title": title })).unwrap();
        }
        c.change_all("nd.", "\"title\":\"one\"", |v| v["seen"] = true.into()).unwrap();
        let seen = |k: &str| c.get::<Value>(k).unwrap().value.get("seen").is_some();
        assert_eq!((seen("nd.a"), seen("nd.b"), seen("pl.a")), (true, false, false));
        assert_eq!(c.age_s("nd.a"), Some(0));
        c.forget_one("nd.a").unwrap();
        assert!(c.age_s("nd.a").is_none() && c.age_s("nd.b").is_some());
    }

    #[test]
    fn scrobbles_wait_in_order() {
        let c = Cache::in_memory().unwrap();
        c.queue_scrobble("s1", 10).unwrap();
        c.queue_scrobble("s2", 20).unwrap();
        let p = c.pending_scrobbles(10).unwrap();
        assert_eq!(p.iter().map(|(_, s)| s.song_id.as_str()).collect::<Vec<_>>(), ["s1", "s2"]);
        c.drop_scrobble(p[0].0).unwrap();
        assert_eq!(c.pending_scrobbles(10).unwrap().len(), 1);
    }
}
