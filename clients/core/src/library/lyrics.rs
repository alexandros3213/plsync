//! Lyrics: with times when the server has them, plain text otherwise.

use super::Library;
use crate::error::{Error, Result};
use crate::models::{LyricLine, Lyrics, Song};

const DAY_S: u64 = 24 * 60 * 60;

impl Library {
    /// The song's lyrics; None when there are none. Remembered, so they show
    /// offline too. "None" and plain text are asked for again after a day (lyrics
    /// or their times may have been added), synced lyrics after a month.
    pub fn lyrics(&self, song: &Song) -> Result<Option<Lyrics>> {
        let key = format!("nd.lyrics.{}", song.id);
        let last = self.cache.get::<Option<Lyrics>>(&key);
        if let Some(c) = &last {
            let synced = c.value.as_ref().is_some_and(|l| l.synced);
            if c.age_s < if synced { 30 * DAY_S } else { DAY_S } {
                return Ok(c.value.clone());
            }
        }
        self.fetch(&key, self.ask_lyrics(song)).or_else(|e| last.map(|c| c.value).ok_or(e))
    }

    fn ask_lyrics(&self, song: &Song) -> Result<Option<Lyrics>> {
        match self.nd.lyrics_by_id(&song.id) {
            Ok(versions) => {
                let mut all: Vec<Lyrics> = versions.into_iter().map(Lyrics::from).filter(has_words).collect();
                if !all.is_empty() {
                    let best = all.iter().position(|l| l.synced).unwrap_or(0);
                    return Ok(Some(all.swap_remove(best)));
                }
            }
            Err(e @ (Error::Network(_) | Error::Unauthorized(_))) => return Err(e),
            Err(e) => log::info!("getLyricsBySongId: {e}"), // a server without OpenSubsonic's lyrics
        }
        let text = self.nd.lyrics_by_name(&song.artist, &song.title)?.unwrap_or_default();
        Ok(Some(from_text(&text)).filter(has_words))
    }
}

fn has_words(l: &Lyrics) -> bool {
    l.lines.iter().any(|l| !l.text.is_empty())
}

/// Lyrics from one text: plain lines, or an .lrc file's `[01:23.45] words`.
/// Empty lines stay, as pauses.
fn from_text(text: &str) -> Lyrics {
    let mut timed = Vec::new();
    let mut offset = 0;
    for line in text.lines() {
        let mut rest = line.trim();
        let mut times = Vec::new();
        while let Some((tag, after)) = rest.strip_prefix('[').and_then(|r| r.split_once(']')) {
            match lrc_time(tag) {
                Some(t) => times.push(t),
                None if tag.starts_with("offset:") => offset = tag[7..].trim().parse().unwrap_or(0),
                None if times.is_empty() => {} // [ar:...], [ti:...], or a plain "[Chorus]"
                None => break,
            }
            rest = after.trim_start();
        }
        timed.extend(times.into_iter().map(|t: i64| (t, rest.to_string())));
    }
    if timed.is_empty() {
        let lines = text.trim().lines().map(|l| LyricLine { start_ms: None, text: l.trim().to_string() }).collect();
        return Lyrics { synced: false, lines };
    }
    timed.sort_by_key(|(t, _)| *t);
    let line = |(t, text): (i64, String)| LyricLine { start_ms: Some((t - offset).max(0) as u64), text };
    Lyrics { synced: true, lines: timed.into_iter().map(line).collect() }
}

/// `01:23.45` (or `:45`, `.450`, no fraction) in milliseconds.
fn lrc_time(tag: &str) -> Option<i64> {
    let (min, sec) = tag.split_once(':')?;
    let (sec, frac) = sec.split_once(['.', ':']).unwrap_or((sec, ""));
    let num = |s: &str| s.parse::<u32>().ok().map(i64::from);
    let frac = match frac.len() {
        0 => 0,
        n @ 1..=3 => num(frac)? * [100, 10, 1][n - 1],
        _ => return None,
    };
    Some((num(min)? * 60 + num(sec)?) * 1000 + frac)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn line(start_ms: Option<u64>, text: &str) -> LyricLine {
        LyricLine { start_ms, text: text.into() }
    }

    #[test]
    fn plain_text_keeps_its_pauses() {
        let l = from_text("\nThe pier is dark\n\n [Chorus] \nand so am I\n\n");
        assert!(!l.synced);
        let lines: Vec<&str> = l.lines.iter().map(|l| l.text.as_str()).collect();
        assert_eq!(lines, ["The pier is dark", "", "[Chorus]", "and so am I"]);
    }

    #[test]
    fn lrc_text_gets_its_times() {
        let l = from_text("[ar:Nobody]\n[offset:+500]\n[00:01.50]One\n[00:03]\n[00:12.345][00:05.5] Again\n");
        assert!(l.synced);
        assert_eq!(
            l.lines,
            [line(Some(1000), "One"), line(Some(2500), ""), line(Some(5000), "Again"), line(Some(11845), "Again")]
        );
        assert_eq!(lrc_time("61:02"), Some(3_662_000));
        assert_eq!(lrc_time("ti:Song"), None);
    }
}
