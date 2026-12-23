//! The instruments of the demo songs: held chords, a plucked melody, bass and
//! drums, all made of a few waves. There are no recordings.
//!
//! The inner loops are written out by hand. Without optimisation iterators take
//! ten times as long, and tests and debug builds play these songs too.

use super::wav::Frame;

/// Samples in a wave, and the bits of a phase below its index in the wave.
const WAVE: usize = 4096;
const FINE: u32 = 20;

/// How loud each tone of a wave is, from the lowest up.
pub type Tones = &'static [f32];

/// How an artist sounds.
pub struct Sound {
    pub pad: Tones,
    pub pad_level: f32,
    /// The melody's body, and the bright part that is gone sooner.
    pub body: Tones,
    pub bright: Tones,
    /// Seconds until a note is half as loud.
    pub half: f32,
    pub melody_level: f32,
    pub bass_level: f32,
    pub drum_level: f32,
    /// The steps of a bar with a bass note, kick, snare and hi-hat: the first step
    /// is the lowest bit, a beat has two.
    pub bass: u8,
    pub kick: u8,
    pub snare: u8,
    pub hat: u8,
    /// How much later every second step comes, as a part of a step.
    pub swing: f32,
}

/// A MIDI note's frequency.
pub fn hz(midi: i32) -> f32 {
    440.0 * 2f32.powf((midi - 69) as f32 / 12.0)
}

/// One period of these tones together.
pub fn wave(tones: &[f32]) -> Vec<f32> {
    let circle: Vec<f32> = (0..WAVE).map(|i| (std::f32::consts::TAU * i as f32 / WAVE as f32).sin()).collect();
    let mut wave = vec![0.0; WAVE];
    let (circle, out) = (&circle[..], &mut wave[..]);
    for (t, level) in tones.iter().enumerate() {
        let mut i = 0;
        while i < WAVE {
            out[i] += circle[((t + 1) * i) & (WAVE - 1)] * level;
            i += 1;
        }
    }
    wave
}

/// How far a tone moves on in its wave, per frame.
fn pace(hz: f32, rate: u32) -> u64 {
    (hz as f64 / rate as f64 * (WAVE << FINE) as f64) as u64
}

/// A struck note, half as loud after `half` seconds, gone after four times that.
pub fn note(hz: f32, body: &[f32], bright: &[f32], half: f32, rate: u32) -> Vec<f32> {
    let n = (half * 4.0 * rate as f32) as usize;
    let mut note = vec![0.0; n];
    let (out, pace) = (&mut note[..], pace(hz, rate));
    let fall = 0.5f32.powf(1.0 / (half * rate as f32));
    let (soft, end) = (rate as usize / 300, n - n / 8);
    let (mut phase, mut level) = (0u64, 1.0f32);
    let mut i = 0;
    while i < n {
        let p = (phase >> FINE) as usize & (WAVE - 1);
        let mut v = (body[p] + bright[p] * level * level) * level;
        if i < soft {
            v *= i as f32 / soft as f32;
        } else if i > end {
            v *= (n - i) as f32 / (n - end) as f32;
        }
        out[i] = v;
        phase += pace;
        level *= fall;
        i += 1;
    }
    note
}

/// A drum: a tone that drops from `high` to `low` Hz, and noise.
pub fn drum(high: f32, low: f32, tone: f32, noise: f32, seconds: f32, rate: u32) -> Vec<f32> {
    let n = (seconds * rate as f32) as usize;
    let (mut drum, sine) = (vec![0.0; n], wave(&[1.0]));
    let (out, sine) = (&mut drum[..], &sine[..]);
    let (mut step, low) = (pace(high, rate) as f32, pace(low, rate) as f32);
    let fall = 0.001f32.powf(1.0 / n as f32);
    let (mut phase, mut level, mut dice, mut last) = (0u64, 1.0f32, 77u64, 0.0f32);
    let mut i = 0;
    while i < n {
        dice = dice * 48_271 % 2_147_483_647;
        let hiss = dice as f32 / 1_073_741_824.0 - 1.0;
        out[i] = (sine[(phase >> FINE) as usize & (WAVE - 1)] * tone + (hiss - last) * noise) * level;
        last = hiss;
        phase += step as u64;
        step += (low - step) * 0.0012;
        level *= fall;
        i += 1;
    }
    drum
}

/// Half a second of a held chord, wide in stereo. Its tones are made even numbers
/// of Hz, so it goes round and round without a seam.
pub fn pad(tones: impl Iterator<Item = f32>, wave: &[f32], level: f32, rate: u32) -> Vec<Frame> {
    let n = rate as usize / 2;
    let mut pad = vec![[0.0; 2]; n];
    let out = &mut pad[..];
    for (k, hz) in tones.enumerate() {
        let even = (hz / 2.0).round() * 2.0;
        let (middle, apart) = (pace(even, rate), pace(even + 2.0, rate));
        let turn = if k % 2 == 0 { 0.7 } else { -0.7 } * level;
        let (mut a, mut b) = (0u64, 0u64);
        let mut i = 0;
        while i < n {
            let o = &mut out[i];
            o[0] += wave[(a >> FINE) as usize & (WAVE - 1)] * level;
            o[1] += wave[(b >> FINE) as usize & (WAVE - 1)] * turn;
            a += middle;
            b += apart;
            i += 1;
        }
    }
    pad
}

/// Add a note or a drum at `at`, as far as there is room. `turn`: to the left, or
/// to the right below 0.
pub fn add(out: &mut [Frame], at: usize, piece: &[f32], level: f32, turn: f32) {
    let n = piece.len().min(out.len().saturating_sub(at));
    if n == 0 {
        return;
    }
    let (out, side) = (&mut out[at..at + n], level * turn);
    let mut i = 0;
    while i < n {
        let (v, o) = (piece[i], &mut out[i]);
        o[0] += v * level;
        o[1] += v * side;
        i += 1;
    }
}

/// Add a held chord, its level going from one value to another. `at`: how long it
/// has been held before.
pub fn add_pad(out: &mut [Frame], pad: &[Frame], at: usize, from: f32, to: f32) {
    let (n, step) = (out.len(), (to - from) / out.len().max(1) as f32);
    let (mut p, mut level) = (at % pad.len(), from);
    let mut i = 0;
    while i < n {
        let ([m, s], o) = (pad[p], &mut out[i]);
        o[0] += m * level;
        o[1] += s * level;
        level += step;
        p += 1;
        if p == pad.len() {
            p = 0;
        }
        i += 1;
    }
}

/// Change the level of everything, in a straight line.
pub fn ramp(out: &mut [Frame], from: f32, to: f32) {
    let (n, step) = (out.len(), (to - from) / out.len().max(1) as f32);
    let mut level = from;
    let mut i = 0;
    while i < n {
        let o = &mut out[i];
        o[0] *= level;
        o[1] *= level;
        level += step;
        i += 1;
    }
}
