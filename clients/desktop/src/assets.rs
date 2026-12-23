//! plsync's pixel art: the 16-px icons and C-90's sprite sheet (the same
//! files as the web UI), loaded into textures.

use std::collections::HashMap;

use crate::gfx::{Batch, Color, Gfx, Rect, TexId};

pub const ICONS: [&str; 22] = [
    "play", "pause", "playlist", "grid", "discover", "monitor", "sync", "settings", "home", "plus", "search",
    "check", "x", "skip", "queue", "weekly", "download", "folder", "failed", "owned", "palette", "key",
];

macro_rules! icon_bytes {
    ($($name:literal),*) => {
        fn icon_png(name: &str) -> Option<&'static [u8]> {
            match name {
                $($name => Some(include_bytes!(concat!("../assets/sprites/icons/", $name, ".png"))),)*
                _ => None,
            }
        }
    };
}
icon_bytes!(
    "play", "pause", "playlist", "grid", "discover", "monitor", "sync", "settings", "home", "plus", "search",
    "check", "x", "skip", "queue", "weekly", "download", "folder", "failed", "owned", "palette", "key"
);

pub struct Tag {
    pub row: u32,
    pub frames: u32,
    pub fps: f32,
}

pub struct Assets {
    icons: TexId,
    icon_index: HashMap<&'static str, usize>,
    mascot: TexId,
    mascot_size: (u32, u32),
    frame: u32,
    tags: HashMap<String, Tag>,
}

fn decode(png: &[u8]) -> (u32, u32, Vec<u8>) {
    let img = image::load_from_memory(png).expect("bundled image").to_rgba8();
    (img.width(), img.height(), img.into_raw())
}

impl Assets {
    pub fn load(gfx: &mut Gfx) -> Assets {
        // one strip of 16x16 icons
        let n = ICONS.len() as u32;
        let mut strip = vec![0u8; (16 * n * 16 * 4) as usize];
        let mut icon_index = HashMap::new();
        for (i, name) in ICONS.iter().enumerate() {
            let Some(png) = icon_png(name) else { continue };
            let (w, h, px) = decode(png);
            for y in 0..h.min(16) {
                for x in 0..w.min(16) {
                    let src = ((y * w + x) * 4) as usize;
                    let dst = ((y * 16 * n + i as u32 * 16 + x) * 4) as usize;
                    // the icons are alpha masks (as in the web UI): white, tinted when drawn
                    strip[dst..dst + 4].copy_from_slice(&[255, 255, 255, px[src + 3]]);
                }
            }
            icon_index.insert(*name, i);
        }
        let icons = gfx.upload(16 * n, 16, &strip, true);
        let (mw, mh, mpx) = decode(include_bytes!("../assets/sprites/mascot.png"));
        let mascot = gfx.upload(mw, mh, &mpx, true);
        let meta: serde_json::Value = serde_json::from_str(include_str!("../assets/sprites/mascot.json")).unwrap_or_default();
        let frame = meta["frameWidth"].as_u64().unwrap_or(48) as u32;
        let mut tags = HashMap::new();
        if let Some(obj) = meta["tags"].as_object() {
            for (k, v) in obj {
                tags.insert(
                    k.clone(),
                    Tag {
                        row: v["row"].as_u64().unwrap_or(0) as u32,
                        frames: v["frames"].as_u64().unwrap_or(1).max(1) as u32,
                        fps: v["fps"].as_f64().unwrap_or(4.0) as f32,
                    },
                );
            }
        }
        Assets { icons, icon_index, mascot, mascot_size: (mw, mh), frame, tags }
    }

    /// A 16-px icon drawn at `size` (whole multiples stay crisp), mirrored if `flip`.
    #[allow(clippy::too_many_arguments)]
    pub fn icon(&self, b: &mut Batch, name: &str, x: f32, y: f32, size: f32, tint: Color, flip: bool) {
        let Some(&i) = self.icon_index.get(name) else { return };
        let n = ICONS.len() as f32;
        let (u0, u1) = (i as f32 / n, (i + 1) as f32 / n);
        let uv = if flip { [u1, 0.0, u0, 1.0] } else { [u0, 0.0, u1, 1.0] };
        b.image(self.icons, Rect::new(x.round(), y.round(), size, size), uv, tint);
    }

    /// C-90, animation `tag` at time `t` seconds.
    pub fn mascot(&self, b: &mut Batch, tag: &str, t: f32, r: Rect, flip: bool) {
        let tag = self.tags.get(tag).or_else(|| self.tags.get("idle"));
        let (row, frames, fps) = tag.map(|t| (t.row, t.frames, t.fps)).unwrap_or((0, 1, 1.0));
        let f = ((t * fps) as u32) % frames;
        let (w, h) = (self.mascot_size.0 as f32, self.mascot_size.1 as f32);
        let fs = self.frame as f32;
        let (u0, v0) = (f as f32 * fs / w, row as f32 * fs / h);
        let (u1, v1) = (u0 + fs / w, v0 + fs / h);
        let uv = if flip { [u1, v0, u0, v1] } else { [u0, v0, u1, v1] };
        b.image(self.mascot, Rect::new(r.x.round(), r.y.round(), r.w.round(), r.h.round()), uv, Color::WHITE);
    }
}
