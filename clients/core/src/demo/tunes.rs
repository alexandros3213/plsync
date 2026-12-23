//! How every demo song goes: its key, tempo, chords and melody, and how it starts
//! and ends (on purpose in different ways, to try the transitions between songs).

use super::band::{Chord, End, Start, Steps, Tune};
use super::synth::Sound;

/// About how long a song is.
const SECONDS: f32 = 24.0;

/// How the songs of each album start and end, one letter per track.
///
/// Starts: `A` at once · `C` calm, two bars without drums · `S` slow, swells for
/// eight seconds · `>` goes on from the song before (gapless).
/// Ends: `F` fades out for seven seconds · `S` stops on the beat · `R` the last
/// chord rings for five seconds · `Q` quiet, 2.5 seconds of silence · `>` runs on
/// into the next song (gapless).
#[rustfmt::skip]
const EDGES: [[(&str, &str); 2]; 8] = [
    //  starts      ends
    [("ACSACASC", "FRQSFRQF"),   // Night Ferry: Harbour Lights
     ("CAASCACA", "RSFFQSRQ")],  //              Slow Satellites
    [("AACASACA", "SFSRFQSF"),   // Copper Lanes: Tape Weather
     ("CAACASAA", "QSFRSFFR")],  //               Rust Belt Radio
    [("ACAACASA", "FSFQRSFS"),   // Helios Static: Afterglow
     ("SACAACAS", "RFQSFRSF")],  //                Φρυκτωρίες
    [("CCSCACCS", "RQRFRSRQ"),   // Mara Velde: Paper Moons
     ("SCCACSCC", "FRRQRFQR")],  //             Glass Orchard
    [("S>>>>>>>", ">>>>>>>R"),   // The Low Orbits: Gravity Well
     ("CASCACSC", "FRFQSFRF")],  //                 Blue Hour
    [("SCCSCACS", "RFRQRFRF"),   // Ksenia Arvo: Northern Lines
     ("C>>>>>>>", ">>>>>>>F")],  //              Polar Day
    [("ACAASCAC", "SFQFRSFQ"),   // Dust & Signal: Dry Season
     ("SACACAAS", "FQSFRFSR")],  //                Static Bloom
    [("ACACAACC", "SRQSFRSF"),   // Paper Lantern Club: Small Rooms
     ("AACASACA", "FSRFQSFR")],  //                     Midnight Bus
];

type Chords = &'static [Chord];
const POP: Chords = &[&[0, 4, 7], &[7, 11, 2], &[9, 0, 4], &[5, 9, 0]]; // I V vi IV
const HOMEWARD: Chords = &[&[9, 0, 4, 7], &[5, 9, 0, 4], &[0, 4, 7], &[7, 11, 2]]; // vi7 IVmaj7 I V
const DRIFT: Chords = &[&[0, 4, 7, 11], &[0, 4, 7, 11], &[5, 9, 0, 4], &[5, 9, 0, 4]]; // Imaj7 IVmaj7
const WISTFUL: Chords = &[&[0, 4, 7], &[4, 7, 11], &[5, 9, 0], &[5, 8, 0]]; // I iii IV iv
const LOUNGE: Chords = &[&[2, 5, 9, 0], &[7, 11, 2, 5], &[0, 4, 7, 11], &[9, 0, 4, 7]]; // ii7 V7 Imaj7 vi7
const NIGHT: Chords = &[&[0, 3, 7], &[8, 0, 3], &[3, 7, 10], &[10, 2, 5]]; // i VI III VII
const DARK: Chords = &[&[0, 3, 7], &[5, 8, 0], &[8, 0, 3], &[7, 10, 2]]; // i iv VI v
const HIJAZ: Chords = &[&[0, 4, 7], &[1, 5, 8], &[10, 1, 5], &[0, 4, 7]]; // I II vii I, as in Greek songs

/// Melodies for four beats, and for three.
const FOUR: [Steps; 6] = [
    &[0, 1, 2, 3, 2, 1, 2, 1],
    &[0, 2, 1, 3, 2, 4, 3, 1],
    &[3, -1, 2, -1, 1, 2, -1, 0],
    &[4, 3, 2, 1, 2, 3, -1, 2],
    &[0, -1, 2, 1, -1, 3, 2, -1],
    &[2, 2, -1, 3, -1, 1, 0, 1],
];
const THREE: [Steps; 3] = [&[0, 2, 3, 4, 3, 2], &[0, 3, 2, 3, 4, 3], &[2, 1, 0, 1, 3, -1]];

/// An album: key, beats per minute, and the chords its songs take turns with.
struct Album {
    key: i32,
    bpm: f32,
    chords: [Chords; 3],
    waltz: bool,
}

const fn album(key: i32, bpm: f32, chords: [Chords; 3]) -> Album {
    Album { key, bpm, chords, waltz: false }
}

#[rustfmt::skip]
const ALBUMS: [[Album; 2]; 8] = [
    [album(50, 96.0, [POP, HOMEWARD, DRIFT]), album(55, 88.0, [DRIFT, WISTFUL, HOMEWARD])],
    [album(57, 112.0, [NIGHT, DARK, NIGHT]), album(52, 118.0, [NIGHT, POP, DARK])],
    [album(53, 104.0, [HOMEWARD, NIGHT, POP]), album(50, 100.0, [HIJAZ, DARK, HIJAZ])],
    [Album { waltz: true, ..album(55, 92.0, [WISTFUL, POP, HOMEWARD]) }, album(48, 84.0, [WISTFUL, DRIFT, POP])],
    [album(52, 80.0, [DRIFT, HOMEWARD, WISTFUL]), album(56, 86.0, [LOUNGE, DRIFT, WISTFUL])],
    [Album { waltz: true, ..album(57, 78.0, [NIGHT, WISTFUL, DARK]) }, album(54, 76.0, [HOMEWARD, DRIFT, POP])],
    [album(51, 90.0, [DARK, NIGHT, DARK]), album(58, 94.0, [DRIFT, DARK, LOUNGE])],
    [album(53, 108.0, [LOUNGE, POP, LOUNGE]), album(48, 114.0, [LOUNGE, HOMEWARD, POP])],
];

/// The artists' sounds, in the order of the catalog.
#[rustfmt::skip]
const SOUNDS: [Sound; 8] = [
    // Night Ferry: wide chords, a soft bell, a slow backbeat.
    Sound {
        pad: &[1.0, 0.35, 0.15, 0.08], pad_level: 0.055, body: &[1.0, 0.2], bright: &[0.0, 0.25, 0.3, 0.15, 0.1],
        half: 0.24, melody_level: 0.13, bass_level: 0.15, drum_level: 0.26,
        bass: 0b0010_1001, kick: 0b0001_0001, snare: 0b0100_0100, hat: 0b1111_1111, swing: 0.0,
    },
    // Copper Lanes: a driving bass and four kicks to the bar.
    Sound {
        pad: &[1.0, 0.5, 0.33, 0.25, 0.18, 0.12], pad_level: 0.035, body: &[1.0, 0.4, 0.2], bright: &[0.0, 0.3, 0.3, 0.25, 0.2, 0.15],
        half: 0.12, melody_level: 0.11, bass_level: 0.14, drum_level: 0.3,
        bass: 0b1111_1111, kick: 0b0101_0101, snare: 0b0100_0100, hat: 0b1010_1010, swing: 0.0,
    },
    // Helios Static: hollow tones over a broken beat.
    Sound {
        pad: &[1.0, 0.0, 0.3, 0.0, 0.12], pad_level: 0.05, body: &[1.0, 0.0, 0.25], bright: &[0.0, 0.0, 0.3, 0.0, 0.25, 0.0, 0.15],
        half: 0.16, melody_level: 0.13, bass_level: 0.15, drum_level: 0.28,
        bass: 0b0101_1011, kick: 0b0100_1001, snare: 0b0001_0000, hat: 0b1111_1111, swing: 0.0,
    },
    // Mara Velde: a guitar, hardly anything else.
    Sound {
        pad: &[1.0, 0.2, 0.05], pad_level: 0.025, body: &[1.0, 0.4, 0.12], bright: &[0.0, 0.25, 0.25, 0.16, 0.1, 0.06],
        half: 0.34, melody_level: 0.16, bass_level: 0.13, drum_level: 0.0,
        bass: 0b0000_0001, kick: 0, snare: 0, hat: 0, swing: 0.0,
    },
    // The Low Orbits: slow chords, single notes, a heartbeat.
    Sound {
        pad: &[1.0, 0.25, 0.2, 0.05, 0.05], pad_level: 0.065, body: &[1.0, 0.1], bright: &[0.0, 0.1, 0.25, 0.1],
        half: 0.32, melody_level: 0.13, bass_level: 0.16, drum_level: 0.2,
        bass: 0b0000_1001, kick: 0b0000_0001, snare: 0, hat: 0b0100_0100, swing: 0.0,
    },
    // Ksenia Arvo: a piano in an empty hall.
    Sound {
        pad: &[1.0, 0.1], pad_level: 0.03, body: &[1.0, 0.35, 0.1], bright: &[0.0, 0.2, 0.25, 0.15, 0.1, 0.08],
        half: 0.32, melody_level: 0.17, bass_level: 0.14, drum_level: 0.0,
        bass: 0b0001_0001, kick: 0, snare: 0, hat: 0, swing: 0.0,
    },
    // Dust & Signal: a deep bass that limps along.
    Sound {
        pad: &[1.0, 0.3, 0.2, 0.1, 0.08], pad_level: 0.04, body: &[1.0, 0.15], bright: &[0.0, 0.0, 0.0, 0.3, 0.0, 0.0, 0.1],
        half: 0.26, melody_level: 0.13, bass_level: 0.19, drum_level: 0.28,
        bass: 0b0010_1001, kick: 0b0010_0001, snare: 0b0100_0100, hat: 0b1010_1010, swing: 0.2,
    },
    // Paper Lantern Club: brushes and a walking bass.
    Sound {
        pad: &[1.0, 0.2, 0.1], pad_level: 0.03, body: &[1.0, 0.3, 0.1], bright: &[0.0, 0.2, 0.2, 0.2, 0.1],
        half: 0.2, melody_level: 0.15, bass_level: 0.17, drum_level: 0.2,
        bass: 0b0101_0101, kick: 0b0001_0001, snare: 0b0100_0100, hat: 0b1111_0101, swing: 0.33,
    },
];

/// The tune of a song: artist, album, track, all from 0.
pub fn tune(a: usize, al: usize, t: usize) -> Tune {
    let (starts, ends) = EDGES[a][al];
    let start = match starts.as_bytes()[t] {
        b'C' => Start::Calm,
        b'S' => Start::Slow,
        b'>' => Start::RunsOn,
        _ => Start::AtOnce,
    };
    let end = match ends.as_bytes()[t] {
        b'F' => End::Fade,
        b'S' => End::Stop,
        b'R' => End::Ring,
        b'Q' => End::Silence,
        _ => End::RunsOn,
    };
    let album = &ALBUMS[a][al];
    let gapless = ends.contains('>');
    // Songs that run on into each other share key and tempo, the others go their own way.
    let key = if gapless { album.key } else { 48 + (album.key + 7 * t as i32) % 12 };
    let bpm = album.bpm + if gapless { 0.0 } else { [0.0, 7.0, -5.0, 11.0, 3.0, -8.0, 9.0, -2.0][t] };
    let chords = album.chords[t % 3];
    let steps = if album.waltz { THREE[t % 3] } else { FOUR[(a + 2 * al + t) % 6] };
    let bar_s = 30.0 / bpm * steps.len() as f32;
    let tail_s = match end {
        End::Ring => 5.0,
        End::Silence => 3.5,
        _ => 0.0,
    };
    Tune {
        sound: &SOUNDS[a],
        key,
        bpm,
        bars: ((SECONDS - tail_s) / bar_s).round() as usize,
        chords,
        home: if [NIGHT, DARK].contains(&chords) { &[0, 3, 7] } else { &[0, 4, 7] },
        steps,
        start,
        end,
    }
}

/// ReplayGain in tenths of a dB: what brings each song to -18 LUFS, as measured
/// (BS.1770). The ninth number is the album's.
#[rustfmt::skip]
const GAINS: [[[i8; 9]; 2]; 8] = [
    [[24, 17, 27, 17, 26, 21, 28, 20, 22], [23, 19, 25, 30, 21, 18, 19, 21, 22]],
    [[25, 31, 30, 27, 41, 19, 21, 31, 28], [22, 21, 33, 27, 22, 49, 28, 27, 28]],
    [[29, 23, 32, 23, 28, 25, 43, 25, 28], [39, 32, 28, 21, 31, 32, 27, 44, 31]],
    [[16, 13, 38, 7, 16, 25, 13, 24, 18], [54, 24, 21, 30, 26, 57, 35, 24, 32]],
    [[17, 17, 14, 7, 16, 16, 10, 18, 14], [10, 7, 38, 7, 9, 25, 13, 12, 14]],
    [[28, 21, 29, 24, 17, 31, 18, 34, 25], [21, 31, 24, 34, 29, 23, 21, 35, 27]],
    [[30, 33, 40, 33, 50, 43, 30, 31, 36], [50, 30, 34, 29, 34, 31, 29, 45, 35]],
    [[22, 38, 31, 32, 38, 27, 22, 43, 31], [31, 30, 36, 25, 32, 35, 31, 33, 32]],
];

/// A song's gain in dB, or its album's with track 8.
pub fn gain(a: usize, al: usize, t: usize) -> f64 {
    f64::from(GAINS[a][al][t]) / 10.0
}
