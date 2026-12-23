//! The apps' settings file (JSON). The desktop app keeps it in
//! `%APPDATA%\plsync-player\config.json`; Android stores the same struct
//! in its encrypted preferences.

use std::path::Path;

use serde::{Deserialize, Serialize};

use crate::error::{Error, Result};
use crate::plsync::PlsyncLogin;
use crate::subsonic::Credentials;

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Config {
    /// Navidrome (salt + token, never the password).
    pub navidrome: Option<Credentials>,
    /// plsync (optional: the players work with Navidrome alone).
    pub plsync: Option<PlsyncLogin>,
    pub audio: AudioPrefs,
    /// Hide C-90's comments (the protest still follows plsync's own rules).
    pub quiet_mascot: bool,
    /// The web UI's palettes: mono, amber, emerald, nord, sepia, blossom.
    pub theme: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct AudioPrefs {
    /// Windows: take the audio device for ourselves (bit-perfect, no system mixer).
    pub exclusive: bool,
    /// Windows: switch to exclusive whenever the window is fullscreen.
    pub exclusive_in_fullscreen: bool,
    /// Apply ReplayGain from the tags: "off", "track" or "album".
    pub replay_gain: String,
    /// 0.0 ..= 1.0
    pub volume: f32,
    /// Ask Navidrome to transcode above this bitrate (kbps); None = original files.
    pub max_kbps: Option<u32>,
}

impl Default for AudioPrefs {
    fn default() -> Self {
        AudioPrefs {
            exclusive: false,
            exclusive_in_fullscreen: true,
            replay_gain: "album".into(),
            volume: 0.8,
            max_kbps: None,
        }
    }
}

impl Config {
    /// The file, or defaults when there is none yet. A broken file is an error
    /// (so it is never overwritten by accident).
    pub fn load(path: &Path) -> Result<Config> {
        match std::fs::read_to_string(path) {
            Ok(s) => serde_json::from_str(&s).map_err(|e| Error::decode(&path.display().to_string(), e)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Config::default()),
            Err(e) => Err(Error::Cache(format!("{}: {e}", path.display()))),
        }
    }

    /// Written to a temporary file first, then renamed: never half a file.
    pub fn save(&self, path: &Path) -> Result<()> {
        let io = |e: std::io::Error| Error::Cache(format!("{}: {e}", path.display()));
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir).map_err(io)?;
        }
        let tmp = path.with_extension("json.tmp");
        let json = serde_json::to_vec_pretty(self).map_err(|e| Error::Cache(e.to_string()))?;
        std::fs::write(&tmp, json).map_err(io)?;
        std::fs::rename(&tmp, path).map_err(io)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_and_defaults() {
        let dir = std::env::temp_dir().join(format!("plsync-core-test-{}", fastrand::u64(..)));
        let path = dir.join("config.json");
        assert_eq!(Config::load(&path).unwrap(), Config::default());
        let c = Config {
            navidrome: Some(Credentials::from_password("nas:4533", "me", "pw")),
            audio: AudioPrefs { exclusive: true, ..Default::default() },
            ..Default::default()
        };
        c.save(&path).unwrap();
        assert_eq!(Config::load(&path).unwrap(), c);
        std::fs::write(&path, "{ broken").unwrap();
        assert!(Config::load(&path).is_err());
        let _ = std::fs::remove_dir_all(dir);
    }
}
