// plsync-player: one pipeline for everything 2D (rounded rects, images, text),
// one for the animated background.

struct Globals {
    screen: vec2<f32>,
    time: f32,
    energy: f32,      // 0..1, how loud the music is right now (background breathes with it)
    bg: vec4<f32>,
    card: vec4<f32>,
    accent: vec4<f32>,
};
@group(0) @binding(0) var<uniform> g: Globals;
@group(1) @binding(0) var tex: texture_2d<f32>;
@group(1) @binding(1) var samp: sampler;

struct VIn {
    @location(0) pos: vec2<f32>,
    @location(1) uv: vec2<f32>,
    @location(2) color: vec4<f32>,
    @location(3) local: vec2<f32>,
    @location(4) half_size: vec2<f32>,
    @location(5) radius: f32,
};

struct VOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) uv: vec2<f32>,
    @location(1) color: vec4<f32>,
    @location(2) local: vec2<f32>,
    @location(3) half_size: vec2<f32>,
    @location(4) radius: f32,
};

@vertex
fn vs_main(v: VIn) -> VOut {
    var o: VOut;
    let ndc = vec2<f32>(v.pos.x / g.screen.x * 2.0 - 1.0, 1.0 - v.pos.y / g.screen.y * 2.0);
    o.pos = vec4<f32>(ndc, 0.0, 1.0);
    o.uv = v.uv;
    o.color = v.color;
    o.local = v.local;
    o.half_size = v.half_size;
    o.radius = v.radius;
    return o;
}

fn sd_round_rect(p: vec2<f32>, b: vec2<f32>, r: f32) -> f32 {
    let q = abs(p) - b + vec2<f32>(r);
    return length(max(q, vec2<f32>(0.0))) + min(max(q.x, q.y), 0.0) - r;
}

@fragment
fn fs_main(i: VOut) -> @location(0) vec4<f32> {
    var c = textureSample(tex, samp, i.uv) * i.color;
    if (i.radius > 0.0) {
        let d = sd_round_rect(i.local, i.half_size, i.radius);
        c.a = c.a * clamp(0.5 - d, 0.0, 1.0);
    }
    return c;
}

// -- background: a dark gradient with slow ribbons of light ------------------------------------

struct BgOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) uv: vec2<f32>,
};

@vertex
fn vs_bg(@builtin(vertex_index) i: u32) -> BgOut {
    var p = array<vec2<f32>, 3>(vec2<f32>(-1.0, -1.0), vec2<f32>(3.0, -1.0), vec2<f32>(-1.0, 3.0));
    var o: BgOut;
    o.pos = vec4<f32>(p[i], 0.0, 1.0);
    o.uv = vec2<f32>((p[i].x + 1.0) * 0.5, 1.0 - (p[i].y + 1.0) * 0.5);
    return o;
}

fn ribbon(x: f32, y: f32, t: f32, k: f32, amp: f32) -> f32 {
    let centre = 0.62 + amp * (0.07 * sin(x * 2.1 + t * 0.21 + k * 1.9)
                             + 0.035 * sin(x * 4.7 - t * 0.33 + k * 2.6)
                             + 0.015 * sin(x * 9.3 + t * 0.52 + k));
    let d = abs(y - centre);
    let width = 0.0025 + 0.004 * (0.5 + 0.5 * sin(x * 1.3 + t * 0.15 + k));
    return exp(-d / width) * 0.55 + exp(-d * 14.0) * 0.10;
}

@fragment
fn fs_bg(i: BgOut) -> @location(0) vec4<f32> {
    let t = g.time;
    let aspect = g.screen.x / max(g.screen.y, 1.0);
    let x = i.uv.x * aspect;
    let y = i.uv.y;
    // gradient: card colour at the top, background below, a soft vignette
    var col = mix(g.card.rgb, g.bg.rgb, smoothstep(0.0, 0.9, y));
    let v = length((i.uv - vec2<f32>(0.5, 0.45)) * vec2<f32>(1.0, 1.3));
    col = col * (1.0 - 0.45 * smoothstep(0.35, 1.0, v));
    let amp = 1.0 + g.energy * 0.8;
    var light = 0.0;
    for (var k = 0.0; k < 4.0; k = k + 1.0) {
        light = light + ribbon(x, y, t, k, amp) * (0.55 + 0.15 * k);
    }
    col = col + g.accent.rgb * light * (0.35 + 0.4 * g.energy);
    // fine scanlines: the plsync pixel look, barely there
    col = col * (0.985 + 0.015 * sin(i.uv.y * g.screen.y * 3.14159));
    return vec4<f32>(col, 1.0);
}
