//! Visualizers, plsync's own: a spectrum, an oscilloscope, ribbons, and C-90
//! dancing to the beat. Pixel-art style: everything is made of small squares.

use crate::assets::Assets;
use crate::gfx::{Batch, Rect};
use crate::theme::Theme;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VisMode {
    Spectrum,
    Scope,
    Ribbons,
    Dance,
}

impl VisMode {
    pub const ALL: [VisMode; 4] = [VisMode::Spectrum, VisMode::Scope, VisMode::Ribbons, VisMode::Dance];
    pub fn name(self) -> &'static str {
        match self {
            VisMode::Spectrum => "Spectrum",
            VisMode::Scope => "Scope",
            VisMode::Ribbons => "Ribbons",
            VisMode::Dance => "C-90 dance",
        }
    }
    pub fn about(self) -> &'static str {
        match self {
            VisMode::Spectrum => "48 bands, from the bass up",
            VisMode::Scope => "The wave itself, as it plays",
            VisMode::Ribbons => "Light that moves with the music",
            VisMode::Dance => "C-90 can't stand still",
        }
    }
}

const N: usize = 2048;
pub const BANDS: usize = 48;

pub struct Vis {
    pub bands: [f32; BANDS],
    peaks: [f32; BANDS],
    /// Loudness, 0..1 (smoothed).
    pub energy: f32,
    /// 1 on a beat, falling to 0.
    pub beat: f32,
    bass_avg: f32,
    scope: Vec<f32>,
    re: Vec<f32>,
    im: Vec<f32>,
    window: Vec<f32>,
}

impl Vis {
    pub fn new() -> Vis {
        let window = (0..N).map(|i| 0.5 - 0.5 * (2.0 * std::f32::consts::PI * i as f32 / (N - 1) as f32).cos()).collect();
        Vis {
            bands: [0.0; BANDS],
            peaks: [0.0; BANDS],
            energy: 0.0,
            beat: 0.0,
            bass_avg: 0.0,
            scope: Vec::new(),
            re: vec![0.0; N],
            im: vec![0.0; N],
            window,
        }
    }

    /// Feed the latest samples (mono). `dt`: seconds since the last call.
    pub fn update(&mut self, samples: &[f32], rate: u32, dt: f32, playing: bool) {
        let dt = dt.clamp(0.0, 0.1);
        if !playing || samples.len() < N {
            for b in self.bands.iter_mut() {
                *b *= (1.0 - dt * 4.0).max(0.0);
            }
            for p in self.peaks.iter_mut() {
                *p = (*p - dt * 0.5).max(0.0);
            }
            self.energy *= (1.0 - dt * 3.0).max(0.0);
            self.beat = (self.beat - dt * 3.0).max(0.0);
            self.scope.clear();
            return;
        }
        let tail = &samples[samples.len() - N..];
        self.scope.clear();
        self.scope.extend_from_slice(&tail[N - 1024..]);
        for ((re, im), (s, w)) in self.re.iter_mut().zip(self.im.iter_mut()).zip(tail.iter().zip(&self.window)) {
            *re = s * w;
            *im = 0.0;
        }
        fft(&mut self.re, &mut self.im);
        let rms = (tail[N - 1024..].iter().map(|s| s * s).sum::<f32>() / 1024.0).sqrt();
        self.energy += ((rms * 3.0).min(1.0) - self.energy) * (dt * 8.0).min(1.0);
        let bin_hz = rate as f32 / N as f32;
        let (lo, hi) = (40.0f32, 16_000.0f32.min(rate as f32 / 2.0 - bin_hz));
        let mut bass = 0.0;
        for b in 0..BANDS {
            let f0 = lo * (hi / lo).powf(b as f32 / BANDS as f32);
            let f1 = lo * (hi / lo).powf((b + 1) as f32 / BANDS as f32);
            let (i0, i1) = ((f0 / bin_hz) as usize, ((f1 / bin_hz) as usize).max((f0 / bin_hz) as usize + 1));
            let mut m = 0.0f32;
            for i in i0..i1.min(N / 2) {
                m = m.max((self.re[i] * self.re[i] + self.im[i] * self.im[i]).sqrt());
            }
            let db = 20.0 * (m / (N as f32 / 4.0) + 1e-9).log10();
            // tilt: higher bands get a little lift, as ears hear them
            let v = ((db + 72.0 + b as f32 * 0.25) / 62.0).clamp(0.0, 1.0);
            let cur = self.bands[b];
            self.bands[b] = if v > cur { cur + (v - cur) * (dt * 30.0).min(1.0) } else { cur + (v - cur) * (dt * 6.0).min(1.0) };
            self.peaks[b] = if self.bands[b] > self.peaks[b] { self.bands[b] } else { (self.peaks[b] - dt * 0.35).max(0.0) };
            if b < 6 {
                bass += self.bands[b];
            }
        }
        bass /= 6.0;
        if bass > self.bass_avg * 1.25 + 0.05 && self.beat < 0.3 {
            self.beat = 1.0;
        }
        self.bass_avg += (bass - self.bass_avg) * (dt * 2.0).min(1.0);
        self.beat = (self.beat - dt * 3.5).max(0.0);
    }

    #[allow(clippy::too_many_arguments)]
    pub fn draw(&self, mode: VisMode, b: &mut Batch, r: Rect, th: &Theme, assets: &Assets, t: f32, s: f32) {
        match mode {
            VisMode::Spectrum => self.spectrum(b, r, th, s, 1.0),
            VisMode::Scope => self.scope(b, r, th, s),
            VisMode::Ribbons => self.ribbons(b, r, th, t, s),
            VisMode::Dance => {
                self.spectrum(b, r, th, s, 0.35);
                let size = (r.h * 0.42).min(r.w * 0.4) * (1.0 + self.beat * 0.08);
                let size = (size / 48.0).floor().max(1.0) * 48.0; // whole pixels
                let hop = self.beat * size * 0.12;
                let x = r.x + (r.w - size) / 2.0 + (t * 1.7).sin() * size * 0.15 * self.energy;
                let y = r.y + r.h * 0.48 - size / 2.0 - hop;
                let tag = if self.energy > 0.45 { "success" } else if self.energy > 0.15 { "talk" } else { "idle" };
                assets.mascot(b, tag, t * (0.6 + self.energy * 1.6), Rect::new(x, y, size, size), (t * 0.5).sin() > 0.0);
                // the floor lights up on the beat
                let px = (4.0 * s).max(2.0);
                let cols = (r.w / (px * 3.0)) as usize;
                for i in 0..cols {
                    let on = ((i as f32 * 0.37 + t * 2.0).sin() * 0.5 + 0.5) * self.beat;
                    if on > 0.2 {
                        b.rect(Rect::new(r.x + i as f32 * px * 3.0, y + size + px * 2.0, px * 2.0, px), th.primary.alpha(on));
                    }
                }
            }
        }
    }

    fn spectrum(&self, b: &mut Batch, r: Rect, th: &Theme, s: f32, alpha: f32) {
        let gap = (3.0 * s).max(1.0);
        let w = ((r.w - gap * (BANDS as f32 - 1.0)) / BANDS as f32).floor().max(1.0);
        let total = w * BANDS as f32 + gap * (BANDS as f32 - 1.0);
        let x0 = r.x + (r.w - total) / 2.0;
        let floor = r.y + r.h * 0.78;
        let px = (w / 2.0).clamp(2.0, 8.0 * s).floor().max(2.0); // block height: pixel steps
        for i in 0..BANDS {
            let x = x0 + i as f32 * (w + gap);
            let hgt = (self.bands[i] * r.h * 0.7 / px).floor() * px;
            let c = th.muted.mix(th.primary, self.bands[i] * 1.2).alpha(alpha);
            let mut y = floor - px;
            while y > floor - hgt {
                b.rect(Rect::new(x, y, w, px - 1.0), c);
                y -= px;
            }
            let pk = floor - (self.peaks[i] * r.h * 0.7 / px).floor() * px - px;
            b.rect(Rect::new(x, pk, w, (px / 2.0).max(1.0)), th.fg.alpha(0.8 * alpha));
            // reflection
            b.rect(Rect::new(x, floor + px * 0.5, w, (hgt * 0.25).max(0.0)), c.alpha(0.18 * alpha));
        }
    }

    fn scope(&self, b: &mut Batch, r: Rect, th: &Theme, s: f32) {
        let mid = r.y + r.h * 0.5;
        let px = (3.0 * s).max(2.0);
        b.rect(Rect::new(r.x, mid, r.w, 1.0), th.border);
        if self.scope.is_empty() {
            return;
        }
        let n = self.scope.len();
        let step = (px * 0.8).max(1.0);
        let mut x = r.x;
        let mut prev: Option<f32> = None;
        while x < r.right() {
            let i = (((x - r.x) / r.w) * n as f32) as usize;
            let v = self.scope[i.min(n - 1)];
            let y = mid - v * r.h * 0.42;
            // fill vertical gaps so steep edges stay connected
            let (a, z) = match prev {
                Some(p) => (p.min(y), p.max(y)),
                None => (y, y),
            };
            let c = th.primary.mix(th.fg, v.abs());
            b.rect(Rect::new(x.floor(), (a - px / 2.0).floor(), px, (z - a + px).max(px)), c);
            // a soft glow under the line
            b.rect(Rect::new(x.floor(), (y - px * 2.0).floor(), px, px * 4.0), th.primary.alpha(0.08));
            prev = Some(y);
            x += step;
        }
    }

    fn ribbons(&self, b: &mut Batch, r: Rect, th: &Theme, t: f32, s: f32) {
        let px = (3.0 * s).max(2.0);
        let cols = (r.w / px) as usize;
        for k in 0..4 {
            let kf = k as f32;
            let band_lo = &self.bands[k * 10..k * 10 + 8];
            let amp = band_lo.iter().sum::<f32>() / 8.0;
            let c = th.primary.mix(th.fg, kf / 4.0);
            for i in 0..cols {
                let x = r.x + i as f32 * px;
                let u = i as f32 / cols as f32;
                let y = r.y
                    + r.h * (0.5 + (kf - 1.5) * 0.06)
                    + (u * 6.0 + t * (0.6 + kf * 0.2) + kf * 1.3).sin() * r.h * (0.05 + amp * 0.25)
                    + (u * 17.0 - t * 1.1 + kf).sin() * r.h * 0.02 * (1.0 + self.beat);
                let a = 0.35 + 0.6 * amp;
                b.rect(Rect::new(x, y.floor(), px, px), c.alpha(a));
                b.rect(Rect::new(x, (y + px * 2.0).floor(), px, px), c.alpha(a * 0.25));
            }
        }
    }
}

/// In-place radix-2 FFT (N a power of two).
fn fft(re: &mut [f32], im: &mut [f32]) {
    let n = re.len();
    let mut j = 0;
    for i in 1..n {
        let mut bit = n >> 1;
        while j & bit != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j |= bit;
        if i < j {
            re.swap(i, j);
            im.swap(i, j);
        }
    }
    let mut len = 2;
    while len <= n {
        let ang = -2.0 * std::f32::consts::PI / len as f32;
        let (wr, wi) = (ang.cos(), ang.sin());
        for start in (0..n).step_by(len) {
            let (mut cr, mut ci) = (1.0f32, 0.0f32);
            for k in 0..len / 2 {
                let (a, bb) = (start + k, start + k + len / 2);
                let (xr, xi) = (re[bb] * cr - im[bb] * ci, re[bb] * ci + im[bb] * cr);
                re[bb] = re[a] - xr;
                im[bb] = im[a] - xi;
                re[a] += xr;
                im[a] += xi;
                let ncr = cr * wr - ci * wi;
                ci = cr * wi + ci * wr;
                cr = ncr;
            }
        }
        len <<= 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fft_finds_a_tone() {
        let mut re: Vec<f32> = (0..N).map(|i| (2.0 * std::f32::consts::PI * 64.0 * i as f32 / N as f32).sin()).collect();
        let mut im = vec![0.0; N];
        fft(&mut re, &mut im);
        let mag: Vec<f32> = (0..N / 2).map(|i| (re[i] * re[i] + im[i] * im[i]).sqrt()).collect();
        let peak = mag.iter().enumerate().max_by(|a, b| a.1.total_cmp(b.1)).unwrap().0;
        assert_eq!(peak, 64);
    }

    #[test]
    fn bands_rise_with_sound_and_fall_in_silence() {
        let mut v = Vis::new();
        let tone: Vec<f32> = (0..N).map(|i| (2.0 * std::f32::consts::PI * 440.0 * i as f32 / 44_100.0).sin() * 0.5).collect();
        for _ in 0..30 {
            v.update(&tone, 44_100, 1.0 / 60.0, true);
        }
        let max = v.bands.iter().cloned().fold(0.0, f32::max);
        assert!(max > 0.5 && v.energy > 0.3, "{max} {}", v.energy);
        for _ in 0..120 {
            v.update(&[], 44_100, 1.0 / 60.0, false);
        }
        assert!(v.bands.iter().all(|b| *b < 0.05));
    }
}
