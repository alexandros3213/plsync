//! The demo songs as WAV files.

/// One moment of a song: the middle of left and right, and half their difference.
pub type Frame = [f32; 2];

/// Songs are played a bit softer than the numbers in `tunes` say: they peak
/// around half of what a file can hold (-6 dB).
const LEVEL: f32 = 0.62;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Format {
    pub rate: u32,
    /// 16 or 24.
    pub bits: u32,
}

impl Format {
    /// The rate the songs are played at: a 96 kHz file is made of 48.
    pub fn played(self) -> u32 {
        if self.bits == 24 {
            self.rate / 2
        } else {
            self.rate
        }
    }

    pub fn kbps(self) -> u32 {
        self.rate * self.bits * 2 / 1000
    }

    /// The size of the file for a song of so many frames.
    pub fn bytes(self, frames: usize) -> usize {
        44 + frames * (self.rate / self.played() * self.bits / 4) as usize
    }

    pub fn file(self, song: &[Frame]) -> Vec<u8> {
        let mut out = Vec::with_capacity(self.bytes(song.len()));
        let (data, frame) = (out.capacity() as u32 - 44, self.bits / 4);
        out.extend_from_slice(b"RIFF");
        out.extend_from_slice(&(36 + data).to_le_bytes());
        out.extend_from_slice(b"WAVEfmt \x10\0\0\0\x01\0\x02\0"); // PCM, two channels
        out.extend_from_slice(&self.rate.to_le_bytes());
        out.extend_from_slice(&(self.rate * frame).to_le_bytes());
        out.extend_from_slice(&(frame | self.bits << 16).to_le_bytes());
        out.extend_from_slice(b"data");
        out.extend_from_slice(&data.to_le_bytes());
        if self.bits == 24 {
            out.extend_from_slice(twice_in_24(song).as_flattened().as_flattened());
        } else {
            out.extend_from_slice(in_16(song).as_flattened());
        }
        out
    }
}

fn in_16(song: &[Frame]) -> Vec<[u8; 4]> {
    let mut pcm = vec![[0; 4]; song.len()];
    let (n, out) = (song.len(), &mut pcm[..]);
    let mut i = 0;
    while i < n {
        let [m, s] = song[i];
        let (l, r) = (((m + s) * (LEVEL * 32_767.0)) as i32, ((m - s) * (LEVEL * 32_767.0)) as i32);
        out[i] = (l & 0xffff | r << 16).to_le_bytes();
        i += 1;
    }
    pcm
}

/// 24 bits at twice the rate: every second frame lies between its neighbours.
fn twice_in_24(song: &[Frame]) -> Vec<[[u8; 4]; 3]> {
    let mut pcm = vec![[[0; 4]; 3]; song.len()];
    let (n, out) = (song.len(), &mut pcm[..]);
    let (mut l, mut r) = (0, 0);
    let mut i = 0;
    while i < n {
        let [m, s] = song[i];
        let (nl, nr) = (((m + s) * (LEVEL * 8_388_607.0)) as i32, ((m - s) * (LEVEL * 8_388_607.0)) as i32);
        let (hl, hr) = ((l + nl) / 2, (r + nr) / 2);
        // Four numbers of 24 bits in three words.
        out[i] = [
            (hl & 0xff_ffff | hr << 24).to_le_bytes(),
            (hr >> 8 & 0xffff | nl << 16).to_le_bytes(),
            (nl >> 16 & 0xff | nr << 8).to_le_bytes(),
        ];
        (l, r) = (nl, nr);
        i += 1;
    }
    pcm
}
