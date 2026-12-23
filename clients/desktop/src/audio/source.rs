//! Where the audio bytes come from. A Navidrome stream is downloaded into a
//! temporary file while it plays: playback starts at once, seeking works in
//! what has arrived, and a 200 MB hi-res FLAC doesn't sit in RAM.

use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

use plsync_core::http::{Request, Transport};
use symphonia::core::io::MediaSource;

#[derive(Default)]
struct Progress {
    downloaded: u64,
    done: bool,
    error: Option<String>,
    reader_gone: bool,
}

type Shared = Arc<(Mutex<Progress>, Condvar)>;

pub struct HttpSource {
    file: Option<File>,
    pos: u64,
    len: Option<u64>,
    shared: Shared,
}

impl HttpSource {
    pub fn open(http: Arc<dyn Transport>, url: &str, tmp_dir: &Path) -> Result<HttpSource, String> {
        let resp = http.open(Request::get(url)).map_err(|e| e.to_string())?;
        if !(200..300).contains(&resp.status) {
            return Err(format!("the server answered {} for this song", resp.status));
        }
        std::fs::create_dir_all(tmp_dir).map_err(|e| e.to_string())?;
        let path = tmp_dir.join(format!("stream-{}.part", fastrand::u64(..)));
        let mut writer = File::create(&path).map_err(|e| format!("{}: {e}", path.display()))?;
        let reader = File::open(&path).map_err(|e| e.to_string())?;
        let shared: Shared = Arc::new((Mutex::new(Progress::default()), Condvar::new()));
        let s2 = shared.clone();
        let mut body = resp.reader;
        std::thread::Builder::new()
            .name("download".into())
            .spawn(move || {
                let mut buf = vec![0u8; 64 * 1024];
                let result = loop {
                    if s2.0.lock().unwrap().reader_gone {
                        break Ok(());
                    }
                    match body.read(&mut buf) {
                        Ok(0) => break Ok(()),
                        Ok(n) => {
                            if let Err(e) = writer.write_all(&buf[..n]) {
                                break Err(e.to_string());
                            }
                            let (m, cv) = &*s2;
                            m.lock().unwrap().downloaded += n as u64;
                            cv.notify_all();
                        }
                        Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
                        Err(e) => break Err(e.to_string()),
                    }
                };
                let _ = writer.flush();
                drop(writer);
                let (m, cv) = &*s2;
                {
                    let mut p = m.lock().unwrap();
                    p.done = true;
                    p.error = result.err();
                    cv.notify_all();
                    // the file goes once the reader is done with it too
                    while !p.reader_gone {
                        p = cv.wait(p).unwrap();
                    }
                }
                remove_later(path);
            })
            .map_err(|e| e.to_string())?;
        Ok(HttpSource { file: Some(reader), pos: 0, len: resp.len, shared })
    }
}

fn remove_later(path: PathBuf) {
    for _ in 0..20 {
        if std::fs::remove_file(&path).is_ok() || !path.exists() {
            return;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

impl Read for HttpSource {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let (m, cv) = &*self.shared;
        let mut p = m.lock().unwrap();
        loop {
            let avail = p.downloaded.saturating_sub(self.pos);
            if avail > 0 {
                drop(p);
                let want = buf.len().min(avail as usize);
                let n = self.file.as_mut().unwrap().read(&mut buf[..want])?;
                self.pos += n as u64;
                return Ok(n);
            }
            if p.done {
                return match &p.error {
                    Some(e) => Err(std::io::Error::other(e.clone())),
                    None => Ok(0),
                };
            }
            p = cv.wait_timeout(p, Duration::from_millis(500)).unwrap().0;
        }
    }
}

impl Seek for HttpSource {
    fn seek(&mut self, to: SeekFrom) -> std::io::Result<u64> {
        let target = match to {
            SeekFrom::Start(n) => n,
            SeekFrom::Current(d) => self.pos.saturating_add_signed(d),
            SeekFrom::End(d) => {
                let len = match self.len {
                    Some(l) => l,
                    None => {
                        // unknown length: wait for the whole file
                        let (m, cv) = &*self.shared;
                        let mut p = m.lock().unwrap();
                        while !p.done {
                            p = cv.wait(p).unwrap();
                        }
                        p.downloaded
                    }
                };
                len.saturating_add_signed(d)
            }
        };
        self.file.as_mut().unwrap().seek(SeekFrom::Start(target))?;
        self.pos = target;
        Ok(target)
    }
}

impl MediaSource for HttpSource {
    fn is_seekable(&self) -> bool {
        true
    }
    fn byte_len(&self) -> Option<u64> {
        self.len
    }
}

impl Drop for HttpSource {
    fn drop(&mut self) {
        self.file.take();
        let (m, cv) = &*self.shared;
        m.lock().unwrap().reader_gone = true;
        cv.notify_all();
    }
}

/// A song from disk (`--play <file>` and tests).
pub fn open_file(path: &Path) -> Result<Box<dyn MediaSource>, String> {
    File::open(path).map(|f| Box::new(f) as Box<dyn MediaSource>).map_err(|e| format!("{}: {e}", path.display()))
}
