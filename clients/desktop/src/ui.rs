//! Drawing: the console shell. Sizes are "design units" for a 720-px-high
//! window, scaled with it; pixel art is drawn at whole multiples so it stays crisp.

use crate::app::{mmss, verdict_text, App, Cat, Cover, Hit, Item, Overlay, Setting, CATS, WRONG_ROWS};
use crate::assets::Assets;
use crate::gfx::{Batch, Color, Gfx, Rect};
use crate::jobs::Job;
use crate::text::FontKind::{self, Body, Bold, Display};
use crate::theme::Theme;
use crate::vis::VisMode;

pub struct Cx<'a> {
    pub g: &'a mut Gfx,
    pub b: &'a mut Batch,
    pub a: &'a Assets,
    pub th: Theme,
    pub s: f32,
    pub w: f32,
    pub h: f32,
    pub t: f32,
}

impl Cx<'_> {
    fn u(&self, v: f32) -> f32 {
        v * self.s
    }

    #[allow(clippy::too_many_arguments)]
    fn text(&mut self, f: FontKind, size: f32, x: f32, y: f32, c: Color, s: &str, max: Option<f32>) -> f32 {
        self.g.text(self.b, f, size * self.s, x, y, c, s, max)
    }

    fn measure(&mut self, f: FontKind, size: f32, s: &str) -> f32 {
        self.g.measure(f, size * self.s, s)
    }

    /// A pixel-art size near `want` design units: 16 px times a whole number.
    fn px16(&self, want: f32) -> f32 {
        (want * self.s / 16.0).round().max(1.0) * 16.0
    }

    fn icon(&mut self, name: &str, x: f32, y: f32, size: f32, tint: Color) {
        self.a.icon(self.b, name, x, y, size, tint, false);
    }

    /// Words wrapped to `max_w`.
    fn wrap(&mut self, f: FontKind, size: f32, text: &str, max_w: f32) -> Vec<String> {
        let mut lines = Vec::new();
        let mut cur = String::new();
        for word in text.split_whitespace() {
            let cand = if cur.is_empty() { word.to_string() } else { format!("{cur} {word}") };
            if !cur.is_empty() && self.measure(f, size, &cand) > max_w {
                lines.push(std::mem::replace(&mut cur, word.to_string()));
            } else {
                cur = cand;
            }
        }
        if !cur.is_empty() {
            lines.push(cur);
        }
        lines
    }

    /// Wrapped text; returns the height used.
    #[allow(clippy::too_many_arguments)]
    fn para(&mut self, f: FontKind, size: f32, x: f32, y: f32, c: Color, text: &str, max_w: f32, max_lines: usize) -> f32 {
        let lh = self.u(size * 1.45);
        let mut lines = self.wrap(f, size, text, max_w);
        if lines.len() > max_lines {
            lines.truncate(max_lines);
            if let Some(l) = lines.last_mut() {
                l.push('…');
            }
        }
        for (i, l) in lines.iter().enumerate() {
            self.text(f, size, x, y + i as f32 * lh, c, l, Some(max_w));
        }
        lines.len() as f32 * lh
    }

    /// A small pill with a label; returns its width.
    fn badge(&mut self, x: f32, y: f32, text: &str, c: Color, filled: bool) -> f32 {
        let tw = self.measure(Display, 9.0, text);
        let r = Rect::new(x, y, tw + self.u(14.0), self.u(18.0));
        if filled {
            self.b.round(r, r.h / 2.0, c.alpha(0.9));
            self.text(Display, 9.0, x + self.u(7.0), y + self.u(4.5), self.th.bg, text, None);
        } else {
            self.b.round(r, r.h / 2.0, c.alpha(0.16));
            self.text(Display, 9.0, x + self.u(7.0), y + self.u(4.5), c, text, None);
        }
        r.w
    }
}

struct Layout {
    left: f32,
    items_w: f32,
    top: f32,
    bottom: f32,
    bar_h: f32,
    detail: Rect,
}

fn layout(cx: &Cx) -> Layout {
    let bar_h = cx.u(84.0);
    let left = (cx.w * 0.07).max(cx.u(36.0));
    let items_w = (cx.w * 0.36).clamp(cx.u(300.0), cx.u(500.0));
    let top = cx.u(196.0);
    let bottom = cx.h - bar_h - cx.u(14.0);
    let dx = left + items_w + cx.u(48.0);
    let detail = Rect::new(dx, top, (cx.w - dx - cx.u(48.0)).max(0.0), (bottom - top - cx.u(96.0)).max(0.0));
    Layout { left, items_w, top, bottom, bar_h, detail }
}

/// A made-up pixel cover for songs without art: a symmetric pattern from the name.
fn placeholder(cx: &mut Cx, name: &str, r: Rect, radius: f32) {
    const TINTS: [u32; 8] = [0x6d5dfc, 0xe0607e, 0x3fb68b, 0xe6a23c, 0x4aa3df, 0xb86bd6, 0xd9704a, 0x5fb3b3];
    let h = name.bytes().fold(5381u32, |h, c| h.wrapping_mul(33) ^ c as u32);
    let c = Color::hex(TINTS[(h % 8) as usize]).mix(cx.th.card, 0.5);
    cx.b.round(r, radius, c);
    let cell = (r.w / 6.0).floor().max(1.0);
    let x0 = r.x + (r.w - cell * 4.0) / 2.0;
    let y0 = r.y + (r.h - cell * 4.0) / 2.0;
    let light = c.mix(Color::WHITE, 0.3);
    for i in 0..8u32 {
        if (h >> (i + 3)) & 1 == 1 {
            let (gx, gy) = ((i % 2) as f32, (i / 2) as f32);
            cx.b.rect(Rect::new(x0 + gx * cell, y0 + gy * cell, cell, cell), light);
            cx.b.rect(Rect::new(x0 + (3.0 - gx) * cell, y0 + gy * cell, cell, cell), light);
        }
    }
}

struct Row {
    text: String,
    enabled: bool,
    check: bool,
    /// A text field: (label, value, secret).
    field: Option<(String, String, bool)>,
}

impl Row {
    fn new(text: impl Into<String>) -> Row {
        Row { text: text.into(), enabled: true, check: false, field: None }
    }
}

impl App {
    pub(crate) fn draw(&mut self, g: &mut Gfx, b: &mut Batch, a: &Assets) {
        let (w, h) = g.size();
        let s = (h / 720.0).min(w / 1100.0).max(0.55);
        let mut cx = Cx { g, b, a, th: self.theme, s, w, h, t: self.time() };
        if self.boot_active() {
            self.draw_boot(&mut cx);
            return;
        }
        if self.vis_full {
            self.draw_vis_full(&mut cx);
            self.draw_toasts(&mut cx);
            self.draw_overlay(&mut cx);
            return;
        }
        self.draw_top(&mut cx);
        self.draw_cats(&mut cx);
        self.draw_items(&mut cx);
        if self.blade_anim < 1.0 {
            self.draw_detail(&mut cx);
        }
        self.draw_blade(&mut cx);
        self.draw_bar(&mut cx);
        self.draw_mascot(&mut cx);
        self.draw_toasts(&mut cx);
        self.draw_overlay(&mut cx);
    }

    /// Cover art if there is some (fetched on first sight), else a pixel pattern.
    fn cover(&mut self, cx: &mut Cx, id: Option<&str>, name: &str, r: Rect, radius: f32) {
        if let Some(id) = id {
            match self.covers.get(id) {
                Some(Cover::Ready(tex)) => {
                    cx.b.image_round(*tex, r, radius, Color::WHITE);
                    return;
                }
                Some(_) => {}
                None => {
                    self.covers.insert(id.to_string(), Cover::Loading);
                    self.jobs.run(Job::Cover(id.to_string()));
                }
            }
        }
        placeholder(cx, name, r, radius);
    }

    fn draw_boot(&mut self, cx: &mut Cx) {
        let t = cx.t;
        let p = (t / self.boot_end.max(0.01)).clamp(0.0, 1.0);
        let k = (4.0 * cx.s).round().max(2.0);
        let size = 48.0 * k;
        let hop = ((t * 3.4).sin().abs() * 3.0).round() * k * (1.0 - p);
        let x = ((cx.w - size) / 2.0).round();
        let y = (cx.h * 0.40 - size / 2.0 - hop).round();
        cx.a.mascot(cx.b, if p < 0.75 { "success" } else { "idle" }, t, Rect::new(x, y, size, size), false);
        let word = "plsync";
        let n = (((t - 0.15) / 0.09).max(0.0) as usize).min(word.len());
        let fw = cx.measure(Display, 44.0, word);
        let ty = y + size + cx.u(14.0);
        cx.text(Display, 44.0, (cx.w - fw) / 2.0, ty, cx.th.primary, &word[..n], None);
        if t > 0.75 {
            let a = ((t - 0.75) * 3.0).min(1.0);
            let sw = cx.measure(Body, 15.0, "player");
            cx.text(Body, 15.0, (cx.w - sw) / 2.0, ty + cx.u(60.0), cx.th.muted.alpha(a), "player", None);
        }
        // a row of pixel blocks filling up
        let blocks = 12;
        let bw = cx.u(10.0).round();
        let gap = cx.u(4.0).round();
        let total = blocks as f32 * (bw + gap) - gap;
        let bx = ((cx.w - total) / 2.0).round();
        let by = (cx.h * 0.86).round();
        for i in 0..blocks {
            let on = (p * blocks as f32) > i as f32;
            let c = if on { cx.th.primary } else { cx.th.border };
            cx.b.rect(Rect::new(bx + i as f32 * (bw + gap), by, bw, bw), c);
        }
    }

    fn draw_top(&mut self, cx: &mut Cx) {
        let l = layout(cx);
        let y = cx.u(26.0);
        let lw = cx.text(Display, 20.0, l.left, y, cx.th.primary, "plsync", None);
        let pw = cx.text(Body, 14.0, l.left + lw + cx.u(10.0), y + cx.u(4.0), cx.th.muted, "player", None);
        let mut bx = l.left + lw + pw + cx.u(22.0);
        if self.demo {
            bx += cx.badge(bx, y + cx.u(2.0), "DEMO", cx.th.warn, false) + cx.u(8.0);
        }
        if self.ps.output.starts_with("Exclusive") && self.ps.playing {
            cx.badge(bx, y + cx.u(2.0), "EXCLUSIVE", cx.th.primary, false);
        }
        let (hh, mm) = crate::sys::local_time();
        let clock = format!("{hh:02}:{mm:02}");
        let cw = cx.measure(Display, 18.0, &clock);
        let right = cx.w - cx.u(48.0);
        cx.text(Display, 18.0, right - cw, y - cx.u(1.0), cx.th.fg, &clock, None);
        let help = "F1 keys";
        let hw = cx.measure(Body, 12.0, help);
        cx.text(Body, 12.0, right - cw - hw - cx.u(20.0), y + cx.u(4.0), cx.th.faint, help, None);
    }

    fn draw_cats(&mut self, cx: &mut Cx) {
        let l = layout(cx);
        let cy = cx.u(116.0);
        let spacing = cx.u(124.0);
        for (i, c) in CATS.iter().enumerate() {
            let d = i as f32 - self.cat_anim;
            let x = (l.left + d * spacing).round();
            if x < -cx.u(120.0) || x > cx.w + cx.u(40.0) {
                continue;
            }
            let sel = i == self.cat;
            let size = if sel { cx.px16(48.0) } else { cx.px16(32.0) };
            let alpha = if d < -0.5 { 0.22 } else if sel { 1.0 } else { 0.5 };
            let tint = if sel { cx.th.fg } else { cx.th.fg.alpha(alpha) };
            let iy = (cy - size / 2.0).round();
            if sel {
                let glow = Rect::new(x - cx.u(10.0), iy - cx.u(10.0), size + cx.u(20.0), size + cx.u(20.0));
                cx.b.round(glow, cx.u(14.0), cx.th.primary.alpha(0.10));
            }
            cx.icon(c.icon(), x, iy, size, tint);
            if sel {
                cx.text(Display, 12.0, x, cy + size / 2.0 + cx.u(12.0), cx.th.fg, c.label(), None);
            }
            self.hits.push((Rect::new(x - cx.u(12.0), cy - cx.u(40.0), size + cx.u(24.0), cx.u(84.0)), Hit::Cat(i)));
        }
    }

    fn draw_items(&mut self, cx: &mut Cx) {
        let l = layout(cx);
        let items = self.items(CATS[self.cat]);
        let n = items.len();
        if n == 0 {
            return;
        }
        let row_h = cx.u(60.0);
        let sel = self.sel[self.cat].min(n - 1);
        self.sel[self.cat] = sel;
        let view_h = l.bottom - l.top;
        let rows = (view_h / row_h).floor().max(1.0);
        let sc = &mut self.scroll[self.cat];
        let mut target = *sc;
        if (sel as f32) < target + 1.0 {
            target = sel as f32 - 1.0;
        }
        if (sel as f32) > target + rows - 2.0 {
            target = sel as f32 - rows + 2.0;
        }
        target = target.clamp(0.0, (n as f32 - rows).max(0.0));
        *sc += (target - *sc) * 0.3;
        if (target - *sc).abs() < 0.01 {
            *sc = target;
        } else {
            self.busy_until = self.busy_until.max(cx.t + 0.05);
        }
        let sc = *sc;
        let dim = self.blade.is_some();
        let clip = Rect::new(0.0, l.top - cx.u(4.0), l.left + l.items_w + cx.u(24.0), view_h + cx.u(8.0));
        cx.b.set_clip(Some(clip));
        let first = sc.floor().max(0.0) as usize;
        let last = ((sc + rows + 1.0).ceil() as usize).min(n);
        for (i, item) in items.iter().enumerate().take(last).skip(first) {
            let y = (l.top + (i as f32 - sc) * row_h).round();
            let r = Rect::new(l.left - cx.u(12.0), y, l.items_w, row_h - cx.u(6.0));
            self.draw_row(cx, item, r, i == sel && !dim, if dim { 0.4 } else { 1.0 });
            self.hits.push((r, Hit::Item(i)));
        }
        cx.b.set_clip(None);
        if n as f32 > rows {
            let txt = format!("{} / {n}", sel + 1);
            let w = cx.measure(Body, 11.0, &txt);
            cx.text(Body, 11.0, l.left + l.items_w - w - cx.u(16.0), l.top - cx.u(22.0), cx.th.faint, &txt, None);
        }
    }

    fn draw_row(&mut self, cx: &mut Cx, it: &Item, r: Rect, selected: bool, alpha: f32) {
        if selected {
            cx.b.round(r, cx.u(8.0), cx.th.card.mix(cx.th.secondary, 0.6).alpha(0.94));
            cx.b.rect(Rect::new(r.x, r.y + cx.u(12.0), cx.u(3.0).round(), r.h - cx.u(24.0)), cx.th.primary);
        }
        let ts = (r.h - cx.u(10.0)).round();
        let tr = Rect::new((r.x + cx.u(12.0)).round(), (r.y + (r.h - ts) / 2.0).round(), ts, ts);
        let is_field = it.act == crate::app::Act::SearchField;
        if it.cover.is_some() || it.icon == "grid" {
            self.cover(cx, it.cover.as_deref(), &it.title, tr, cx.u(4.0));
        } else {
            cx.b.round(tr, cx.u(6.0), cx.th.secondary.alpha(0.8 * alpha));
            let isz = cx.px16(24.0).min(ts);
            cx.icon(it.icon, tr.x + (ts - isz) / 2.0, tr.y + (ts - isz) / 2.0, isz, cx.th.fg.alpha(if selected { 1.0 } else { 0.75 * alpha }));
        }
        let tx = tr.right() + cx.u(14.0);
        let mut right = r.right() - cx.u(12.0);
        if let Some(bd) = &it.badge {
            if !bd.is_empty() {
                let w = cx.measure(Display, 9.0, bd) + cx.u(14.0);
                let c = match bd.as_str() {
                    "On" | "connected" | "now" | "on" => cx.th.ok,
                    "demo" | "paused" => cx.th.warn,
                    _ => cx.th.primary,
                };
                cx.badge(right - w, r.y + (r.h - cx.u(18.0)) / 2.0, bd, c.alpha(alpha), false);
                right -= w + cx.u(10.0);
            }
        }
        let max = (right - tx).max(cx.u(40.0));
        let title_c = if is_field && self.search.query.is_empty() { cx.th.faint } else { cx.th.fg.alpha(alpha) };
        let tw = cx.text(if selected { Bold } else { Body }, 15.5, tx, r.y + cx.u(9.0), title_c, &it.title, Some(max));
        if is_field && selected && (cx.t * 2.0) as i64 % 2 == 0 {
            let cxp = if self.search.query.is_empty() { tx } else { tx + tw + cx.u(2.0) };
            cx.b.rect(Rect::new(cxp, r.y + cx.u(9.0), cx.u(2.0).max(1.0), cx.u(18.0)), cx.th.primary);
        }
        cx.text(Body, 12.0, tx, r.y + cx.u(31.0), cx.th.muted.alpha(alpha), &it.sub, Some(max));
    }

    fn draw_detail(&mut self, cx: &mut Cx) {
        let l = layout(cx);
        let r = l.detail;
        if r.w < cx.u(220.0) || r.h < cx.u(120.0) {
            return;
        }
        match CATS[self.cat] {
            Cat::Playing => self.detail_playing(cx, r),
            Cat::Playlists | Cat::Albums | Cat::Discover | Cat::Search => self.detail_selected(cx, r),
            Cat::Visualizer => {
                let mode = VisMode::ALL[self.sel[self.cat].min(VisMode::ALL.len() - 1)];
                let card = Rect::new(r.x, r.y, r.w, (r.h - cx.u(30.0)).max(cx.u(60.0)));
                cx.b.round(card, cx.u(10.0), cx.th.card.alpha(0.55));
                let inner = card.inset(cx.u(12.0));
                self.vis.draw(mode, cx.b, inner, &cx.th, cx.a, cx.t, cx.s);
                if !self.ps.playing {
                    let msg = "Play something to see it move";
                    let w = cx.measure(Body, 14.0, msg);
                    cx.text(Body, 14.0, card.x + (card.w - w) / 2.0, card.y + card.h / 2.0 - cx.u(8.0), cx.th.faint, msg, None);
                }
                cx.text(Body, 12.0, r.x, card.bottom() + cx.u(10.0), cx.th.faint, "Enter: full screen · V anywhere", None);
            }
            Cat::Soulseek => self.detail_stats(cx, r),
            Cat::Settings => self.detail_setting(cx, r),
        }
    }

    fn detail_playing(&mut self, cx: &mut Cx, r: Rect) {
        let Some((_, song)) = self.now.clone() else {
            cx.text(Bold, 22.0, r.x, r.y + cx.u(8.0), cx.th.fg, "Nothing playing yet", Some(r.w));
            cx.para(Body, 14.0, r.x, r.y + cx.u(44.0), cx.th.muted, "Open a playlist or an album and press Enter. Space plays and pauses, N and P skip, Shift + arrows seek.", r.w.min(cx.u(420.0)), 4);
            return;
        };
        let cs = (r.h * 0.7).min(r.w * 0.45).min(cx.u(300.0)).round();
        self.cover(cx, song.cover_art.as_deref(), &song.album, Rect::new(r.x, r.y, cs, cs), cx.u(8.0));
        let (tx, tw, mut y) = if r.w - cs > cx.u(220.0) { (r.x + cs + cx.u(26.0), r.w - cs - cx.u(26.0), r.y + cx.u(6.0)) } else { (r.x, r.w, r.y + cs + cx.u(14.0)) };
        y += cx.para(Bold, 22.0, tx, y, cx.th.fg, &song.title, tw, 2) + cx.u(4.0);
        cx.text(Body, 15.0, tx, y, cx.th.muted, &song.artist, Some(tw));
        y += cx.u(24.0);
        cx.text(Body, 13.0, tx, y, cx.th.faint, &song.album, Some(tw));
        y += cx.u(34.0);
        let fmt = if self.ps.format.is_empty() { song.quality() } else { self.ps.format.clone() };
        let bw = cx.badge(tx, y, &fmt, cx.th.primary, false);
        if !self.ps.output.is_empty() {
            let out = self.ps.output.to_uppercase();
            cx.badge(tx + bw + cx.u(8.0), y, &out, if self.ps.output.starts_with("Exclusive") { cx.th.ok } else { cx.th.muted }, false);
        }
        y += cx.u(32.0);
        if let Some(m) = self.marks.get(&song.id).cloned() {
            if let Some(why) = &m.suspect {
                y += cx.para(Body, 12.5, tx, y, cx.th.warn, &format!("Maybe the wrong song: {why}. Tab → Wrong song…"), tw, 3) + cx.u(6.0);
            }
            if m.can_keep() {
                y += cx.para(Body, 12.5, tx, y, cx.th.primary, "From Discover: it leaves with the next rotation. Tab → Keep, or save it to a playlist.", tw, 3) + cx.u(6.0);
            } else if m.kept {
                cx.text(Body, 12.5, tx, y, cx.th.ok, "Kept: it stays in your library.", Some(tw));
                y += cx.u(22.0);
            }
        }
        if self.queue.current_index().is_some() {
            let up = self.queue.upcoming_indices(10_000).len();
            let mode = format!(
                "{} to come{}{} · {}",
                up,
                if self.queue.shuffle() { " · shuffle" } else { "" },
                match self.queue.repeat {
                    plsync_core::queue::Repeat::Off => "",
                    plsync_core::queue::Repeat::All => " · repeat",
                    plsync_core::queue::Repeat::One => " · repeat one",
                },
                self.queue.source
            );
            cx.text(Body, 12.0, tx, y, cx.th.faint, &mode, Some(tw));
        }
    }

    fn detail_selected(&mut self, cx: &mut Cx, r: Rect) {
        let items = self.items(CATS[self.cat]);
        let Some(it) = items.get(self.sel[self.cat]) else { return };
        let cs = (r.h * 0.62).min(r.w * 0.5).min(cx.u(250.0)).round();
        let cr = Rect::new(r.x, r.y, cs, cs);
        if it.cover.is_some() || it.icon == "grid" || it.icon == "playlist" || it.icon == "check" {
            self.cover(cx, it.cover.as_deref(), &it.title, cr, cx.u(8.0));
        } else {
            cx.b.round(cr, cx.u(10.0), cx.th.secondary.alpha(0.6));
            let isz = cx.px16(cs * 0.4 / cx.s);
            cx.icon(it.icon, cr.x + (cs - isz) / 2.0, cr.y + (cs - isz) / 2.0, isz, cx.th.fg.alpha(0.8));
        }
        let (tx, tw, mut y) = if r.w - cs > cx.u(220.0) { (r.x + cs + cx.u(24.0), r.w - cs - cx.u(24.0), r.y + cx.u(4.0)) } else { (r.x, r.w, r.y + cs + cx.u(12.0)) };
        let title = if it.act == crate::app::Act::SearchField { "Search" } else { &it.title };
        y += cx.para(Bold, 21.0, tx, y, cx.th.fg, title, tw, 3) + cx.u(4.0);
        y += cx.para(Body, 13.5, tx, y, cx.th.muted, &it.sub, tw, 2) + cx.u(16.0);
        let note = match (CATS[self.cat], &it.act) {
            (Cat::Discover, _) => "Discover songs come and go each week. Save one to any of your playlists, or press Tab → Keep, and plsync keeps it for good: it joins your library and is never deleted.",
            (Cat::Search, crate::app::Act::SearchField) => "Type: results come as you go. Enter searches now, ↓ walks the results.",
            (Cat::Search, _) => "Enter plays from here · Tab for save, keep and the rest",
            (_, crate::app::Act::Playlist(_)) | (_, crate::app::Act::Album(_)) => "Enter opens it · Space plays",
            _ => "",
        };
        if !note.is_empty() {
            cx.para(Body, 13.0, tx, y, cx.th.fg.alpha(0.7), note, tw.min(cx.u(440.0)), 6);
        }
    }

    fn detail_stats(&mut self, cx: &mut Cx, r: Rect) {
        let Some(st) = self.stats.clone() else {
            let msg = if self.has_plsync() { "Asking plsync for your Soulseek numbers…" } else { "Connect plsync (Settings) to see what you give and take on Soulseek." };
            cx.para(Body, 14.0, r.x, r.y, cx.th.muted, msg, r.w.min(cx.u(420.0)), 4);
            return;
        };
        let cols = [
            ("GIVEN", st.uploaded.to_string()),
            ("TAKEN", st.downloaded.to_string()),
            ("RATIO", st.ratio.map(|x| format!("{x:.2}")).unwrap_or_else(|| "–".into())),
        ];
        let cw = (r.w / 3.0).min(cx.u(180.0));
        for (i, (label, value)) in cols.iter().enumerate() {
            let x = r.x + i as f32 * cw;
            let c = if i == 2 {
                match st.verdict.as_str() {
                    "praise" | "fair" => cx.th.ok,
                    "nudge" => cx.th.warn,
                    "leech" => cx.th.bad,
                    _ => cx.th.fg,
                }
            } else {
                cx.th.fg
            };
            cx.text(Display, 30.0, x, r.y, c, value, Some(cw - cx.u(10.0)));
            cx.text(Display, 9.0, x, r.y + cx.u(44.0), cx.th.faint, label, None);
        }
        let mut y = r.y + cx.u(76.0);
        cx.text(Body, 13.5, r.x, y, cx.th.muted, verdict_text(&st.verdict), Some(r.w));
        y += cx.u(34.0);
        if !st.top_shared.is_empty() {
            cx.text(Display, 10.0, r.x, y, cx.th.faint, "MOST SHARED", None);
            y += cx.u(22.0);
            for ts in st.top_shared.iter().take(4) {
                let n = format!("{}×", ts.times);
                let nw = cx.measure(Body, 13.0, &n);
                cx.text(Body, 13.0, r.x, y, cx.th.fg, &ts.name, Some(r.w - nw - cx.u(20.0)));
                cx.text(Body, 13.0, r.x + r.w - nw, y, cx.th.muted, &n, None);
                y += cx.u(22.0);
            }
            y += cx.u(10.0);
        }
        if !st.top_peers.is_empty() && y + cx.u(60.0) < r.bottom() {
            cx.text(Display, 10.0, r.x, y, cx.th.faint, "YOU TOOK MOST FROM", None);
            y += cx.u(22.0);
            for p in st.top_peers.iter().take(3) {
                cx.text(Body, 13.0, r.x, y, cx.th.fg, &format!("{} · {} songs", p.user, p.songs), Some(r.w));
                y += cx.u(22.0);
            }
        }
    }

    fn detail_setting(&mut self, cx: &mut Cx, r: Rect) {
        let items = self.items(Cat::Settings);
        let Some(crate::app::Act::Set(s)) = items.get(self.sel[self.cat]).map(|i| i.act.clone()) else { return };
        let title = items[self.sel[self.cat]].title.clone();
        let tw = r.w.min(cx.u(460.0));
        let mut y = r.y;
        y += cx.para(Bold, 21.0, r.x, y, cx.th.fg, &title, tw, 2) + cx.u(10.0);
        let text: String = match s {
            Setting::Navidrome => "Your music server. The player streams from it, and playlists stay in step with it. Enter connects a server.".into(),
            Setting::Plsync => "Optional. With plsync connected you can keep Discover songs, report a wrong song (plsync searches Soulseek again) and see your Soulseek give and take.".into(),
            Setting::Theme => "Six palettes, the same as plsync's web UI. Enter (or T anywhere) switches.".into(),
            Setting::Exclusive => format!(
                "WASAPI exclusive mode: no Windows mixer and no resampling, so the file's own bit depth and rate reach your DAC. Other apps go quiet while it's on.{}",
                if self.ps.output.is_empty() { String::new() } else { format!("\n\nNow: {}", self.ps.output) }
            ),
            Setting::ExclusiveFullscreen => "Switch to exclusive audio whenever the window is fullscreen, and back to shared when it isn't.".into(),
            Setting::ReplayGain => "Album keeps each album's own dynamics, track evens out every song, off plays the files as they are.".into(),
            Setting::Quality => "Original streams the files as they are: lossless stays lossless. A limit makes Navidrome send MP3 at that bitrate, for slow connections.".into(),
            Setting::Mascot => "C-90 comments on what happens. Its stance on leeching stays: plsync decides when it speaks up, and you can silence it there once it has.".into(),
            Setting::Fullscreen => "Console mode. F11 or Alt+Enter switches, so does the gamepad's guide button.".into(),
            Setting::About => {
                let (ws, private) = crate::sys::memory_mb();
                format!(
                    "plsync-player {}\nGraphics: {}\nAudio: {}\nMemory: {:.0} MB in use ({:.0} MB private)\n\nFree software (GPL-3.0). Fonts: Geist Mono and Silkscreen (OFL).",
                    plsync_core::VERSION,
                    cx.g.adapter_name,
                    if self.ps.output.is_empty() { "idle".to_string() } else { self.ps.output.clone() },
                    ws,
                    private
                )
            }
        };
        for para in text.split('\n') {
            if para.is_empty() {
                y += cx.u(10.0);
                continue;
            }
            y += cx.para(Body, 13.5, r.x, y, cx.th.fg.alpha(0.8), para, tw, 8);
        }
    }

    fn draw_blade(&mut self, cx: &mut Cx) {
        let Some(mut bl) = self.blade.take() else { return };
        let l = layout(cx);
        let ease = 1.0 - (1.0 - self.blade_anim).powi(3);
        let x0 = (cx.w * 0.40 + cx.w * 0.60 * (1.0 - ease)).round();
        let r = Rect::new(x0, cx.u(64.0), cx.w - x0, cx.h - l.bar_h - cx.u(64.0));
        cx.b.rect(r, cx.th.bg.mix(cx.th.card, 0.55).alpha(0.95));
        cx.b.rect(Rect::new(x0, r.y, cx.u(2.0).max(1.0), r.h), cx.th.primary.alpha(0.5));
        let pad = cx.u(32.0);
        let cs = cx.u(96.0).round();
        self.cover(cx, bl.cover.as_deref(), &bl.title, Rect::new(x0 + pad, r.y + cx.u(22.0), cs, cs), cx.u(6.0));
        let tx = x0 + pad + cs + cx.u(20.0);
        let tw = r.right() - tx - pad;
        cx.text(Bold, 21.0, tx, r.y + cx.u(30.0), cx.th.fg, &bl.title, Some(tw));
        cx.text(Body, 13.0, tx, r.y + cx.u(60.0), cx.th.muted, &bl.sub, Some(tw));
        if bl.discover {
            cx.text(Body, 12.0, tx, r.y + cx.u(84.0), cx.th.primary, "Changes every week. Save a song (or Tab → Keep) to keep it.", Some(tw));
        } else if bl.loading {
            let dots = ".".repeat(1 + (cx.t * 3.0) as usize % 3);
            cx.text(Body, 12.0, tx, r.y + cx.u(84.0), cx.th.faint, &format!("Loading{dots}"), None);
        }
        let back = "← Back";
        let bw = cx.measure(Body, 12.0, back);
        cx.text(Body, 12.0, r.right() - pad - bw, r.y + cx.u(14.0), cx.th.faint, back, None);
        self.hits.push((Rect::new(r.right() - pad - bw - cx.u(8.0), r.y + cx.u(6.0), bw + cx.u(16.0), cx.u(28.0)), Hit::CloseBlade));

        let top = r.y + cx.u(140.0);
        let bottom = r.bottom() - cx.u(10.0);
        if let Some(e) = &bl.error {
            cx.para(Body, 14.0, x0 + pad, top, cx.th.bad, e, r.w - pad * 2.0, 4);
        } else if bl.songs.is_empty() && !bl.loading {
            cx.text(Body, 14.0, x0 + pad, top, cx.th.faint, "No songs here.", None);
        }
        let n = bl.songs.len();
        let row_h = cx.u(50.0);
        let rows = ((bottom - top) / row_h).floor().max(1.0);
        let sel = bl.sel.min(n.saturating_sub(1));
        let mut target = bl.scroll;
        if (sel as f32) < target + 1.0 {
            target = sel as f32 - 1.0;
        }
        if (sel as f32) > target + rows - 2.0 {
            target = sel as f32 - rows + 2.0;
        }
        target = target.clamp(0.0, (n as f32 - rows).max(0.0));
        bl.scroll += (target - bl.scroll) * 0.3;
        if (target - bl.scroll).abs() < 0.01 {
            bl.scroll = target;
        } else {
            self.busy_until = self.busy_until.max(cx.t + 0.05);
        }
        let now_id = self.now.as_ref().map(|n| n.1.id.clone());
        cx.b.set_clip(Some(Rect::new(x0, top - cx.u(4.0), r.w, bottom - top + cx.u(4.0))));
        let first = bl.scroll.floor().max(0.0) as usize;
        let last = ((bl.scroll + rows + 1.0).ceil() as usize).min(n);
        for i in first..last {
            let song = &bl.songs[i];
            let y = (top + (i as f32 - bl.scroll) * row_h).round();
            let rr = Rect::new(x0 + pad - cx.u(12.0), y, r.w - pad * 2.0 + cx.u(24.0), row_h - cx.u(4.0));
            let selected = i == sel;
            if selected {
                cx.b.round(rr, cx.u(8.0), cx.th.card.mix(cx.th.secondary, 0.7).alpha(0.95));
                cx.b.rect(Rect::new(rr.x, rr.y + cx.u(10.0), cx.u(3.0).round(), rr.h - cx.u(20.0)), cx.th.primary);
            }
            let ix = x0 + pad;
            if now_id.as_deref() == Some(song.id.as_str()) {
                // little bars dancing to the music
                let k = cx.u(3.0).round().max(2.0);
                for j in 0..3 {
                    let lv = if self.ps.playing && !self.ps.paused { self.vis.bands[4 + j * 12] } else { 0.2 };
                    let hgt = ((lv * 5.0).round().clamp(1.0, 5.0)) * k;
                    cx.b.rect(Rect::new(ix + j as f32 * k * 1.6, y + cx.u(26.0) - hgt, k, hgt), cx.th.primary);
                }
            } else {
                let num = song.track.filter(|_| bl.key.starts_with("al:")).map(|t| t as usize).unwrap_or(i + 1);
                cx.text(Body, 12.0, ix, y + cx.u(15.0), cx.th.faint, &num.to_string(), None);
            }
            let tx = ix + cx.u(36.0);
            let dur = mmss(song.duration as f64);
            let dw = cx.measure(Body, 12.0, &dur);
            let mut right = rr.right() - cx.u(14.0) - dw;
            cx.text(Body, 12.0, right, y + cx.u(15.0), cx.th.faint, &dur, None);
            right -= cx.u(12.0);
            let isz = cx.px16(16.0);
            if let Some(m) = self.marks.get(&song.id) {
                let mark = if m.suspect.is_some() {
                    Some(("failed", cx.th.warn))
                } else if m.kept {
                    Some(("check", cx.th.ok))
                } else if m.can_keep() {
                    Some(("discover", cx.th.primary))
                } else {
                    None
                };
                if let Some((icon, c)) = mark {
                    right -= isz;
                    cx.icon(icon, right, y + (row_h - cx.u(4.0) - isz) / 2.0, isz, c);
                    right -= cx.u(10.0);
                }
            }
            if song.is_starred() {
                let sw = cx.measure(Body, 13.0, "★");
                right -= sw;
                cx.text(Body, 13.0, right, y + cx.u(14.0), cx.th.warn, "★", None);
                right -= cx.u(10.0);
            }
            let max = (right - tx).max(cx.u(40.0));
            cx.text(if selected { Bold } else { Body }, 14.5, tx, y + cx.u(7.0), cx.th.fg, &song.title, Some(max));
            let sub = if bl.key.starts_with("al:") { song.artist.clone() } else { format!("{} · {}", song.artist, song.album) };
            cx.text(Body, 12.0, tx, y + cx.u(27.0), cx.th.muted, &sub, Some(max));
            self.hits.push((rr, Hit::Song(i)));
        }
        cx.b.set_clip(None);
        self.blade = Some(bl);
    }

    fn draw_bar(&mut self, cx: &mut Cx) {
        let l = layout(cx);
        let y = cx.h - l.bar_h;
        cx.b.rect(Rect::new(0.0, y, cx.w, l.bar_h), cx.th.bg.mix(cx.th.card, 0.7).alpha(0.94));
        cx.b.rect(Rect::new(0.0, y, cx.w, 1.0), cx.th.border);
        let Some((_, song)) = self.now.clone() else {
            cx.text(Body, 13.0, cx.u(28.0), y + cx.u(32.0), cx.th.faint, "Nothing playing · Enter on a song plays it · F1 shows the keys", Some(cx.w * 0.7));
            return;
        };
        let cs = cx.u(60.0).round();
        let cx0 = cx.u(24.0).round();
        self.cover(cx, song.cover_art.as_deref(), &song.album, Rect::new(cx0, y + (l.bar_h - cs) / 2.0, cs, cs), cx.u(4.0));
        let tx = cx0 + cs + cx.u(14.0);
        let tw = (cx.w * 0.30 - tx).max(cx.u(120.0));
        cx.text(Bold, 15.0, tx, y + cx.u(22.0), cx.th.fg, &song.title, Some(tw));
        cx.text(Body, 12.0, tx, y + cx.u(44.0), cx.th.muted, &format!("{} · {}", song.artist, song.album), Some(tw));

        // transport + progress in the middle
        let p0 = cx.w * 0.33;
        let p1 = cx.w * 0.67;
        let mid = (p0 + p1) / 2.0;
        let isz = cx.px16(24.0);
        let iy = (y + cx.u(14.0)).round();
        let ended = self.song_ended();
        let play_icon = if self.ps.paused || ended { "play" } else { "pause" };
        let fg = cx.th.fg;
        cx.a.icon(cx.b, "skip", (mid - isz * 2.2).round(), iy, isz, fg.alpha(0.75), true);
        cx.icon(play_icon, (mid - isz / 2.0).round(), iy, isz, fg);
        cx.icon("skip", (mid + isz * 1.2).round(), iy, isz, fg.alpha(0.75));
        self.hits.push((Rect::new(mid - isz * 2.4, iy - cx.u(4.0), isz * 1.4, isz + cx.u(8.0)), Hit::Prev));
        self.hits.push((Rect::new(mid - isz * 0.7, iy - cx.u(4.0), isz * 1.4, isz + cx.u(8.0)), Hit::PlayPause));
        self.hits.push((Rect::new(mid + isz, iy - cx.u(4.0), isz * 1.4, isz + cx.u(8.0)), Hit::Next));
        let dur = if self.ps.duration_s > 0.0 { self.ps.duration_s } else { song.duration as f64 };
        let pos = if ended { 0.0 } else { self.ps.pos_s.min(dur) };
        let by = y + cx.u(58.0);
        let bar = Rect::new(p0 + cx.u(44.0), by, p1 - p0 - cx.u(88.0), cx.u(4.0).max(2.0));
        cx.b.round(bar, bar.h / 2.0, cx.th.border);
        let f = if dur > 0.0 { (pos / dur) as f32 } else { 0.0 };
        if f > 0.0 {
            cx.b.round(Rect::new(bar.x, bar.y, (bar.w * f).max(bar.h), bar.h), bar.h / 2.0, cx.th.primary);
        }
        self.hits.push((Rect::new(bar.x, bar.y - cx.u(8.0), bar.w, bar.h + cx.u(16.0)), Hit::Seek));
        let left = if self.ps.buffering && !ended { "…".to_string() } else { mmss(pos) };
        cx.text(Body, 11.0, p0, by - cx.u(5.0), cx.th.faint, &left, None);
        let rt = mmss(dur);
        let rw = cx.measure(Body, 11.0, &rt);
        cx.text(Body, 11.0, p1 - rw, by - cx.u(5.0), cx.th.faint, &rt, None);

        // format, output, volume on the right (C-90 stands above it)
        let rx = p1 + cx.u(28.0);
        let rw = (cx.w - rx - cx.u(140.0)).max(cx.u(80.0));
        let fmt = if self.ps.format.is_empty() { song.quality() } else { self.ps.format.clone() };
        cx.text(Display, 10.0, rx, y + cx.u(22.0), cx.th.primary, &fmt, Some(rw));
        let vol = (self.player.volume() * 100.0).round();
        let line = if cx.t - self.vol_shown < 1.5 {
            format!("Volume {vol}%")
        } else if self.ps.output.is_empty() {
            format!("Vol {vol}%")
        } else {
            format!("{} · {vol}%", self.ps.output)
        };
        cx.text(Body, 11.5, rx, y + cx.u(42.0), cx.th.muted, &line, Some(rw));
    }

    fn draw_mascot(&mut self, cx: &mut Cx) {
        let l = layout(cx);
        let k = (2.0 * cx.s).round().max(1.0);
        let size = 48.0 * k;
        let x = (cx.w - size - cx.u(28.0)).round();
        let playing = self.ps.playing && !self.ps.paused;
        let hop = if playing { (self.vis.beat * 2.0).round() * k } else { 0.0 };
        let y = (cx.h - l.bar_h - size + 2.0 * k - hop).round();
        let tag = if let Some((_, _, tag)) = &self.mascot_say {
            *tag
        } else if self.ps.buffering && !self.song_ended() {
            "searching"
        } else if self.blade.as_ref().map(|b| b.loading).unwrap_or(false) || self.search.busy {
            "syncing"
        } else {
            "idle"
        };
        cx.a.mascot(cx.b, tag, cx.t, Rect::new(x, y, size, size), false);
        if let Some((text, _, _)) = self.mascot_say.clone().filter(|m| !m.0.is_empty()) {
            self.bubble(cx, &text, x - cx.u(6.0), y + size * 0.35);
        }
    }

    /// A speech bubble whose tail points right, at (right, bottom).
    fn bubble(&mut self, cx: &mut Cx, text: &str, right: f32, bottom: f32) {
        let max_w = cx.u(300.0).min(cx.w * 0.4);
        let lines = cx.wrap(Body, 13.0, text, max_w - cx.u(24.0));
        let lh = cx.u(19.0);
        let mut w: f32 = 0.0;
        for l in &lines {
            w = w.max(cx.measure(Body, 13.0, l));
        }
        let bw = (w + cx.u(26.0)).round();
        let bh = (lines.len() as f32 * lh + cx.u(18.0)).round();
        let r = Rect::new((right - bw - cx.u(10.0)).round(), (bottom - bh).round(), bw, bh);
        cx.b.round(Rect::new(r.x - 2.0, r.y - 2.0, r.w + 4.0, r.h + 4.0), cx.u(10.0), cx.th.border);
        cx.b.round(r, cx.u(9.0), cx.th.card.mix(cx.th.secondary, 0.5));
        // pixel tail
        let k = cx.u(3.0).round().max(2.0);
        for i in 0..3 {
            let fi = i as f32;
            cx.b.rect(Rect::new(r.right() + fi * k - 1.0, r.bottom() - cx.u(16.0) + fi * k, k, k * (3.0 - fi)), cx.th.card.mix(cx.th.secondary, 0.5));
        }
        for (i, l) in lines.iter().enumerate() {
            cx.text(Body, 13.0, r.x + cx.u(13.0), r.y + cx.u(9.0) + i as f32 * lh, cx.th.fg, l, None);
        }
    }

    fn draw_toasts(&mut self, cx: &mut Cx) {
        let base = cx.h - cx.u(84.0) - cx.u(18.0);
        let toasts: Vec<(String, bool, f32)> = self.toasts.iter().map(|t| (t.text.clone(), t.bad, t.at)).collect();
        for (i, (text, bad, at)) in toasts.iter().rev().enumerate() {
            let age = cx.t - at;
            let a = (age * 6.0).min(1.0) * ((4.0 - age) * 3.0).clamp(0.0, 1.0);
            let maxw = cx.w * 0.6;
            let tw = cx.measure(Body, 14.0, text).min(maxw) + cx.u(52.0);
            let th = cx.u(38.0);
            let y = (base - th - i as f32 * (th + cx.u(8.0)) + (1.0 - (age * 6.0).min(1.0)) * cx.u(10.0)).round();
            let x = ((cx.w - tw) / 2.0).round();
            let r = Rect::new(x, y, tw, th);
            let edge = if *bad { cx.th.bad } else { cx.th.primary };
            cx.b.round(Rect::new(r.x - 1.5, r.y - 1.5, r.w + 3.0, r.h + 3.0), th / 2.0 + 1.5, edge.alpha(0.55 * a));
            cx.b.round(r, th / 2.0, cx.th.card.alpha(0.97 * a));
            let isz = cx.px16(16.0);
            cx.icon(if *bad { "x" } else { "check" }, x + cx.u(16.0), y + (th - isz) / 2.0, isz, (if *bad { cx.th.bad } else { cx.th.ok }).alpha(a));
            cx.text(Body, 14.0, x + cx.u(22.0) + isz, y + cx.u(10.0), cx.th.fg.alpha(a), text, Some(maxw));
        }
    }

    fn draw_vis_full(&mut self, cx: &mut Cx) {
        let mode = VisMode::ALL[self.vis_mode % VisMode::ALL.len()];
        let r = Rect::new(0.0, cx.u(50.0), cx.w, cx.h - cx.u(170.0));
        self.vis.draw(mode, cx.b, r, &cx.th, cx.a, cx.t, cx.s);
        cx.text(Display, 13.0, cx.u(36.0), cx.u(26.0), cx.th.muted, mode.name(), None);
        let hint = "← → change · Esc back";
        let hw = cx.measure(Body, 12.0, hint);
        cx.text(Body, 12.0, cx.w - hw - cx.u(36.0), cx.u(28.0), cx.th.faint, hint, None);
        self.hits.push((Rect::new(cx.w - hw - cx.u(44.0), cx.u(18.0), hw + cx.u(16.0), cx.u(32.0)), Hit::LeaveVis));
        if let Some((_, song)) = self.now.clone() {
            let cs = cx.u(64.0).round();
            let y = cx.h - cx.u(100.0);
            self.cover(cx, song.cover_art.as_deref(), &song.album, Rect::new(cx.u(36.0), y, cs, cs), cx.u(4.0));
            let tx = cx.u(36.0) + cs + cx.u(16.0);
            cx.text(Bold, 20.0, tx, y + cx.u(8.0), cx.th.fg, &song.title, Some(cx.w * 0.6));
            cx.text(Body, 14.0, tx, y + cx.u(38.0), cx.th.muted, &format!("{} · {}", song.artist, song.album), Some(cx.w * 0.6));
            let dur = self.ps.duration_s.max(1.0);
            let f = (self.ps.pos_s / dur).clamp(0.0, 1.0) as f32;
            cx.b.rect(Rect::new(0.0, cx.h - cx.u(3.0), cx.w, cx.u(3.0)), cx.th.border);
            cx.b.rect(Rect::new(0.0, cx.h - cx.u(3.0), cx.w * f, cx.u(3.0)), cx.th.primary);
        }
    }

    // -- sheets -------------------------------------------------------------------------------------

    fn draw_overlay(&mut self, cx: &mut Cx) {
        let Some(ov) = self.overlay.take() else { return };
        cx.b.rect(Rect::new(0.0, 0.0, cx.w, cx.h), Color::hex(0x000000).alpha(0.6));
        match &ov {
            Overlay::Menu { song, items, sel } => {
                let rows: Vec<Row> = items.iter().map(|m| Row::new(m.label())).collect();
                let sub = format!("{} · {}", song.artist, song.album);
                self.panel(cx, &song.title, Some(&sub), &[], &rows, *sel, None, cx.th.primary);
            }
            Overlay::Save { song, targets, sel, error } => {
                let mut rows = vec![Row::new("New playlist…")];
                match targets {
                    Some(t) => {
                        for x in t {
                            rows.push(Row { text: x.playlist.name.clone(), enabled: x.can_add && !x.contains, check: x.contains, field: None });
                        }
                    }
                    None if error.is_none() => rows.push(Row { text: "Loading your playlists…".into(), enabled: false, check: false, field: None }),
                    None => {}
                }
                let intro = ["If it came from Discover, plsync keeps it for good.".to_string()];
                self.panel(cx, "Save to playlist", Some(&song.title), &intro, &rows, *sel, error.as_deref(), cx.th.primary);
            }
            Overlay::Wrong { song, sel, field } => {
                let mut rows = vec![
                    Row::new("Wrong version: find another file"),
                    Row::new("Wrong song: the playlist meant another"),
                    Row { text: String::new(), enabled: true, check: false, field: Some(("Which song? Artist – Title (optional)".into(), field.clone(), false)) },
                    Row::new("Cancel"),
                ];
                rows.truncate(WRONG_ROWS);
                let intro = ["plsync deletes the file it got and searches Soulseek again (it never re-downloads the same file).".to_string()];
                let sub = format!("{} · {}", song.title, song.artist);
                self.panel(cx, "Wrong song?", Some(&sub), &intro, &rows, *sel, None, cx.th.warn);
            }
            Overlay::Form(f) => {
                let mut rows: Vec<Row> = f
                    .fields
                    .iter()
                    .map(|x| {
                        let label = if x.hint.is_empty() { x.label.to_string() } else { format!("{} · {}", x.label, x.hint) };
                        Row { text: String::new(), enabled: !f.busy, check: false, field: Some((label, x.value.clone(), x.secret)) }
                    })
                    .collect();
                rows.push(Row { text: if f.busy { "Connecting…".into() } else { f.submit_label().into() }, enabled: !f.busy, check: false, field: None });
                rows.push(Row::new("Cancel"));
                let intro: Vec<String> = match f.kind {
                    crate::app::FormKind::Navidrome if self.demo => vec!["Until then you're browsing a small demo library.".into()],
                    _ => Vec::new(),
                };
                self.panel(cx, f.title(), None, &intro, &rows, f.sel, f.error.as_deref(), cx.th.primary);
            }
            Overlay::Leech { text, can_silence, sel, since } => self.leech_panel(cx, text, *can_silence, *sel, *since),
            Overlay::Help => self.help_panel(cx),
        }
        self.overlay = Some(ov);
    }

    #[allow(clippy::too_many_arguments)]
    fn panel(&mut self, cx: &mut Cx, title: &str, sub: Option<&str>, intro: &[String], rows: &[Row], sel: usize, error: Option<&str>, accent: Color) {
        let pw = cx.u(560.0).min(cx.w - cx.u(60.0));
        let pad = cx.u(26.0);
        let inner = pw - pad * 2.0;
        let s = cx.s;
        let row_h = move |r: &Row| if r.field.is_some() { 68.0 * s } else { 44.0 * s };
        let mut intro_lines = Vec::new();
        for p in intro {
            intro_lines.extend(cx.wrap(Body, 13.0, p, inner));
        }
        let head = cx.u(30.0) + if sub.is_some() { cx.u(24.0) } else { 0.0 } + cx.u(14.0) + intro_lines.len() as f32 * cx.u(19.0) + if intro_lines.is_empty() { 0.0 } else { cx.u(12.0) };
        let err_h = if error.is_some() { cx.u(34.0) } else { 0.0 };
        let max_h = cx.h - cx.u(80.0);
        let rows_avail = max_h - head - err_h - pad * 2.0;
        // scroll long lists around the selection
        let mut first = 0;
        let mut used: f32 = rows.iter().map(row_h).sum();
        if used > rows_avail {
            let fits = (rows_avail / cx.u(44.0)).floor().max(1.0) as usize;
            first = sel.saturating_sub(fits / 2).min(rows.len().saturating_sub(fits));
            used = rows.iter().skip(first).take(fits).map(row_h).sum();
        }
        let ph = (head + used + err_h + pad * 2.0).min(max_h);
        let r = Rect::new(((cx.w - pw) / 2.0).round(), ((cx.h - ph) / 2.0).round(), pw, ph);
        cx.b.round(Rect::new(r.x - 1.5, r.y - 1.5, r.w + 3.0, r.h + 3.0), cx.u(14.0), accent.alpha(0.5));
        cx.b.round(r, cx.u(13.0), cx.th.card);
        let x = r.x + pad;
        let mut y = r.y + pad;
        cx.text(Display, 16.0, x, y, accent, title, Some(inner));
        y += cx.u(30.0);
        if let Some(s) = sub {
            cx.text(Body, 13.0, x, y, cx.th.muted, s, Some(inner));
            y += cx.u(24.0);
        }
        y += cx.u(6.0);
        for l in &intro_lines {
            cx.text(Body, 13.0, x, y, cx.th.fg.alpha(0.75), l, None);
            y += cx.u(19.0);
        }
        if !intro_lines.is_empty() {
            y += cx.u(12.0);
        }
        let limit = r.bottom() - pad - err_h;
        for (i, row) in rows.iter().enumerate().skip(first) {
            let h = row_h(row);
            if y + h > limit + 1.0 {
                break;
            }
            let rr = Rect::new(x - cx.u(10.0), y, inner + cx.u(20.0), h - cx.u(4.0));
            let selected = i == sel;
            if selected && row.field.is_none() {
                cx.b.round(rr, cx.u(8.0), cx.th.secondary);
                cx.b.rect(Rect::new(rr.x, rr.y + cx.u(10.0), cx.u(3.0).round(), rr.h - cx.u(20.0)), accent);
            }
            if let Some((label, value, secret)) = &row.field {
                cx.text(Body, 11.5, x, y + cx.u(2.0), cx.th.faint, label, Some(inner));
                let fr = Rect::new(x, y + cx.u(22.0), inner, cx.u(36.0));
                cx.b.round(Rect::new(fr.x - 1.0, fr.y - 1.0, fr.w + 2.0, fr.h + 2.0), cx.u(7.0), if selected { accent } else { cx.th.border });
                cx.b.round(fr, cx.u(6.0), cx.th.bg);
                let shown = if *secret { "•".repeat(value.chars().count()) } else { value.clone() };
                // show the end of long values
                let mut vis = shown.clone();
                while cx.measure(Body, 14.0, &vis) > fr.w - cx.u(28.0) && !vis.is_empty() {
                    vis.remove(0);
                }
                let vw = cx.text(Body, 14.0, fr.x + cx.u(12.0), fr.y + cx.u(9.0), cx.th.fg, &vis, None);
                if selected && (cx.t * 2.0) as i64 % 2 == 0 {
                    cx.b.rect(Rect::new(fr.x + cx.u(13.0) + vw, fr.y + cx.u(9.0), cx.u(2.0).max(1.0), cx.u(18.0)), accent);
                }
            } else {
                let c = if row.enabled { cx.th.fg } else { cx.th.faint };
                cx.text(if selected { Bold } else { Body }, 15.0, x + cx.u(6.0), y + cx.u(11.0), c, &row.text, Some(inner - cx.u(40.0)));
                if row.check {
                    let isz = cx.px16(16.0);
                    cx.icon("check", x + inner - isz, y + (h - cx.u(4.0) - isz) / 2.0, isz, cx.th.ok);
                }
            }
            self.hits.push((rr, Hit::Row(i)));
            y += h;
        }
        if let Some(e) = error {
            cx.text(Body, 13.0, x, r.bottom() - pad - cx.u(20.0), cx.th.bad, e, Some(inner));
        }
    }

    fn leech_panel(&mut self, cx: &mut Cx, text: &str, can_silence: bool, sel: usize, since: f32) {
        let pw = cx.u(720.0).min(cx.w - cx.u(60.0));
        let ph = cx.u(330.0).min(cx.h - cx.u(60.0));
        let age = cx.t - since;
        // C-90 storms in: a shake that settles
        let shake = if age < 0.8 { ((age * 40.0).sin() * cx.u(6.0) * (0.8 - age)).round() } else { 0.0 };
        let r = Rect::new(((cx.w - pw) / 2.0 + shake).round(), ((cx.h - ph) / 2.0).round(), pw, ph);
        cx.b.round(Rect::new(r.x - 2.0, r.y - 2.0, r.w + 4.0, r.h + 4.0), cx.u(16.0), cx.th.bad);
        cx.b.round(r, cx.u(14.0), cx.th.card);
        // warning stripes along the top
        let k = cx.u(8.0).round().max(4.0);
        let mut sx = r.x + cx.u(20.0);
        let mut j = 0;
        while sx + k < r.right() - cx.u(20.0) {
            if j % 2 == 0 {
                cx.b.rect(Rect::new(sx, r.y + cx.u(14.0), k, k / 2.0), cx.th.bad.alpha(0.7));
            }
            sx += k;
            j += 1;
        }
        let m = (3.0 * cx.s).round().max(2.0);
        let size = 48.0 * m;
        let mx = r.x + cx.u(28.0);
        let my = r.y + (r.h - size) / 2.0;
        let tag = if age < 2.5 { "rant" } else { "talk_angry" };
        cx.a.mascot(cx.b, tag, cx.t, Rect::new(mx, my, size, size), false);
        let tx = mx + size + cx.u(28.0);
        let tw = r.right() - tx - cx.u(28.0);
        let mut y = r.y + cx.u(40.0);
        cx.text(Display, 18.0, tx, y, cx.th.bad, "C-90 IS ON STRIKE", Some(tw));
        y += cx.u(36.0);
        y += cx.para(Body, 14.5, tx, y, cx.th.fg, text, tw, 6) + cx.u(18.0);
        let mut opts = vec!["OK, I'll share more"];
        if can_silence {
            opts.push("Don't show this again");
        }
        for (i, o) in opts.iter().enumerate() {
            let rr = Rect::new(tx - cx.u(10.0), y, tw + cx.u(20.0), cx.u(40.0));
            if i == sel {
                cx.b.round(rr, cx.u(8.0), cx.th.secondary);
                cx.b.rect(Rect::new(rr.x, rr.y + cx.u(10.0), cx.u(3.0).round(), rr.h - cx.u(20.0)), cx.th.bad);
            }
            cx.text(if i == sel { Bold } else { Body }, 15.0, tx, y + cx.u(10.0), cx.th.fg, o, Some(tw));
            self.hits.push((rr, Hit::Row(i)));
            y += cx.u(44.0);
        }
    }

    fn help_panel(&mut self, cx: &mut Cx) {
        const KEYS: [(&str, &str); 14] = [
            ("↑ ↓ ← →", "Move · switch category"),
            ("Enter", "Open · play"),
            ("Esc · Backspace", "Back"),
            ("Space", "Play / pause"),
            ("Tab · right click", "Song menu: save, keep, wrong song…"),
            ("N · P", "Next / previous song"),
            ("Shift + ← →", "Seek 10 seconds"),
            ("+ · -", "Volume"),
            ("S · R", "Shuffle · repeat"),
            ("/", "Search"),
            ("V", "Visualizer, full screen"),
            ("T", "Theme"),
            ("F11 · Alt+Enter", "Fullscreen (exclusive audio if set)"),
            ("Gamepad", "A ok · B back · Y menu · X play · LB/RB songs · LT/RT seek"),
        ];
        let pw = cx.u(640.0).min(cx.w - cx.u(60.0));
        let lh = cx.u(26.0);
        let ph = (cx.u(80.0) + KEYS.len() as f32 * lh).min(cx.h - cx.u(40.0));
        let r = Rect::new(((cx.w - pw) / 2.0).round(), ((cx.h - ph) / 2.0).round(), pw, ph);
        cx.b.round(Rect::new(r.x - 1.5, r.y - 1.5, r.w + 3.0, r.h + 3.0), cx.u(14.0), cx.th.primary.alpha(0.5));
        cx.b.round(r, cx.u(13.0), cx.th.card);
        let x = r.x + cx.u(26.0);
        cx.text(Display, 16.0, x, r.y + cx.u(24.0), cx.th.primary, "KEYS", None);
        let kw = cx.u(190.0);
        for (i, (k, v)) in KEYS.iter().enumerate() {
            let y = r.y + cx.u(62.0) + i as f32 * lh;
            if y + lh > r.bottom() {
                break;
            }
            cx.text(Bold, 13.0, x, y, cx.th.fg, k, Some(kw - cx.u(10.0)));
            cx.text(Body, 13.0, x + kw, y, cx.th.muted, v, Some(r.w - kw - cx.u(52.0)));
        }
    }
}
