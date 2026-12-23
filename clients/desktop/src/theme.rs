//! The web UI's dark palettes (plsync/web/static/css/theme.css), so the
//! player looks like the rest of plsync.

use crate::gfx::{Color, Palette};

#[derive(Debug, Clone, Copy)]
pub struct Theme {
    pub name: &'static str,
    pub bg: Color,
    pub card: Color,
    pub secondary: Color,
    pub primary: Color,
    pub fg: Color,
    pub muted: Color,
    pub faint: Color,
    pub border: Color,
    pub ok: Color,
    pub bad: Color,
    pub warn: Color,
}

#[allow(clippy::too_many_arguments)]
const fn t(name: &'static str, bg: u32, card: u32, sec: u32, primary: u32, fg: u32, muted: u32, faint: u32, border: u32) -> Theme {
    Theme {
        name,
        bg: Color::hex(bg),
        card: Color::hex(card),
        secondary: Color::hex(sec),
        primary: Color::hex(primary),
        fg: Color::hex(fg),
        muted: Color::hex(muted),
        faint: Color::hex(faint),
        border: Color::hex(border),
        ok: Color::hex(0x4ade80),
        bad: Color::hex(0xf87171),
        warn: Color::hex(0xfbbf24),
    }
}

pub const THEMES: [Theme; 6] = [
    t("mono", 0x0a0a0a, 0x121212, 0x1c1c1e, 0xffffff, 0xededed, 0xa3a3a3, 0x737373, 0x262626),
    t("amber", 0x0c0a06, 0x15110a, 0x221b10, 0xffb000, 0xf5dca8, 0xc4a56b, 0x8f7748, 0x362a17),
    t("emerald", 0x050b08, 0x0b130f, 0x12201a, 0x34d399, 0xcdeee0, 0x8cbfa8, 0x5d8a76, 0x1b2e25),
    t("nord", 0x242933, 0x2e3440, 0x3b4252, 0xd8dee9, 0xe5e9f0, 0xb4bccb, 0x8a93a5, 0x434c5e),
    t("sepia", 0x16120e, 0x1f1a14, 0x2a231b, 0xead7b7, 0xeadfcb, 0xb9a88c, 0x857761, 0x3a3025),
    t("blossom", 0x140d10, 0x1d1317, 0x2a1c22, 0xf6b3c8, 0xf3dfe6, 0xc69fad, 0x8f6d7a, 0x3a2830),
];

impl Theme {
    pub fn by_name(name: &str) -> Theme {
        THEMES.iter().copied().find(|t| t.name == name).unwrap_or(THEMES[0])
    }

    pub fn next(&self) -> Theme {
        let i = THEMES.iter().position(|t| t.name == self.name).unwrap_or(0);
        THEMES[(i + 1) % THEMES.len()]
    }

    pub fn palette(&self) -> Palette {
        // mono: soft silver ribbons; the others glow in their own colour
        let accent = if self.name == "mono" { Color::hex(0xb8c4d0) } else { self.primary };
        Palette { bg: self.bg, card: self.card.mix(self.secondary, 0.6), accent }
    }
}
