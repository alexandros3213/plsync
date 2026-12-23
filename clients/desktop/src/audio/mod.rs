//! The player: a decoder thread fills a short buffer (~2 s) of samples, the
//! output thread feeds the sound card from it. Songs follow each other without
//! a gap (the next one is opened while the current one plays).

pub mod decode;
pub mod output;
pub mod source;

use std::collections::{HashMap, VecDeque};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

use plsync_core::http::Transport;

use decode::TrackDecoder;
use output::Device;

/// Seconds of decoded audio kept ready.
const BUFFER_S: f64 = 2.0;
/// Samples kept for the visualizers (mono).
pub const VIS_LEN: usize = 4096;

/// What to play: a URL (through the app's transport) or a file.
#[derive(Debug, Clone)]
pub enum Media {
    Url(String),
    File(PathBuf),
}

#[derive(Debug, Clone)]
pub struct Load {
    pub media: Media,
    pub ext: Option<String>,
    pub gain: f32,
}

enum DecCmd {
    Play { gen: u64, track: u64, load: Load },
    Next { track: u64, load: Load },
    Seek { gen: u64, secs: f64 },
    Stop { gen: u64 },
    Quit,
}

struct Chunk {
    gen: u64,
    track: u64,
    rate: u32,
    channels: u16,
    /// Position of the first frame in the song.
    frame0: u64,
    samples: Vec<f32>,
}

enum Item {
    Audio(Chunk),
    /// The song ended (and nothing follows), or it failed.
    End { gen: u64, track: u64, error: Option<String> },
}

#[derive(Default)]
struct PipeInner {
    items: VecDeque<Item>,
    seconds: f64,
}

#[derive(Default)]
struct Pipe {
    q: Mutex<PipeInner>,
    cv: Condvar,
}

#[derive(Debug, Clone, Default)]
pub struct TrackInfo {
    pub duration_s: f64,
    pub label: String,
}

/// What the UI shows. Read with [`Player::state`].
#[derive(Debug, Clone, Default)]
pub struct PlayState {
    /// The song being heard (ids from [`Player::play`] / [`Player::queue_next`]).
    pub track: Option<u64>,
    pub playing: bool,
    pub paused: bool,
    pub pos_s: f64,
    pub duration_s: f64,
    /// "FLAC 24/96"
    pub format: String,
    /// "Exclusive · 24-bit 96 kHz" or "Shared"
    pub output: String,
    /// Why exclusive mode wasn't possible (shown once).
    pub exclusive_note: Option<String>,
    pub error: Option<String>,
    /// The last song that finished with nothing after it.
    pub ended: Option<u64>,
    /// Waiting for the network.
    pub buffering: bool,
}

struct Ctl {
    gen: AtomicU64,
    paused: AtomicBool,
    volume: AtomicU32,
    exclusive: AtomicBool,
    quit: AtomicBool,
}

struct Shared {
    state: Mutex<PlayState>,
    tracks: Mutex<HashMap<u64, TrackInfo>>,
    vis: Mutex<(VecDeque<f32>, u32)>,
}

pub struct Player {
    tx: Sender<DecCmd>,
    ctl: Arc<Ctl>,
    shared: Arc<Shared>,
    pipe: Arc<Pipe>,
    next_track: u64,
    threads: Vec<std::thread::JoinHandle<()>>,
}

impl Player {
    pub fn new(http: Arc<dyn Transport>, tmp_dir: PathBuf, volume: f32, exclusive: bool) -> Player {
        let (tx, rx) = channel();
        let ctl = Arc::new(Ctl {
            gen: AtomicU64::new(0),
            paused: AtomicBool::new(false),
            volume: AtomicU32::new(volume.clamp(0.0, 1.0).to_bits()),
            exclusive: AtomicBool::new(exclusive),
            quit: AtomicBool::new(false),
        });
        let shared = Arc::new(Shared {
            state: Mutex::new(PlayState::default()),
            tracks: Mutex::new(HashMap::new()),
            vis: Mutex::new((VecDeque::with_capacity(VIS_LEN), 44_100)),
        });
        let pipe = Arc::new(Pipe::default());
        let dec = {
            let (pipe, shared, ctl) = (pipe.clone(), shared.clone(), ctl.clone());
            std::thread::Builder::new()
                .name("decode".into())
                .spawn(move || decoder_thread(rx, pipe, shared, ctl, http, tmp_dir))
                .expect("decoder thread")
        };
        let out = {
            let (pipe, shared, ctl) = (pipe.clone(), shared.clone(), ctl.clone());
            std::thread::Builder::new().name("audio-out".into()).spawn(move || output_thread(pipe, shared, ctl)).expect("audio thread")
        };
        Player { tx, ctl, shared, pipe, next_track: 1, threads: vec![dec, out] }
    }

    fn bump_gen(&self) -> u64 {
        let g = self.ctl.gen.fetch_add(1, Ordering::SeqCst) + 1;
        let mut q = self.pipe.q.lock().unwrap();
        q.items.clear();
        q.seconds = 0.0;
        self.pipe.cv.notify_all();
        g
    }

    /// Play now (replaces what plays). Returns the track id.
    pub fn play(&mut self, load: Load) -> u64 {
        let track = self.next_track;
        self.next_track += 1;
        let gen = self.bump_gen();
        self.ctl.paused.store(false, Ordering::SeqCst);
        {
            let mut s = self.shared.state.lock().unwrap();
            s.ended = None;
            s.error = None;
            s.buffering = true;
            s.paused = false;
        }
        let _ = self.tx.send(DecCmd::Play { gen, track, load });
        track
    }

    /// What plays after the current song (gapless). Replaces an earlier choice.
    pub fn queue_next(&mut self, load: Load) -> u64 {
        let track = self.next_track;
        self.next_track += 1;
        let _ = self.tx.send(DecCmd::Next { track, load });
        track
    }

    pub fn set_paused(&self, paused: bool) {
        self.ctl.paused.store(paused, Ordering::SeqCst);
        self.shared.state.lock().unwrap().paused = paused;
        self.pipe.cv.notify_all();
    }

    pub fn seek(&self, secs: f64) {
        let gen = self.bump_gen();
        let _ = self.tx.send(DecCmd::Seek { gen, secs: secs.max(0.0) });
    }

    pub fn stop(&self) {
        let gen = self.bump_gen();
        let _ = self.tx.send(DecCmd::Stop { gen });
        let mut s = self.shared.state.lock().unwrap();
        s.playing = false;
        s.track = None;
    }

    pub fn set_volume(&self, v: f32) {
        self.ctl.volume.store(v.clamp(0.0, 1.0).to_bits(), Ordering::SeqCst);
    }

    pub fn volume(&self) -> f32 {
        f32::from_bits(self.ctl.volume.load(Ordering::SeqCst))
    }

    /// Switch exclusive mode on/off (the device reopens at once).
    pub fn set_exclusive(&self, on: bool) {
        if self.ctl.exclusive.swap(on, Ordering::SeqCst) != on {
            self.shared.state.lock().unwrap().exclusive_note = None;
            self.pipe.cv.notify_all();
        }
    }

    pub fn state(&self) -> PlayState {
        let mut s = self.shared.state.lock().unwrap().clone();
        if let Some(t) = s.track.and_then(|t| self.shared.tracks.lock().unwrap().get(&t).cloned()) {
            s.duration_s = t.duration_s;
            s.format = t.label;
        }
        s
    }

    /// The latest mono samples for the visualizers, and their sample rate.
    pub fn vis(&self, out: &mut Vec<f32>) -> u32 {
        let v = self.shared.vis.lock().unwrap();
        out.clear();
        out.extend(v.0.iter().copied());
        v.1
    }
}

impl Drop for Player {
    fn drop(&mut self) {
        self.ctl.quit.store(true, Ordering::SeqCst);
        let _ = self.tx.send(DecCmd::Quit);
        self.pipe.cv.notify_all();
        for t in self.threads.drain(..) {
            let _ = t.join();
        }
    }
}

// -- decoder thread ---------------------------------------------------------------------------------

fn open(load: &Load, http: &Arc<dyn Transport>, tmp: &std::path::Path) -> Result<TrackDecoder, String> {
    let src: Box<dyn symphonia::core::io::MediaSource> = match &load.media {
        Media::Url(u) => Box::new(source::HttpSource::open(http.clone(), u, tmp)?),
        Media::File(p) => source::open_file(p)?,
    };
    TrackDecoder::open(src, load.ext.as_deref(), load.gain)
}

fn decoder_thread(rx: Receiver<DecCmd>, pipe: Arc<Pipe>, shared: Arc<Shared>, ctl: Arc<Ctl>, http: Arc<dyn Transport>, tmp: PathBuf) {
    let mut cur: Option<(u64, TrackDecoder)> = None;
    let mut next: Option<(u64, Load)> = None;
    let mut gen = 0u64;
    let remember = |shared: &Shared, track: u64, d: &TrackDecoder| {
        let mut t = shared.tracks.lock().unwrap();
        if t.len() > 64 {
            t.clear();
        }
        t.insert(track, TrackInfo { duration_s: d.duration_s, label: d.label.clone() });
    };
    let push = |pipe: &Pipe, item: Item| {
        let mut q = pipe.q.lock().unwrap();
        if let Item::Audio(c) = &item {
            q.seconds += c.samples.len() as f64 / c.channels as f64 / c.rate as f64;
        }
        q.items.push_back(item);
        pipe.cv.notify_all();
    };
    loop {
        // commands: wait for one when idle, else just look
        let cmd = if cur.is_some() {
            rx.try_recv().ok()
        } else {
            match rx.recv_timeout(Duration::from_millis(250)) {
                Ok(c) => Some(c),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => return,
            }
        };
        match cmd {
            Some(DecCmd::Quit) => return,
            Some(DecCmd::Play { gen: g, track, load }) => {
                gen = g;
                next = None;
                cur = None;
                match open(&load, &http, &tmp) {
                    Ok(d) => {
                        remember(&shared, track, &d);
                        cur = Some((track, d));
                    }
                    Err(e) => push(&pipe, Item::End { gen, track, error: Some(e) }),
                }
            }
            Some(DecCmd::Next { track, load }) => next = Some((track, load)),
            Some(DecCmd::Seek { gen: g, secs }) => {
                gen = g;
                if let Some((_, d)) = cur.as_mut() {
                    if let Err(e) = d.seek(secs) {
                        log::warn!("{e}");
                    }
                }
            }
            Some(DecCmd::Stop { gen: g }) => {
                gen = g;
                cur = None;
                next = None;
            }
            None => {}
        }
        if ctl.quit.load(Ordering::SeqCst) {
            return;
        }
        let Some((track, d)) = cur.as_mut() else { continue };
        // room in the buffer?
        {
            let q = pipe.q.lock().unwrap();
            if q.seconds >= BUFFER_S {
                let _ = pipe.cv.wait_timeout(q, Duration::from_millis(50)).unwrap();
                continue;
            }
        }
        let frame0 = d.frame;
        match d.next() {
            Ok(Some(samples)) => {
                push(&pipe, Item::Audio(Chunk { gen, track: *track, rate: d.rate, channels: d.channels, frame0, samples }))
            }
            Ok(None) => match next.take() {
                Some((ntrack, load)) => match open(&load, &http, &tmp) {
                    Ok(nd) => {
                        remember(&shared, ntrack, &nd);
                        cur = Some((ntrack, nd));
                    }
                    Err(e) => {
                        push(&pipe, Item::End { gen, track: ntrack, error: Some(e) });
                        cur = None;
                    }
                },
                None => {
                    push(&pipe, Item::End { gen, track: *track, error: None });
                    cur = None;
                }
            },
            Err(e) => {
                push(&pipe, Item::End { gen, track: *track, error: Some(e) });
                cur = None;
            }
        }
    }
}

// -- output thread ------------------------------------------------------------------------------------

fn output_thread(pipe: Arc<Pipe>, shared: Arc<Shared>, ctl: Arc<Ctl>) {
    let _ = wasapi::initialize_mta();
    let mut dev: Option<Device> = None;
    let mut want_exclusive = ctl.exclusive.load(Ordering::SeqCst);
    let mut staged: VecDeque<f32> = VecDeque::new();
    // what is staged: (gen, track, rate, channels, frame of staged[0])
    let mut staged_meta: Option<(u64, u64, u32, u16, u64)> = None;
    let mut heard_track: Option<u64> = None;
    loop {
        if ctl.quit.load(Ordering::SeqCst) {
            if let Some(d) = dev.as_mut() {
                d.stop();
            }
            return;
        }
        let gen = ctl.gen.load(Ordering::SeqCst);
        if ctl.paused.load(Ordering::SeqCst) {
            if let Some(d) = dev.as_mut() {
                d.stop();
            }
            let q = pipe.q.lock().unwrap();
            let _ = pipe.cv.wait_timeout(q, Duration::from_millis(100)).unwrap();
            continue;
        }
        // a seek/stop/new song: drop what was staged for the old one
        if staged_meta.map(|m| m.0 != gen).unwrap_or(false) {
            staged.clear();
            staged_meta = None;
        }
        // stage samples of one song, one format at a time
        if staged.len() < 16_384 {
            let mut q = pipe.q.lock().unwrap();
            while let Some(item) = q.items.front() {
                match item {
                    Item::Audio(c) if c.gen != gen => {
                        let c = match q.items.pop_front() {
                            Some(Item::Audio(c)) => c,
                            _ => unreachable!(),
                        };
                        q.seconds -= c.samples.len() as f64 / c.channels as f64 / c.rate as f64;
                    }
                    Item::End { gen: g, .. } if *g != gen => {
                        q.items.pop_front();
                    }
                    Item::Audio(c) => {
                        let same = staged_meta.map(|m| (m.1, m.2, m.3) == (c.track, c.rate, c.channels)).unwrap_or(true);
                        if !same && !staged.is_empty() {
                            break; // finish the staged song first
                        }
                        let c = match q.items.pop_front() {
                            Some(Item::Audio(c)) => c,
                            _ => unreachable!(),
                        };
                        q.seconds -= c.samples.len() as f64 / c.channels as f64 / c.rate as f64;
                        if staged.is_empty() || !same {
                            staged_meta = Some((c.gen, c.track, c.rate, c.channels, c.frame0));
                        }
                        staged.extend(c.samples);
                        if staged.len() >= 16_384 {
                            break;
                        }
                    }
                    Item::End { .. } => {
                        if !staged.is_empty() {
                            break; // play out what's staged, then report the end
                        }
                        if let Some(Item::End { track, error, .. }) = q.items.pop_front() {
                            drop(q);
                            // let the device play out its buffer before saying "ended"
                            if let Some(d) = dev.as_mut() {
                                let ms = d.padding() as u64 * 1000 / d.rate.max(1) as u64;
                                std::thread::sleep(Duration::from_millis(ms.min(500)));
                                d.stop();
                            }
                            let mut s = shared.state.lock().unwrap();
                            s.playing = false;
                            s.buffering = false;
                            s.ended = Some(track);
                            if error.is_some() {
                                s.error = error;
                                s.track = Some(track);
                            }
                            heard_track = None;
                        }
                        break;
                    }
                }
            }
            pipe.cv.notify_all();
        }
        let Some((_, track, rate, channels, frame0)) = staged_meta else {
            // nothing to play: wait
            let q = pipe.q.lock().unwrap();
            if q.items.is_empty() {
                let _ = pipe.cv.wait_timeout(q, Duration::from_millis(100)).unwrap();
            }
            continue;
        };
        if staged.is_empty() {
            shared.state.lock().unwrap().buffering = true;
            let q = pipe.q.lock().unwrap();
            let _ = pipe.cv.wait_timeout(q, Duration::from_millis(20)).unwrap();
            continue;
        }
        // the right device for this song
        let excl = ctl.exclusive.load(Ordering::SeqCst);
        let fits = dev.as_ref().map(|d| d.rate == rate && excl == want_exclusive && (d.channels == channels || !d.exclusive));
        if fits != Some(true) {
            if let Some(mut d) = dev.take() {
                d.stop();
            }
            want_exclusive = excl;
            match Device::open(rate, channels, excl) {
                Ok((d, note)) => {
                    let mut s = shared.state.lock().unwrap();
                    s.output = d.label();
                    if note.is_some() {
                        s.exclusive_note = note;
                    }
                    dev = Some(d);
                }
                Err(e) => {
                    log::error!("audio device: {e}");
                    shared.state.lock().unwrap().error = Some(e);
                    staged.clear();
                    staged_meta = None;
                    std::thread::sleep(Duration::from_millis(500));
                    continue;
                }
            }
        }
        let d = dev.as_mut().unwrap();
        if heard_track != Some(track) {
            heard_track = Some(track);
            let mut s = shared.state.lock().unwrap();
            s.track = Some(track);
            s.playing = true;
            s.error = None;
        }
        // device channels may differ in shared mode? No: shared takes ours (autoconvert).
        // In exclusive mode a mono song may go out as stereo.
        if d.channels != channels {
            let mut wide = VecDeque::with_capacity(staged.len() * d.channels as usize / channels as usize + 2);
            for f in staged.iter().copied().collect::<Vec<_>>().chunks(channels as usize) {
                for c in 0..d.channels as usize {
                    wide.push_back(f[c.min(f.len() - 1)]);
                }
            }
            staged = wide;
            staged_meta = Some((gen, track, rate, d.channels, frame0));
            continue;
        }
        d.start();
        let frames = d.wait(200);
        if frames == 0 {
            continue;
        }
        let ch = d.channels as usize;
        let take = (frames as usize * ch).min(staged.len() - staged.len() % ch);
        let vol = f32::from_bits(ctl.volume.load(Ordering::SeqCst));
        if let Err(e) = d.write(&staged, take, frames, vol) {
            log::warn!("audio write: {e}");
            dev = None; // device changed or lost: reopen
            continue;
        }
        // the visualizers listen to what was just written
        {
            let mut v = shared.vis.lock().unwrap();
            v.1 = rate;
            for f in staged.iter().take(take).copied().collect::<Vec<_>>().chunks(ch) {
                v.0.push_back(f.iter().sum::<f32>() / ch as f32 * vol);
            }
            while v.0.len() > VIS_LEN {
                v.0.pop_front();
            }
        }
        staged.drain(..take);
        let new_frame0 = frame0 + (take / ch) as u64;
        staged_meta = Some((gen, track, rate, channels, new_frame0));
        let heard = new_frame0.saturating_sub(d.padding() as u64);
        let mut s = shared.state.lock().unwrap();
        s.pos_s = heard as f64 / rate as f64;
        s.buffering = false;
        s.playing = true;
    }
}
