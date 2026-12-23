//! The play queue: the list, the order it plays in (shuffle), repeat, and
//! "play next". Pure logic; the players only ask it what's current/next.

use serde::{Deserialize, Serialize};

use crate::models::Song;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
pub enum Repeat {
    #[default]
    Off,
    All,
    One,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct PlayQueue {
    songs: Vec<Song>,
    /// Play order: indexes into `songs`.
    order: Vec<usize>,
    /// Position in `order`.
    pos: Option<usize>,
    pub repeat: Repeat,
    shuffle: bool,
    /// Where it came from ("Playlist · Road trip"), for the UI.
    pub source: String,
    seed: u64,
}

impl PlayQueue {
    pub fn new() -> Self {
        PlayQueue { seed: fastrand::u64(..), ..Default::default() }
    }

    /// For tests: a fixed shuffle.
    pub fn with_seed(seed: u64) -> Self {
        PlayQueue { seed, ..Default::default() }
    }

    /// Replace the queue and start at `start` (an index into `songs`).
    pub fn play(&mut self, songs: Vec<Song>, start: usize, source: impl Into<String>) {
        self.songs = songs;
        self.source = source.into();
        if self.songs.is_empty() {
            self.order.clear();
            self.pos = None;
            return;
        }
        let start = start.min(self.songs.len() - 1);
        self.order = (0..self.songs.len()).collect();
        self.pos = Some(start);
        if self.shuffle {
            self.reshuffle_keeping(start);
        }
    }

    pub fn songs(&self) -> &[Song] {
        &self.songs
    }

    pub fn len(&self) -> usize {
        self.songs.len()
    }

    pub fn is_empty(&self) -> bool {
        self.songs.is_empty()
    }

    pub fn shuffle(&self) -> bool {
        self.shuffle
    }

    pub fn current(&self) -> Option<&Song> {
        self.pos.map(|p| &self.songs[self.order[p]])
    }

    /// Index of the current song in [`PlayQueue::songs`].
    pub fn current_index(&self) -> Option<usize> {
        self.pos.map(|p| self.order[p])
    }

    /// What comes after the current song without moving (for gapless preloading).
    pub fn peek_next(&self) -> Option<&Song> {
        self.next_pos().map(|p| &self.songs[self.order[p]])
    }

    /// Index (into [`PlayQueue::songs`]) of what comes after the current song.
    pub fn peek_next_index(&self) -> Option<usize> {
        self.next_pos().map(|p| self.order[p])
    }

    fn next_pos(&self) -> Option<usize> {
        let p = self.pos?;
        match self.repeat {
            Repeat::One => Some(p),
            _ if p + 1 < self.order.len() => Some(p + 1),
            Repeat::All => Some(0),
            Repeat::Off => None,
        }
    }

    /// Move on when a song ends. None at the end (Repeat::Off).
    pub fn advance(&mut self) -> Option<&Song> {
        self.pos = Some(self.next_pos()?);
        self.current()
    }

    /// The "next" button: like advance, but Repeat::One moves on too.
    pub fn skip_next(&mut self) -> Option<&Song> {
        let p = self.pos?;
        let n = if p + 1 < self.order.len() {
            p + 1
        } else if self.repeat == Repeat::Off {
            return None;
        } else {
            0
        };
        self.pos = Some(n);
        self.current()
    }

    /// The "previous" button (the player restarts the song instead when it has
    /// played more than a few seconds).
    pub fn skip_prev(&mut self) -> Option<&Song> {
        let p = self.pos?;
        self.pos = Some(if p > 0 {
            p - 1
        } else if self.repeat == Repeat::All {
            self.order.len() - 1
        } else {
            0
        });
        self.current()
    }

    /// Jump to a song (index into [`PlayQueue::songs`]).
    pub fn jump(&mut self, index: usize) -> Option<&Song> {
        let p = self.order.iter().position(|&i| i == index)?;
        self.pos = Some(p);
        self.current()
    }

    /// Insert right after the current song.
    pub fn play_next(&mut self, song: Song) {
        let idx = self.songs.len();
        self.songs.push(song);
        let at = self.pos.map(|p| p + 1).unwrap_or(0);
        self.order.insert(at.min(self.order.len()), idx);
        if self.pos.is_none() {
            self.pos = Some(0);
        }
    }

    /// Add at the end.
    pub fn append(&mut self, song: Song) {
        self.songs.push(song);
        self.order.push(self.songs.len() - 1);
        if self.pos.is_none() {
            self.pos = Some(0);
        }
    }

    /// Remove a song (index into [`PlayQueue::songs`]).
    pub fn remove(&mut self, index: usize) {
        if index >= self.songs.len() {
            return;
        }
        let cur = self.current_index();
        self.songs.remove(index);
        let at = self.order.iter().position(|&i| i == index).unwrap();
        self.order.remove(at);
        for i in self.order.iter_mut() {
            if *i > index {
                *i -= 1;
            }
        }
        self.pos = match (self.pos, cur) {
            _ if self.order.is_empty() => None,
            (Some(p), Some(c)) if c == index => Some(p.min(self.order.len() - 1)),
            (Some(p), _) if at < p => Some(p - 1),
            (p, _) => p,
        };
    }

    pub fn set_shuffle(&mut self, on: bool) {
        if on == self.shuffle {
            return;
        }
        self.shuffle = on;
        match self.current_index() {
            Some(cur) if on => self.reshuffle_keeping(cur),
            Some(cur) => {
                self.order = (0..self.songs.len()).collect();
                self.pos = Some(cur);
            }
            None => {}
        }
    }

    /// Shuffle everything but `keep`, which plays first.
    fn reshuffle_keeping(&mut self, keep: usize) {
        let mut rng = fastrand::Rng::with_seed(self.seed);
        self.seed = rng.u64(..);
        let mut rest: Vec<usize> = (0..self.songs.len()).filter(|&i| i != keep).collect();
        rng.shuffle(&mut rest);
        self.order = std::iter::once(keep).chain(rest).collect();
        self.pos = Some(0);
    }

    /// Indexes (into [`PlayQueue::songs`]) of the songs still to come, in play order.
    pub fn upcoming_indices(&self, n: usize) -> Vec<usize> {
        let start = self.pos.map(|p| p + 1).unwrap_or(0);
        self.order.iter().skip(start).take(n).copied().collect()
    }

    /// The songs still to come, in play order (for the "Up next" list).
    pub fn upcoming(&self, n: usize) -> Vec<&Song> {
        let start = self.pos.map(|p| p + 1).unwrap_or(0);
        self.order.iter().skip(start).take(n).map(|&i| &self.songs[i]).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn songs(n: usize) -> Vec<Song> {
        (0..n).map(|i| Song { id: format!("s{i}"), title: format!("Song {i}"), ..Default::default() }).collect()
    }

    fn ids(q: &PlayQueue) -> Vec<String> {
        q.upcoming(100).iter().map(|s| s.id.clone()).collect()
    }

    #[test]
    fn plays_in_order_and_stops() {
        let mut q = PlayQueue::with_seed(1);
        q.play(songs(3), 1, "test");
        assert_eq!(q.current().unwrap().id, "s1");
        assert_eq!(q.advance().unwrap().id, "s2");
        assert!(q.advance().is_none());
        assert_eq!(q.current().unwrap().id, "s2"); // stays on the last song
    }

    #[test]
    fn repeat_modes() {
        let mut q = PlayQueue::with_seed(1);
        q.play(songs(2), 1, "");
        q.repeat = Repeat::All;
        assert_eq!(q.advance().unwrap().id, "s0");
        q.repeat = Repeat::One;
        assert_eq!(q.advance().unwrap().id, "s0");
        assert_eq!(q.skip_next().unwrap().id, "s1"); // the button moves on anyway
        assert_eq!(q.skip_prev().unwrap().id, "s0");
    }

    #[test]
    fn shuffle_keeps_the_current_song_and_every_song() {
        let mut q = PlayQueue::with_seed(7);
        q.play(songs(20), 5, "");
        q.set_shuffle(true);
        assert_eq!(q.current().unwrap().id, "s5");
        let mut all = ids(&q);
        all.push("s5".into());
        all.sort();
        let mut want: Vec<String> = songs(20).into_iter().map(|s| s.id).collect();
        want.sort();
        assert_eq!(all, want);
        q.set_shuffle(false);
        assert_eq!(q.current().unwrap().id, "s5");
        assert_eq!(ids(&q)[0], "s6");
    }

    #[test]
    fn play_next_append_remove() {
        let mut q = PlayQueue::with_seed(1);
        q.play(songs(3), 0, "");
        q.play_next(Song { id: "x".into(), ..Default::default() });
        q.append(Song { id: "y".into(), ..Default::default() });
        assert_eq!(ids(&q), ["x", "s1", "s2", "y"]);
        q.remove(0); // the current song
        assert_eq!(q.current().unwrap().id, "x");
        assert_eq!(ids(&q), ["s1", "s2", "y"]);
        let empty = &mut PlayQueue::with_seed(1);
        empty.play(Vec::new(), 3, "");
        assert!(empty.current().is_none() && empty.advance().is_none());
    }
}
