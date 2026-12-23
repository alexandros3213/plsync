//! The demo songs sound the way the catalog says, and start and end as written.

use super::band::{End, Start};
use super::*;

/// A song's samples, left and right together.
fn listen(song: Song) -> Vec<f32> {
    let file = song.tune().wav(song.format());
    if song.format().bits == 24 {
        let part = |b: &[u8]| i32::from_le_bytes([0, b[0], b[1], b[2]]) as f32 / i32::MAX as f32;
        return file[44..].chunks_exact(6).map(|f| part(f) + part(&f[3..])).collect();
    }
    let part = |b: &[u8]| i16::from_le_bytes([b[0], b[1]]) as f32 / i16::MAX as f32;
    file[44..].chunks_exact(4).map(|f| part(f) + part(&f[2..])).collect()
}

fn song(id: &str) -> Song {
    Song::parse(id).unwrap()
}

/// The level of a piece in dB, from `at` seconds on (below 0: from the end).
fn level(song: Song, heard: &[f32], at: f32, seconds: f32) -> f32 {
    let rate = song.format().rate as f32;
    let from = if at < 0.0 { heard.len() - (-at * rate) as usize } else { (at * rate) as usize };
    let piece = &heard[from..heard.len().min(from + (seconds * rate) as usize)];
    10.0 * (piece.iter().map(|v| v * v).sum::<f32>() / piece.len() as f32).max(1e-12).log10()
}

#[test]
fn songs_start_and_end_as_written() {
    let (mut starts, mut ends) = (Vec::new(), Vec::new());
    for id in ["s000", "s002", "s013", "s107", "s200", "s207", "s301", "s305", "s403", "s502", "s604", "s711"] {
        let (s, heard) = (song(id), listen(song(id)));
        let tune = s.tune();
        let db = |at, seconds| level(s, &heard, at, seconds);
        let peak = heard.iter().fold(0f32, |m, v| m.max(v.abs())) / 2.0;
        assert!((0.2..0.8).contains(&peak), "{id}: peaks at {peak}");
        let middle = db(10.0, 3.0);
        match tune.start {
            Start::AtOnce => assert!(db(0.0, 0.3) > middle - 10.0, "{id}: starts at {}", db(0.0, 0.3)),
            Start::Slow => assert!(db(0.0, 0.5) < middle - 20.0, "{id}: starts at {}", db(0.0, 0.5)),
            Start::Calm | Start::RunsOn => assert!(db(0.0, 0.5) > middle - 20.0, "{id}"),
        }
        match tune.end {
            End::Fade => assert!(db(-7.5, 1.0) > middle - 6.0 && db(-1.0, 0.9) < middle - 20.0, "{id}"),
            End::Stop => assert!(db(-0.25, 0.1) > middle - 10.0 && db(-0.004, 0.004) < middle - 15.0, "{id}"),
            End::Ring => assert!(db(-3.5, 0.5) < middle && db(-3.5, 0.5) > -50.0 && db(-0.05, 0.05) < -55.0, "{id}"),
            End::Silence => assert!(db(-2.4, 2.4) < -100.0 && db(-3.2, 0.3) > -40.0, "{id}"),
            End::RunsOn => assert!(db(-0.2, 0.2) > -45.0, "{id}"),
        }
        starts.push(tune.start);
        ends.push(tune.end);
    }
    assert!([Start::AtOnce, Start::Calm, Start::Slow, Start::RunsOn].iter().all(|x| starts.contains(x)));
    assert!([End::Fade, End::Stop, End::Ring, End::Silence, End::RunsOn].iter().all(|x| ends.contains(x)));
}

#[test]
fn gapless_songs_go_on_without_a_seam() {
    for (first, next) in [("s400", "s401"), ("s406", "s407"), ("s513", "s514")] {
        let (a, b) = (listen(song(first)), listen(song(next)));
        let around: Vec<f32> = a[a.len() - 3000..].iter().chain(&b[..3000]).copied().collect();
        let steps: Vec<f32> = around.windows(2).map(|w| (w[1] - w[0]).abs()).collect();
        let biggest = steps.iter().copied().fold(0.0, f32::max);
        // The step from one file into the next is one of many like it, and nothing is silent.
        assert!(steps[2999] < biggest * 0.7, "{first}: {} of {biggest}", steps[2999]);
        assert!(around.chunks(500).all(|c| c.iter().any(|v| v.abs() > 0.01)), "{first}: a hole");
    }
}

#[test]
fn every_tune_is_playable() {
    for s in Song::all() {
        let (id, tune) = (s.id(), s.tune());
        assert!((20.0..30.0).contains(&tune.seconds(s.format())), "{id}: {} s", tune.seconds(s.format()));
        let runs_in = s.t > 0 && Song { t: s.t - 1, ..s }.tune().end == End::RunsOn;
        assert_eq!(tune.start == Start::RunsOn, runs_in, "{id}: both sides of a join");
        assert!(!(s.t == 7 && tune.end == End::RunsOn), "{id}: the last song ends");
        if s.t > 0 && !runs_in {
            let before = Song { t: s.t - 1, ..s }.tune();
            assert!(tune.key != before.key && tune.bpm != before.bpm, "{id}: a key and a tempo of its own");
        }
    }
}

#[test]
fn files_are_what_the_song_says() {
    for (id, rate, bits, kbps) in [("s003", 96_000, 24, 4608), ("s606", 48_000, 16, 1536), ("s110", 44_100, 16, 1411)] {
        let (file, said) = (song_file(id).unwrap(), song(id).json(None));
        let number = |at: usize| u32::from_le_bytes(file[at..at + 4].try_into().unwrap());
        assert_eq!((&file[..4], &file[8..16], &file[36..40]), (&b"RIFF"[..], &b"WAVEfmt "[..], &b"data"[..]));
        assert_eq!((number(24), number(32) >> 16, number(4) as usize), (rate, bits, file.len() - 8));
        assert_eq!(number(40) as usize, file.len() - 44);
        assert_eq!(number(28), rate * bits / 4, "bytes per second");
        let of = |k: &str| said[k].as_u64().unwrap();
        assert_eq!((of("samplingRate"), of("bitDepth"), of("bitRate")), (rate as u64, bits as u64, kbps));
        assert_eq!((of("size"), of("duration")), (file.len() as u64, (number(40) / number(28)) as u64));
        assert_eq!(said["suffix"], "wav");
    }
    assert!(song_file("s999").is_none());
}
