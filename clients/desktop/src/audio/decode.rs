//! One song, decoded by symphonia into interleaved f32 samples.

use symphonia::core::audio::SampleBuffer;
use symphonia::core::codecs::{Decoder, DecoderOptions, CODEC_TYPE_NULL};
use symphonia::core::errors::Error as SymError;
use symphonia::core::formats::{FormatOptions, FormatReader, SeekMode, SeekTo};
use symphonia::core::io::{MediaSource, MediaSourceStream};
use symphonia::core::meta::MetadataOptions;
use symphonia::core::probe::Hint;
use symphonia::core::units::Time;

pub struct TrackDecoder {
    format: Box<dyn FormatReader>,
    decoder: Box<dyn Decoder>,
    track_id: u32,
    pub rate: u32,
    pub channels: u16,
    pub duration_s: f64,
    pub label: String,
    /// Position of the next sample to come out, in frames.
    pub frame: u64,
    gain: f32,
    sbuf: Option<SampleBuffer<f32>>,
}

impl TrackDecoder {
    pub fn open(source: Box<dyn MediaSource>, ext: Option<&str>, gain: f32) -> Result<TrackDecoder, String> {
        let mss = MediaSourceStream::new(source, Default::default());
        let mut hint = Hint::new();
        if let Some(e) = ext {
            hint.with_extension(e);
        }
        let probed = symphonia::default::get_probe()
            .format(&hint, mss, &FormatOptions { enable_gapless: true, ..Default::default() }, &MetadataOptions::default())
            .map_err(|e| format!("can't read this file ({e})"))?;
        let format = probed.format;
        let track = format
            .tracks()
            .iter()
            .find(|t| t.codec_params.codec != CODEC_TYPE_NULL)
            .ok_or("no audio in this file")?;
        let p = &track.codec_params;
        let rate = p.sample_rate.ok_or("unknown sample rate")?;
        let channels = p.channels.map(|c| c.count() as u16).unwrap_or(2).max(1);
        let duration_s = match (p.n_frames, p.time_base) {
            (Some(n), Some(tb)) => {
                let t = tb.calc_time(n);
                t.seconds as f64 + t.frac
            }
            (Some(n), None) => n as f64 / rate as f64,
            _ => 0.0,
        };
        let codec = symphonia::default::get_codecs().get_codec(p.codec).map(|c| c.short_name).unwrap_or("?");
        let bits = p.bits_per_sample.map(|b| format!(" {b}/{}", khz(rate))).unwrap_or_else(|| format!(" {}", khz(rate)));
        let codec = if codec.starts_with("pcm") { "wav" } else { codec };
        let label = format!("{}{}", codec.to_uppercase(), bits);
        let decoder = symphonia::default::get_codecs()
            .make(p, &DecoderOptions::default())
            .map_err(|e| format!("can't decode this file ({e})"))?;
        let track_id = track.id;
        Ok(TrackDecoder { format, decoder, track_id, rate, channels, duration_s, label, frame: 0, gain, sbuf: None })
    }

    /// The next block of samples; None at the end of the song.
    pub fn next(&mut self) -> Result<Option<Vec<f32>>, String> {
        loop {
            let packet = match self.format.next_packet() {
                Ok(p) => p,
                Err(SymError::IoError(e)) if e.kind() == std::io::ErrorKind::UnexpectedEof => return Ok(None),
                Err(SymError::ResetRequired) => {
                    self.decoder.reset();
                    continue;
                }
                Err(e) => return Err(format!("reading the file: {e}")),
            };
            if packet.track_id() != self.track_id {
                continue;
            }
            match self.decoder.decode(&packet) {
                Ok(buf) => {
                    let spec = *buf.spec();
                    let frames = buf.frames();
                    if frames == 0 {
                        continue;
                    }
                    let need = buf.capacity() as u64;
                    if self.sbuf.as_ref().map(|s| s.capacity() < need as usize * spec.channels.count()).unwrap_or(true) {
                        self.sbuf = Some(SampleBuffer::new(need, spec));
                    }
                    let sb = self.sbuf.as_mut().unwrap();
                    sb.copy_interleaved_ref(buf);
                    let mut out = sb.samples().to_vec();
                    // a file whose channel count changed mid-way: keep ours
                    let ch = spec.channels.count() as u16;
                    if ch != self.channels {
                        out = remap(&out, ch, self.channels);
                    }
                    if (self.gain - 1.0).abs() > 1e-6 {
                        for s in out.iter_mut() {
                            *s *= self.gain;
                        }
                    }
                    self.frame += frames as u64;
                    return Ok(Some(out));
                }
                Err(SymError::DecodeError(e)) => {
                    log::debug!("skipping a damaged packet: {e}");
                    continue;
                }
                Err(SymError::IoError(e)) if e.kind() == std::io::ErrorKind::UnexpectedEof => return Ok(None),
                Err(e) => return Err(format!("decoding: {e}")),
            }
        }
    }

    pub fn seek(&mut self, secs: f64) -> Result<(), String> {
        let secs = secs.clamp(0.0, (self.duration_s - 0.25).max(0.0));
        let to = SeekTo::Time { time: Time::new(secs.trunc() as u64, secs.fract()), track_id: Some(self.track_id) };
        let r = self.format.seek(SeekMode::Accurate, to).map_err(|e| format!("seek: {e}"))?;
        self.decoder.reset();
        self.frame = r.actual_ts; // in the track's time base, frames for PCM-like codecs
        if let Some(tb) = self.format.tracks().iter().find(|t| t.id == self.track_id).and_then(|t| t.codec_params.time_base) {
            let t = tb.calc_time(r.actual_ts);
            self.frame = ((t.seconds as f64 + t.frac) * self.rate as f64) as u64;
        }
        Ok(())
    }
}

fn remap(input: &[f32], from: u16, to: u16) -> Vec<f32> {
    let (from, to) = (from as usize, to as usize);
    let frames = input.len() / from.max(1);
    let mut out = Vec::with_capacity(frames * to);
    for f in input.chunks_exact(from) {
        for c in 0..to {
            out.push(if from == 1 { f[0] } else { f[c.min(from - 1)] });
        }
    }
    out
}

pub fn khz(rate: u32) -> String {
    if rate % 1000 == 0 {
        format!("{}", rate / 1000)
    } else {
        format!("{:.1}", rate as f32 / 1000.0)
    }
}

/// ReplayGain as a factor, never pushing the peak over full scale.
pub fn gain_factor(db: Option<f32>, peak: Option<f32>) -> f32 {
    let Some(db) = db else { return 1.0 };
    let g = 10f32.powf(db / 20.0);
    match peak {
        Some(p) if p > 0.0 => g.min(1.0 / p),
        _ => g,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decodes_the_demo_songs() {
        // The demo library's three formats: CD, 48 kHz, and 24 bits at 96 kHz.
        for (id, rate, bytes) in [("s100", 44_100, 2), ("s600", 48_000, 2), ("s000", 96_000, 3)] {
            let wav = plsync_core::demo::song_file(id).unwrap();
            let samples = (wav.len() - 44) / bytes;
            let mut d = TrackDecoder::open(Box::new(std::io::Cursor::new(wav)), Some("wav"), 1.0).unwrap();
            assert_eq!((d.rate, d.channels), (rate, 2), "{id}");
            assert!((d.duration_s - samples as f64 / f64::from(rate * 2)).abs() < 0.1, "{id}: {}", d.duration_s);
            let mut n = 0;
            while let Some(s) = d.next().unwrap() {
                n += s.len();
            }
            assert_eq!(n, samples, "{id}");
            d.seek(10.0).unwrap();
            assert!((d.frame as f64 / f64::from(rate) - 10.0).abs() < 0.1, "{id}");
        }
    }

    #[test]
    fn gain() {
        assert_eq!(gain_factor(None, None), 1.0);
        assert!((gain_factor(Some(-6.0), None) - 0.501).abs() < 0.01);
        assert!((gain_factor(Some(6.0), Some(0.9)) - 1.0 / 0.9).abs() < 1e-4);
        assert_eq!(remap(&[0.5], 1, 2), vec![0.5, 0.5]);
    }
}
