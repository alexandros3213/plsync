//! Signing in: what the form holds, and the cache file of each account.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use plsync_core::cache::Cache;
use plsync_core::plsync::PlsyncLogin;
use plsync_core::subsonic::Credentials;

use crate::error::{CoreError, R};

/// The one cache file of app versions before 0.2, whatever the account.
const OLD_CACHE: &str = "plsync-core.sqlite";

/// What to do with [`OLD_CACHE`].
#[derive(PartialEq)]
pub(crate) enum Found {
    /// A saved sign-in goes on: that cache is its own (plays made offline wait in it).
    TakeOver,
    /// A new sign-in: it is another account's.
    Leave,
}

/// The account's cache. Each has its own file, so the lists of another library
/// (or the demo's) never show up after signing in.
pub(crate) fn open_cache(cache_dir: &str, account: &Credentials, old: Found) -> R<Arc<Cache>> {
    let dir = PathBuf::from(cache_dir);
    std::fs::create_dir_all(&dir).map_err(|e| CoreError::Other(format!("cache folder: {e}")))?;
    let file = dir.join(format!("library-{}.sqlite", account.account_key()));
    if old == Found::TakeOver && !file.exists() {
        rename_database(&dir.join(OLD_CACHE), &file);
    }
    Ok(Arc::new(Cache::open(&file)?))
}

/// SQLite keeps the last changes in a file next to the database: they move together.
fn rename_database(from: &Path, to: &Path) {
    let with = |p: &Path, end: &str| PathBuf::from(format!("{}{end}", p.display()));
    for end in ["-wal", "-shm", ""] {
        let (from, to) = (with(from, end), with(to, end));
        if from.exists() {
            if let Err(e) = std::fs::rename(&from, &to) {
                log::warn!("cache: {}: {e}", from.display());
            }
        }
    }
}

pub(crate) fn plsync_login(url: Option<String>, token: Option<String>) -> Option<PlsyncLogin> {
    match (url.map(|u| u.trim().to_string()), token.map(|t| t.trim().to_string())) {
        (Some(server), Some(token)) if !server.is_empty() && !token.is_empty() => Some(PlsyncLogin { server, token }),
        _ => None,
    }
}

/// Like [`plsync_login`], for a form: half of it (an address without a token, or
/// the other way round) is a mistake to point out, not "no plsync".
pub(crate) fn plsync_from_form(url: Option<String>, token: Option<String>) -> R<Option<PlsyncLogin>> {
    let filled = |s: &Option<String>| s.as_deref().is_some_and(|v| !v.trim().is_empty());
    match (filled(&url), filled(&token)) {
        (true, false) => Err(CoreError::Other("plsync needs its app token too (plsync → Settings → Apps).".into())),
        (false, true) => Err(CoreError::Other("plsync needs its address too, e.g. http://192.168.1.10:8080.".into())),
        _ => Ok(plsync_login(url, token)),
    }
}
