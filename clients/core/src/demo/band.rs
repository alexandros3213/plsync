//! Plays a whole demo song: the bars one after the other, a start and an end.

use std::collections::HashMap;

use super::synth::{add, add_pad, drum, hz, note, pad, ramp, wave, Sound};
use super::wav::{Format, Frame};

/// Notes below this one are the bass's.
const BASS_TOP: i32 = 50;
/// The melody of a bar that two songs share.
const SHARED: Steps = &[0, 1, 2, 3, 4, 3, 2, 1];

/// A chord: semitones above the key, the root first.
pub type Chord = &'static [i32];
/// The melody of a bar, two notes per beat: which tone of the chord, counted from
/// the lowest and on into the next octaves. -1 is a rest.
pub type Steps = &'static [i32];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Start {
    /// The whole band on the first beat.
    AtOnce,
    /// Two bars without bass and drums.
    Calm,
    /// Eight seconds that swell from nothing, then the band.
    Slow,
    /// Within a bar: the song before runs on into this one.
    RunsOn,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum End {
    /// Seven seconds of fade-out.
    Fade,
    /// A last hit on the beat, and the file is over.
    Stop,
    /// The last chord rings out for five seconds.
    Ring,
    /// A short last chord, then two and a half seconds of nothing.
    Silence,
    /// Within a bar: it runs on into the next song. Both play that bar the same
    /// way, this one up to the cut and the next one from there.
    RunsOn,
}

pub struct Tune {
    pub sound: &'static Sound,
    /// The key, as a MIDI note (48 to 59, C to B).
    pub key: i32,
    pub bpm: f32,
    /// Whole bars, without what `start` and `end` add.
    pub bars: usize,
    /// One chord per bar, over and over.
    pub chords: &'static [Chord],
    /// The chord it ends on, or runs on with.
    pub home: Chord,
    pub steps: Steps,
    pub start: Start,
    pub end: End,
}

impl Tune {
    fn bar(&self, rate: u32) -> usize {
        (30.0 / self.bpm * rate as f32) as usize * self.steps.len()
    }

    /// Where a shared bar is cut: while a note rings, so a gap would be heard.
    fn cut(&self, rate: u32) -> usize {
        self.bar(rate) / 16 * 11
    }

    /// What comes before the first whole bar.
    fn head(&self, rate: u32) -> usize {
        if self.start == Start::RunsOn {
            self.bar(rate) - self.cut(rate)
        } else {
            0
        }
    }

    /// What comes after the last one.
    fn tail(&self, rate: u32) -> usize {
        let seconds = match self.end {
            End::Fade => 0.0,
            End::Stop => 0.15,
            End::Ring => 5.0,
            End::Silence => 3.5,
            End::RunsOn => return self.cut(rate),
        };
        (seconds * rate as f32) as usize
    }

    fn frames(&self, rate: u32) -> usize {
        self.head(rate) + self.bars * self.bar(rate) + self.tail(rate)
    }

    pub fn seconds(&self, f: Format) -> f64 {
        self.frames(f.played()) as f64 / f.played() as f64
    }

    /// The size of its file.
    pub fn bytes(&self, f: Format) -> usize {
        f.bytes(self.frames(f.played()))
    }

    /// When a bar begins, in milliseconds. Bar 0 is the first whole one.
    pub fn bar_ms(&self, f: Format, bar: f32) -> u64 {
        let rate = f.played();
        ((self.head(rate) as f32 + bar * self.bar(rate) as f32) * 1000.0 / rate as f32) as u64
    }

    pub fn wav(&self, f: Format) -> Vec<u8> {
        f.file(&Band::new(self, f.played()).song())
    }
}

struct Bar {
    chord: Chord,
    steps: Steps,
    /// With bass and drums.
    band: bool,
}

/// The players. What they played once they remember.
struct Band<'a> {
    tune: &'a Tune,
    rate: u32,
    body: Vec<f32>,
    bright: Vec<f32>,
    low: Vec<f32>,
    kick: Vec<f32>,
    snare: Vec<f32>,
    hat: Vec<f32>,
    notes: HashMap<i32, Vec<f32>>,
    pads: HashMap<Chord, Vec<Frame>>,
}

impl<'a> Band<'a> {
    fn new(tune: &'a Tune, rate: u32) -> Self {
        Band {
            tune,
            rate,
            body: wave(tune.sound.body),
            bright: wave(tune.sound.bright),
            low: wave(&[1.0, 0.45, 0.2, 0.08]),
            kick: drum(150.0, 46.0, 1.0, 0.02, 0.28, rate),
            snare: drum(210.0, 160.0, 0.35, 0.3, 0.2, rate),
            hat: drum(0.0, 0.0, 0.0, 0.25, 0.06, rate),
            notes: HashMap::new(),
            pads: HashMap::new(),
        }
    }

    fn frames(&self, seconds: f32) -> usize {
        (seconds * self.rate as f32) as usize
    }

    /// The note this far above the key, within the octave that starts at `low`.
    fn within(&self, low: i32, tone: i32) -> i32 {
        low + (self.tune.key + tone - low).rem_euclid(12)
    }

    fn melody_note(&self, chord: Chord, step: i32) -> i32 {
        let mut tones: Vec<i32> = chord.iter().map(|&c| self.within(64, c)).collect();
        tones.sort_unstable();
        let n = tones.len() as i32;
        tones[(step % n) as usize] + 12 * (step / n)
    }

    fn play_note(&mut self, out: &mut [Frame], at: usize, midi: i32, level: f32, turn: f32) {
        let (body, half) = if midi < BASS_TOP { (&self.low, 0.18) } else { (&self.body, self.tune.sound.half) };
        let note = self.notes.entry(midi).or_insert_with(|| note(hz(midi), body, &self.bright, half, self.rate));
        add(out, at, note, level, turn);
    }

    fn pad(&mut self, chord: Chord) -> &[Frame] {
        if !self.pads.contains_key(chord) {
            let (sound, tones) = (self.tune.sound, chord.iter().map(|&c| hz(self.within(54, c))));
            let pad = pad(tones, &wave(sound.pad), sound.pad_level, self.rate);
            self.pads.insert(chord, pad);
        }
        &self.pads[chord]
    }

    /// Hold a chord for `n` frames. It comes and goes softly, over its neighbours.
    fn hold(&mut self, out: &mut [Frame], chord: Chord, n: usize) {
        let edge = self.frames(0.05);
        let pad = self.pad(chord);
        add_pad(&mut out[..edge], pad, 0, 0.0, 1.0);
        let mut at = edge;
        while at < n {
            let p = at % pad.len();
            let more = (pad.len() - p).min(n - at);
            out[at..at + more].copy_from_slice(&pad[p..p + more]);
            at += more;
        }
        let end = out.len().min(n + edge);
        add_pad(&mut out[n..end], pad, n, 1.0, 0.0);
    }

    /// Bars in a row, and `room` for them to ring on. Without room all is quiet at the end.
    fn play(&mut self, bars: &[Bar], room: usize) -> Vec<Frame> {
        let bar = self.tune.bar(self.rate);
        let mut out = vec![[0.0; 2]; bars.len() * bar + room];
        let mut b = 0;
        while b < bars.len() {
            let same = bars[b..].iter().take_while(|x| x.chord == bars[b].chord).count();
            self.hold(&mut out[b * bar..], bars[b].chord, same * bar);
            b += same;
        }
        for (b, one) in bars.iter().enumerate() {
            self.play_bar(&mut out[b * bar..], one, b % 2 == 1);
        }
        if room == 0 {
            let quiet = out.len() - self.frames(0.05);
            ramp(&mut out[quiet..], 1.0, 0.0);
        }
        out
    }

    fn play_bar(&mut self, out: &mut [Frame], bar: &Bar, second: bool) {
        let s = self.tune.sound;
        let step = self.tune.bar(self.rate) / self.tune.steps.len();
        for (i, &tone) in bar.steps.iter().enumerate() {
            let at = i * step + if i % 2 == 1 { (s.swing * step as f32) as usize } else { 0 };
            let plays = |steps: u8| bar.band && steps >> i & 1 == 1;
            if plays(s.bass) {
                // The root; every second bar ends on the fifth.
                let tone = if second && i > 4 { bar.chord[2] } else { bar.chord[0] };
                self.play_note(out, at, self.within(33, tone), s.bass_level, 0.0);
            }
            if plays(s.kick) {
                add(out, at, &self.kick, s.drum_level, 0.0);
            }
            if plays(s.snare) {
                add(out, at, &self.snare, s.drum_level * 0.6, 0.1);
            }
            if plays(s.hat) {
                add(out, at, &self.hat, s.drum_level * if i % 2 == 0 { 0.25 } else { 0.4 }, -0.4);
            }
            if tone >= 0 {
                let midi = self.melody_note(bar.chord, tone);
                if i % 2 == 0 {
                    self.play_note(out, at, midi, s.melody_level, 0.35);
                    self.play_note(out, at + 3 * step, midi, s.melody_level * 0.25, -1.0);
                // an echo
                } else {
                    self.play_note(out, at, midi, s.melody_level * 0.8, -0.35);
                }
            }
        }
    }

    /// The last chord fills `out`: its tones at once, or `apart` from each other.
    fn last_chord(&mut self, out: &mut [Frame], apart: usize) {
        let (s, home, half) = (self.tune.sound, self.tune.home, out.len() / 2);
        let pad = self.pad(home);
        add_pad(&mut out[..half], pad, 0, 1.0, 0.25);
        add_pad(&mut out[half..], pad, half, 0.25, 0.0);
        for k in 0..4 {
            let midi = self.melody_note(home, k);
            let turn = if k % 2 == 0 { 0.4 } else { -0.4 };
            self.play_note(out, k as usize * apart, midi, s.melody_level * 0.5, turn);
        }
        self.play_note(out, 0, self.within(33, home[0]), s.bass_level * 0.8, 0.0);
        if s.kick > 0 {
            add(out, 0, &self.kick, s.drum_level * 0.8, 0.0);
        }
        let quiet = out.len().saturating_sub(self.frames(0.1));
        ramp(&mut out[quiet..], 1.0, 0.0);
    }

    fn song(&mut self) -> Vec<Frame> {
        let t = self.tune;
        let bar = t.bar(self.rate);
        let calm = match t.start {
            Start::Calm => 2,
            Start::Slow => (self.frames(8.0) + bar / 2) / bar,
            Start::AtOnce | Start::RunsOn => 0,
        };
        let bars: Vec<Bar> =
            (0..t.bars).map(|b| Bar { chord: t.chords[b % t.chords.len()], steps: t.steps, band: b >= calm }).collect();
        let room = if t.end == End::RunsOn { 0 } else { t.tail(self.rate) };
        let mut song = self.play(&bars, room);
        if t.start == Start::Slow {
            ramp(&mut song[..calm * bar], 0.0, 1.0);
        }
        let end = &mut song[bars.len() * bar..];
        match t.end {
            End::Stop => self.last_chord(end, 0),
            End::Ring => self.last_chord(end, self.frames(0.045)),
            End::Silence => {
                let (sound, silence) = end.split_at_mut(self.frames(1.0));
                self.last_chord(sound, 0);
                silence.fill([0.0; 2]);
            }
            End::Fade => {
                let from = song.len() - self.frames(7.0);
                ramp(&mut song[from..], 1.0, 0.0);
                ramp(&mut song[from..], 1.0, 0.0); // slower towards the end
            }
            End::RunsOn => {}
        }
        if t.start != Start::RunsOn && t.end != End::RunsOn {
            return song;
        }
        let shared = self.play(&[Bar { chord: t.home, steps: SHARED, band: false }], 0);
        let cut = t.cut(self.rate);
        let mut whole = if t.start == Start::RunsOn { shared[cut..].to_vec() } else { Vec::new() };
        whole.extend_from_slice(&song);
        if t.end == End::RunsOn {
            whole.extend_from_slice(&shared[..cut]);
        }
        whole
    }
}
