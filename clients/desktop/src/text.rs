//! Text: plsync's fonts (Geist Mono, Silkscreen) rasterized into one glyph
//! atlas. Letters the fonts lack (Greek accents, CJK, symbols...) come from
//! Windows' own fonts, each read from disk only the first time it's needed.
//!
//! ab_glyph reads glyphs lazily, so a font costs its file size and nothing
//! more (a parser that prepares every glyph up front turned the CJK fallback
//! alone into hundreds of MB).

use std::collections::HashMap;

use ab_glyph::{Font, FontArc, GlyphId, PxScale, ScaleFont};

use crate::gfx::{Batch, Color, Rect};

pub const ATLAS: u32 = 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum FontKind {
    Body,
    Bold,
    /// Silkscreen: headings, the console labels.
    Display,
}

pub struct Upload {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
    pub rgba: Vec<u8>,
}

#[derive(Clone, Copy)]
struct Glyph {
    uv: [f32; 4],
    w: f32,
    h: f32,
    /// Offsets of the bitmap's top-left from the pen on the baseline.
    left: f32,
    top: f32,
    advance: f32,
}

const FALLBACKS: [&str; 4] = [
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\seguisym.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\malgun.ttf",
];

enum Slot {
    NotTried,
    Missing,
    Loaded(FontArc),
}

pub struct Text {
    /// 0 body, 1 bold, 2 display.
    fonts: [FontArc; 3],
    fallbacks: Vec<(&'static str, Slot)>,
    /// Which font draws a character (index into fonts, then 3.. fallbacks).
    which: HashMap<(u8, char), u8>,
    cache: HashMap<(u8, char, u16), Option<Glyph>>,
    shelf_x: u32,
    shelf_y: u32,
    shelf_h: u32,
    full: bool,
}

fn kind_index(kind: FontKind) -> usize {
    match kind {
        FontKind::Body => 0,
        FontKind::Bold => 1,
        FontKind::Display => 2,
    }
}

/// Font size in px (the em, as CSS means it) to ab_glyph's scale (ascent - descent).
fn scale_for(font: &FontArc, px: f32) -> PxScale {
    let em = font.units_per_em().unwrap_or(1000.0);
    PxScale::from(px * font.height_unscaled() / em)
}

impl Text {
    pub fn new() -> Text {
        let load = |b: &'static [u8]| FontArc::try_from_slice(b).expect("bundled font");
        Text {
            fonts: [
                load(include_bytes!("../assets/fonts/GeistMono-Regular.ttf")),
                load(include_bytes!("../assets/fonts/GeistMono-Bold.ttf")),
                load(include_bytes!("../assets/fonts/Silkscreen-Regular.ttf")),
            ],
            fallbacks: FALLBACKS.iter().map(|p| (*p, Slot::NotTried)).collect(),
            which: HashMap::new(),
            cache: HashMap::new(),
            shelf_x: 1,
            shelf_y: 1,
            shelf_h: 0,
            full: false,
        }
    }

    fn font(&self, i: usize) -> &FontArc {
        match i {
            0..=2 => &self.fonts[i],
            _ => match &self.fallbacks[i - 3].1 {
                Slot::Loaded(f) => f,
                _ => &self.fonts[0],
            },
        }
    }

    fn has(font: &FontArc, ch: char) -> bool {
        font.glyph_id(ch) != GlyphId(0)
    }

    /// The font that has `ch`: the wanted one, then Geist Mono (Silkscreen has
    /// no lower-case accents), then Windows' fonts.
    fn font_for(&mut self, kind: FontKind, ch: char) -> usize {
        let first = kind_index(kind);
        if ch.is_whitespace() || Self::has(&self.fonts[first], ch) {
            return first;
        }
        if let Some(&i) = self.which.get(&(first as u8, ch)) {
            return i as usize;
        }
        let mut found = first;
        if Self::has(&self.fonts[0], ch) {
            found = 0;
        } else {
            for i in 0..self.fallbacks.len() {
                if let Slot::NotTried = self.fallbacks[i].1 {
                    let path = self.fallbacks[i].0;
                    self.fallbacks[i].1 = match std::fs::read(path).ok().and_then(|b| FontArc::try_from_vec(b).ok()) {
                        Some(f) => {
                            log::debug!("fallback font {path} loaded");
                            Slot::Loaded(f)
                        }
                        None => Slot::Missing,
                    };
                }
                if let Slot::Loaded(f) = &self.fallbacks[i].1 {
                    if Self::has(f, ch) {
                        found = i + 3;
                        break;
                    }
                }
            }
        }
        self.which.insert((first as u8, ch), found as u8);
        found
    }

    fn advance(&self, font: usize, ch: char, px: f32) -> f32 {
        let f = self.font(font);
        f.as_scaled(scale_for(f, px)).h_advance(f.glyph_id(ch))
    }

    fn glyph(&mut self, font: usize, ch: char, px: u16, uploads: &mut Vec<Upload>) -> Option<Glyph> {
        if let Some(g) = self.cache.get(&(font as u8, ch, px)) {
            return *g;
        }
        let f = self.font(font).clone();
        let scale = scale_for(&f, px as f32);
        let id = f.glyph_id(ch);
        let mut g = Glyph { uv: [0.0; 4], w: 0.0, h: 0.0, left: 0.0, top: 0.0, advance: f.as_scaled(scale).h_advance(id) };
        if let Some(outline) = f.outline_glyph(id.with_scale(scale)) {
            let b = outline.px_bounds();
            let (w, h) = (b.width() as u32, b.height() as u32);
            if w > 0 && h > 0 {
                if self.shelf_x + w + 1 > ATLAS {
                    self.shelf_x = 1;
                    self.shelf_y += self.shelf_h + 1;
                    self.shelf_h = 0;
                }
                if self.shelf_y + h + 1 > ATLAS {
                    // Full: start over next frame (rare: many sizes and scripts).
                    self.full = true;
                    return None;
                }
                let (x, y) = (self.shelf_x, self.shelf_y);
                self.shelf_x += w + 1;
                self.shelf_h = self.shelf_h.max(h);
                let mut rgba = vec![0u8; (w * h * 4) as usize];
                for px in rgba.chunks_exact_mut(4) {
                    px[..3].copy_from_slice(&[255, 255, 255]);
                }
                outline.draw(|gx, gy, c| {
                    if gx < w && gy < h {
                        rgba[((gy * w + gx) * 4 + 3) as usize] = (c.clamp(0.0, 1.0) * 255.0) as u8;
                    }
                });
                uploads.push(Upload { x, y, w, h, rgba });
                let a = ATLAS as f32;
                g.uv = [x as f32 / a, y as f32 / a, (x + w) as f32 / a, (y + h) as f32 / a];
                g.w = w as f32;
                g.h = h as f32;
                g.left = b.min.x;
                g.top = b.min.y;
            }
        }
        self.cache.insert((font as u8, ch, px), Some(g));
        Some(g)
    }

    pub fn measure(&mut self, kind: FontKind, px: f32, s: &str) -> f32 {
        let size = px.round().max(4.0);
        s.chars()
            .filter(|c| !c.is_control())
            .map(|ch| {
                let f = self.font_for(kind, ch);
                self.advance(f, ch, size)
            })
            .sum()
    }

    /// Text with its top-left at (x, y). Returns (width, new glyphs to upload).
    #[allow(clippy::too_many_arguments)]
    pub fn layout(&mut self, b: &mut Batch, kind: FontKind, px: f32, x: f32, y: f32, c: Color, s: &str, max_w: Option<f32>) -> (f32, Vec<Upload>) {
        if self.full {
            self.cache.clear();
            self.shelf_x = 1;
            self.shelf_y = 1;
            self.shelf_h = 0;
            self.full = false;
        }
        let size = px.round().max(4.0) as u16;
        let mut uploads = Vec::new();
        let base = &self.fonts[kind_index(kind)];
        let baseline = (y + base.as_scaled(scale_for(base, size as f32)).ascent()).round();
        let mut text: Vec<char> = s.chars().filter(|c| !c.is_control()).collect();
        if let Some(max) = max_w {
            if self.measure(kind, px, s) > max {
                let ell = self.measure(kind, px, "…");
                let mut w = 0.0;
                let mut cut = 0;
                for (i, &ch) in text.iter().enumerate() {
                    let f = self.font_for(kind, ch);
                    let a = self.advance(f, ch, size as f32);
                    if w + a + ell > max {
                        cut = i;
                        break;
                    }
                    w += a;
                }
                text.truncate(cut);
                text.push('…');
            }
        }
        let mut pen = x.round();
        for ch in text {
            let f = self.font_for(kind, ch);
            let Some(g) = self.glyph(f, ch, size, &mut uploads) else { continue };
            if g.w > 0.0 {
                b.glyph(Rect::new((pen + g.left).round(), (baseline + g.top).round(), g.w, g.h), g.uv, c);
            }
            pen += g.advance;
        }
        (pen - x.round(), uploads)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn measures_and_lays_out_without_loading_fallbacks() {
        let mut t = Text::new();
        let mut b = Batch::default();
        let (w, up) = t.layout(&mut b, FontKind::Body, 16.0, 0.0, 0.0, Color::WHITE, "Neon Rain", None);
        assert!(w > 50.0 && w < 120.0, "{w}");
        assert!(!up.is_empty());
        assert!(t.fallbacks.iter().all(|f| matches!(f.1, Slot::NotTried)));
        // cut to a width, with an ellipsis
        let (w2, _) = t.layout(&mut b, FontKind::Body, 16.0, 0.0, 0.0, Color::WHITE, "A very long song title indeed", Some(80.0));
        assert!(w2 <= 80.5, "{w2}");
    }
}
