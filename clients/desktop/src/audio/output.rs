//! The sound card, through WASAPI.
//!
//! * Shared: float samples at the song's rate; Windows converts and mixes.
//! * Exclusive: the device is ours alone, in the song's own rate and bit depth
//!   when it takes them (bit-perfect at 100% volume). If it refuses, plsync
//!   plays shared and says why.

use std::collections::VecDeque;

use wasapi::{DeviceEnumerator, Direction, SampleType, StreamMode, WaveFormat};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Sample {
    F32,
    I32of24, // 24 valid bits in 32
    I24,
    I16,
}

impl Sample {
    fn bytes(self) -> usize {
        match self {
            Sample::F32 | Sample::I32of24 => 4,
            Sample::I24 => 3,
            Sample::I16 => 2,
        }
    }
    pub fn label(self) -> &'static str {
        match self {
            Sample::F32 => "32-bit float",
            Sample::I32of24 | Sample::I24 => "24-bit",
            Sample::I16 => "16-bit",
        }
    }
}

pub struct Device {
    client: wasapi::AudioClient,
    render: wasapi::AudioRenderClient,
    event: wasapi::Handle,
    pub rate: u32,
    /// Channels the device takes (the song's may differ: mixed down/up).
    pub channels: u16,
    pub sample: Sample,
    pub exclusive: bool,
    buffer_frames: u32,
    running: bool,
    bytes: Vec<u8>,
}

impl Device {
    /// Open the default device for `rate`/`channels`. Exclusive when asked and
    /// possible; otherwise shared, with the reason exclusive failed.
    pub fn open(rate: u32, channels: u16, exclusive: bool) -> Result<(Device, Option<String>), String> {
        if exclusive {
            match Self::open_exclusive(rate, channels) {
                Ok(d) => return Ok((d, None)),
                Err(why) => {
                    log::info!("exclusive mode refused: {why}");
                    let d = Self::open_shared(rate, channels)?;
                    return Ok((d, Some(why)));
                }
            }
        }
        Ok((Self::open_shared(rate, channels)?, None))
    }

    fn default_client() -> Result<(wasapi::Device, wasapi::AudioClient), String> {
        let e = DeviceEnumerator::new().map_err(|e| format!("no audio devices ({e})"))?;
        let dev = e.get_default_device(Direction::Render).map_err(|e| format!("no output device ({e})"))?;
        let client = dev.get_iaudioclient().map_err(|e| e.to_string())?;
        Ok((dev, client))
    }

    fn open_shared(rate: u32, channels: u16) -> Result<Device, String> {
        let (_dev, mut client) = Self::default_client()?;
        let fmt = WaveFormat::new(32, 32, SampleType::Float, rate as usize, channels as usize, None);
        // 100 ms of buffer: robust against a busy PC, still quick to react
        let mode = StreamMode::EventsShared { autoconvert: true, buffer_duration_hns: 1_000_000 };
        client
            .initialize_client(&fmt, Direction::Render, mode, None)
            .map_err(|e| format!("the audio device refused the stream ({e})"))?;
        Self::finish(client, rate, channels, Sample::F32, false)
    }

    fn open_exclusive(rate: u32, channels: u16) -> Result<Device, String> {
        let (dev, client) = Self::default_client()?;
        let tries = [
            (Sample::I32of24, 32, 24, SampleType::Int),
            (Sample::I24, 24, 24, SampleType::Int),
            (Sample::I16, 16, 16, SampleType::Int),
            (Sample::F32, 32, 32, SampleType::Float),
        ];
        let mut chosen = None;
        'outer: for ch in [channels, 2] {
            for (s, store, valid, ty) in &tries {
                let fmt = WaveFormat::new(*store, *valid, *ty, rate as usize, ch as usize, None);
                if let Ok(ok) = client.is_supported_exclusive_with_quirks(&fmt) {
                    chosen = Some((*s, ok, ch));
                    break 'outer;
                }
            }
        }
        let (sample, fmt, ch) =
            chosen.ok_or_else(|| format!("the device doesn't take {} kHz in exclusive mode", super::decode::khz(rate)))?;
        let (def, _min) = client.get_device_period().map_err(|e| e.to_string())?;
        // three periods (~30 ms): no clicks while the UI is busy
        let mut period = client.calculate_aligned_period_near(def * 3, Some(128), &fmt).map_err(|e| e.to_string())?;
        let mut client = client;
        let mut result = client.initialize_client(&fmt, Direction::Render, StreamMode::EventsExclusive { period_hns: period }, None);
        if let Err(wasapi::WasapiError::Windows(e)) = &result {
            // AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED: ask again with the size it wants
            if e.code().0 as u32 == 0x8889_0019 {
                let frames = client.get_buffer_size().map_err(|e| e.to_string())?;
                period = wasapi::calculate_period_100ns(frames as i64, rate as i64);
                client = dev.get_iaudioclient().map_err(|e| e.to_string())?;
                result = client.initialize_client(&fmt, Direction::Render, StreamMode::EventsExclusive { period_hns: period }, None);
            }
        }
        result.map_err(|e| match &e {
            wasapi::WasapiError::Windows(w) if w.code().0 as u32 == 0x8889_000A => "another app is using the device".to_string(),
            wasapi::WasapiError::Windows(w) if w.code().0 as u32 == 0x8889_000E => {
                "exclusive mode is switched off for this device (Sound settings → device → Advanced)".to_string()
            }
            other => other.to_string(),
        })?;
        Self::finish(client, rate, ch, sample, true)
    }

    fn finish(client: wasapi::AudioClient, rate: u32, channels: u16, sample: Sample, exclusive: bool) -> Result<Device, String> {
        let event = client.set_get_eventhandle().map_err(|e| e.to_string())?;
        let render = client.get_audiorenderclient().map_err(|e| e.to_string())?;
        let buffer_frames = client.get_buffer_size().map_err(|e| e.to_string())?;
        Ok(Device { client, render, event, rate, channels, sample, exclusive, buffer_frames, running: false, bytes: Vec::new() })
    }

    pub fn label(&self) -> String {
        if self.exclusive {
            format!("Exclusive · {} {} kHz", self.sample.label(), super::decode::khz(self.rate))
        } else {
            "Shared".to_string()
        }
    }

    /// Frames written but not yet heard.
    pub fn padding(&self) -> u32 {
        self.client.get_current_padding().unwrap_or(0)
    }

    pub fn start(&mut self) {
        if !self.running && self.client.start_stream().is_ok() {
            self.running = true;
        }
    }

    pub fn stop(&mut self) {
        if self.running {
            let _ = self.client.stop_stream();
            self.running = false;
        }
    }

    /// Wait for the device to want more. Returns how many frames it takes now.
    pub fn wait(&self, timeout_ms: u32) -> u32 {
        if self.running && self.event.wait_for_event(timeout_ms).is_err() {
            return 0;
        }
        if self.exclusive {
            // exclusive + events: one whole buffer each time
            self.buffer_frames
        } else {
            self.client.get_available_space_in_frames().unwrap_or(0)
        }
    }

    /// Write interleaved f32 frames (already in our channel count); pads with
    /// silence to `frames`.
    pub fn write(&mut self, samples: &VecDeque<f32>, take: usize, frames: u32, volume: f32) -> Result<(), String> {
        let ch = self.channels as usize;
        let bps = self.sample.bytes();
        self.bytes.clear();
        self.bytes.resize(frames as usize * ch * bps, 0);
        let n = take.min(frames as usize * ch);
        for (i, s) in samples.iter().take(n).enumerate() {
            let v = (s * volume).clamp(-1.0, 1.0);
            let at = i * bps;
            let out = &mut self.bytes[at..at + bps];
            match self.sample {
                Sample::F32 => out.copy_from_slice(&v.to_le_bytes()),
                Sample::I32of24 => {
                    let x = ((v as f64 * 8_388_608.0).round().clamp(-8_388_608.0, 8_388_607.0) as i32) << 8;
                    out.copy_from_slice(&x.to_le_bytes());
                }
                Sample::I24 => {
                    let x = (v as f64 * 8_388_608.0).round().clamp(-8_388_608.0, 8_388_607.0) as i32;
                    out.copy_from_slice(&x.to_le_bytes()[..3]);
                }
                Sample::I16 => {
                    let x = (v as f64 * 32_768.0).round().clamp(-32_768.0, 32_767.0) as i16;
                    out.copy_from_slice(&x.to_le_bytes());
                }
            }
        }
        self.render.write_to_device(&self.bytes, None).map_err(|e| e.to_string())
    }
}
