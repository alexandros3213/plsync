//! The renderer: wgpu, one batched pipeline for 2D (rounded rects, images,
//! text) and an animated background. Frames are only drawn when something
//! moves, so an idle player uses no GPU time.

use std::sync::Arc;

use bytemuck::{Pod, Zeroable};
use wgpu::util::DeviceExt;
use winit::window::Window;

use crate::text::{FontKind, Text};

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Color(pub [f32; 4]);

impl Color {
    pub const fn hex(rgb: u32) -> Color {
        Color([
            ((rgb >> 16) & 0xff) as f32 / 255.0,
            ((rgb >> 8) & 0xff) as f32 / 255.0,
            (rgb & 0xff) as f32 / 255.0,
            1.0,
        ])
    }
    pub fn alpha(self, a: f32) -> Color {
        Color([self.0[0], self.0[1], self.0[2], self.0[3] * a.clamp(0.0, 1.0)])
    }
    pub fn mix(self, other: Color, t: f32) -> Color {
        let t = t.clamp(0.0, 1.0);
        let m = |a: f32, b: f32| a + (b - a) * t;
        Color([m(self.0[0], other.0[0]), m(self.0[1], other.0[1]), m(self.0[2], other.0[2]), m(self.0[3], other.0[3])])
    }
    pub const WHITE: Color = Color([1.0, 1.0, 1.0, 1.0]);
}

#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Rect {
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
}

impl Rect {
    pub const fn new(x: f32, y: f32, w: f32, h: f32) -> Rect {
        Rect { x, y, w, h }
    }
    pub fn contains(&self, px: f32, py: f32) -> bool {
        px >= self.x && py >= self.y && px < self.x + self.w && py < self.y + self.h
    }
    pub fn inset(&self, d: f32) -> Rect {
        Rect::new(self.x + d, self.y + d, (self.w - 2.0 * d).max(0.0), (self.h - 2.0 * d).max(0.0))
    }
    pub fn right(&self) -> f32 {
        self.x + self.w
    }
    pub fn bottom(&self) -> f32 {
        self.y + self.h
    }
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Vertex {
    pos: [f32; 2],
    uv: [f32; 2],
    color: [f32; 4],
    local: [f32; 2],
    half: [f32; 2],
    radius: f32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Globals {
    screen: [f32; 2],
    time: f32,
    energy: f32,
    bg: [f32; 4],
    card: [f32; 4],
    accent: [f32; 4],
}

pub type TexId = usize;
pub const TEX_WHITE: TexId = 0;
pub const TEX_GLYPHS: TexId = 1;

struct Tex {
    bind: wgpu::BindGroup,
    texture: wgpu::Texture,
}

/// What a frame draws, in order. Built by the UI, then sent to the GPU at once.
#[derive(Default)]
pub struct Batch {
    verts: Vec<Vertex>,
    cmds: Vec<(TexId, u32, u32)>,
    clip: Option<Rect>,
}

impl Batch {
    /// Empty it for the next frame (keeps the memory).
    pub fn clear(&mut self) {
        self.verts.clear();
        self.cmds.clear();
        self.clip = None;
    }

    fn push(&mut self, tex: TexId, r: Rect, uv: [f32; 4], c: Color, radius: f32) {
        // clip (for scrolling lists): cut the quad and its texture coordinates
        let (mut r, mut uv) = (r, uv);
        if let Some(cl) = self.clip {
            let x0 = r.x.max(cl.x);
            let y0 = r.y.max(cl.y);
            let x1 = r.right().min(cl.right());
            let y1 = r.bottom().min(cl.bottom());
            if x1 <= x0 || y1 <= y0 {
                return;
            }
            if radius == 0.0 {
                let du = (uv[2] - uv[0]) / r.w.max(1e-6);
                let dv = (uv[3] - uv[1]) / r.h.max(1e-6);
                uv = [uv[0] + (x0 - r.x) * du, uv[1] + (y0 - r.y) * dv, uv[0] + (x1 - r.x) * du, uv[1] + (y1 - r.y) * dv];
                r = Rect::new(x0, y0, x1 - x0, y1 - y0);
            } else if x0 > r.x || y0 > r.y || x1 < r.right() || y1 < r.bottom() {
                // a rounded rect half out of view: leave it out (lists scroll by whole rows)
                return;
            }
        }
        let half = [r.w / 2.0, r.h / 2.0];
        let v = |x: f32, y: f32, u: f32, vv: f32| Vertex {
            pos: [x, y],
            uv: [u, vv],
            color: c.0,
            local: [x - r.x - half[0], y - r.y - half[1]],
            half,
            radius,
        };
        let (x0, y0, x1, y1) = (r.x, r.y, r.right(), r.bottom());
        let quad = [
            v(x0, y0, uv[0], uv[1]),
            v(x1, y0, uv[2], uv[1]),
            v(x1, y1, uv[2], uv[3]),
            v(x0, y0, uv[0], uv[1]),
            v(x1, y1, uv[2], uv[3]),
            v(x0, y1, uv[0], uv[3]),
        ];
        let start = self.verts.len() as u32;
        self.verts.extend_from_slice(&quad);
        match self.cmds.last_mut() {
            Some((t, _, n)) if *t == tex => *n += 6,
            _ => self.cmds.push((tex, start, 6)),
        }
    }

    pub fn rect(&mut self, r: Rect, c: Color) {
        self.push(TEX_WHITE, r, [0.0, 0.0, 1.0, 1.0], c, 0.0);
    }

    pub fn round(&mut self, r: Rect, radius: f32, c: Color) {
        self.push(TEX_WHITE, r, [0.0, 0.0, 1.0, 1.0], c, radius.min(r.w / 2.0).min(r.h / 2.0).max(0.01));
    }

    pub fn image(&mut self, tex: TexId, r: Rect, uv: [f32; 4], tint: Color) {
        self.push(tex, r, uv, tint, 0.0);
    }

    pub fn image_round(&mut self, tex: TexId, r: Rect, radius: f32, tint: Color) {
        self.push(tex, r, [0.0, 0.0, 1.0, 1.0], tint, radius.max(0.01));
    }

    pub fn set_clip(&mut self, r: Option<Rect>) {
        self.clip = r;
    }

    pub fn glyph(&mut self, r: Rect, uv: [f32; 4], c: Color) {
        self.push(TEX_GLYPHS, r, uv, c, 0.0);
    }
}

pub struct Gfx {
    pub window: Arc<Window>,
    surface: wgpu::Surface<'static>,
    device: wgpu::Device,
    queue: wgpu::Queue,
    config: wgpu::SurfaceConfiguration,
    pipeline: wgpu::RenderPipeline,
    bg_pipeline: wgpu::RenderPipeline,
    globals_buf: wgpu::Buffer,
    globals_bind: wgpu::BindGroup,
    tex_layout: wgpu::BindGroupLayout,
    linear: wgpu::Sampler,
    nearest: wgpu::Sampler,
    textures: Vec<Option<Tex>>,
    vbuf: wgpu::Buffer,
    vbuf_cap: u64,
    pub text: Text,
    pub adapter_name: String,
}

pub struct Palette {
    pub bg: Color,
    pub card: Color,
    pub accent: Color,
}

impl Gfx {
    pub fn new(window: Arc<Window>) -> Result<Gfx, String> {
        // DX12 first (light, always there on Windows 10+); Vulkan or GL only if it fails.
        // WGPU_BACKEND=vulkan|dx12|gl picks one.
        let tries = match wgpu::Backends::from_env() {
            Some(b) => vec![b],
            None => vec![wgpu::Backends::DX12, wgpu::Backends::VULKAN | wgpu::Backends::GL],
        };
        let mut found = None;
        let mut last_err = String::from("no backend");
        for backends in tries {
            let instance = wgpu::Instance::new(wgpu::InstanceDescriptor {
                backends,
                ..wgpu::InstanceDescriptor::new_without_display_handle()
            });
            let surface = match instance.create_surface(window.clone()) {
                Ok(s) => s,
                Err(e) => {
                    last_err = format!("surface: {e}");
                    continue;
                }
            };
            match pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
                power_preference: wgpu::PowerPreference::LowPower,
                compatible_surface: Some(&surface),
                force_fallback_adapter: false,
                apply_limit_buckets: false,
            })) {
                Ok(a) => {
                    found = Some((surface, a));
                    break;
                }
                Err(e) => last_err = format!("no graphics adapter: {e}"),
            }
        }
        let (surface, adapter) = found.ok_or(last_err)?;
        let adapter_name = adapter.get_info().name;
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("plsync"),
            required_limits: wgpu::Limits::downlevel_defaults().using_resolution(adapter.limits()),
            memory_hints: wgpu::MemoryHints::MemoryUsage,
            ..Default::default()
        }))
        .map_err(|e| format!("device: {e}"))?;

        let size = window.inner_size();
        let caps = surface.get_capabilities(&adapter);
        // Not sRGB: colours are used as written (like the web UI's CSS).
        let format = caps.formats.iter().copied().find(|f| f.remove_srgb_suffix() == *f).unwrap_or(caps.formats[0]);
        let config = wgpu::SurfaceConfiguration {
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT,
            format,
            width: size.width.max(1),
            height: size.height.max(1),
            present_mode: wgpu::PresentMode::AutoVsync,
            desired_maximum_frame_latency: 2,
            alpha_mode: caps.alpha_modes[0],
            view_formats: vec![],
            color_space: wgpu::SurfaceColorSpace::Auto,
        };
        surface.configure(&device, &config);

        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("shaders"),
            source: wgpu::ShaderSource::Wgsl(include_str!("shaders.wgsl").into()),
        });
        let globals_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("globals"),
            entries: &[wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
                ty: wgpu::BindingType::Buffer {
                    ty: wgpu::BufferBindingType::Uniform,
                    has_dynamic_offset: false,
                    min_binding_size: None,
                },
                count: None,
            }],
        });
        let tex_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("texture"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                    count: None,
                },
            ],
        });
        let globals_buf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("globals"),
            size: std::mem::size_of::<Globals>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let globals_bind = device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("globals"),
            layout: &globals_layout,
            entries: &[wgpu::BindGroupEntry { binding: 0, resource: globals_buf.as_entire_binding() }],
        });
        let layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("2d"),
            bind_group_layouts: &[Some(&globals_layout), Some(&tex_layout)],
            immediate_size: 0,
        });
        let bg_layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("bg"),
            bind_group_layouts: &[Some(&globals_layout)],
            immediate_size: 0,
        });
        let attrs = wgpu::vertex_attr_array![0 => Float32x2, 1 => Float32x2, 2 => Float32x4, 3 => Float32x2, 4 => Float32x2, 5 => Float32];
        let blend = Some(wgpu::BlendState::ALPHA_BLENDING);
        let target = [Some(wgpu::ColorTargetState { format, blend, write_mask: wgpu::ColorWrites::ALL })];
        let pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("2d"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &shader,
                entry_point: Some("vs_main"),
                buffers: &[Some(wgpu::VertexBufferLayout {
                    array_stride: std::mem::size_of::<Vertex>() as u64,
                    step_mode: wgpu::VertexStepMode::Vertex,
                    attributes: &attrs,
                })],
                compilation_options: Default::default(),
            },
            fragment: Some(wgpu::FragmentState {
                module: &shader,
                entry_point: Some("fs_main"),
                targets: &target,
                compilation_options: Default::default(),
            }),
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: None,
            multisample: wgpu::MultisampleState::default(),
            multiview_mask: None,
            cache: None,
        });
        let bg_pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("bg"),
            layout: Some(&bg_layout),
            vertex: wgpu::VertexState {
                module: &shader,
                entry_point: Some("vs_bg"),
                buffers: &[],
                compilation_options: Default::default(),
            },
            fragment: Some(wgpu::FragmentState {
                module: &shader,
                entry_point: Some("fs_bg"),
                targets: &[Some(wgpu::ColorTargetState { format, blend: None, write_mask: wgpu::ColorWrites::ALL })],
                compilation_options: Default::default(),
            }),
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: None,
            multisample: wgpu::MultisampleState::default(),
            multiview_mask: None,
            cache: None,
        });
        let sampler = |filter: wgpu::FilterMode| {
            device.create_sampler(&wgpu::SamplerDescriptor {
                mag_filter: filter,
                min_filter: wgpu::FilterMode::Linear,
                address_mode_u: wgpu::AddressMode::ClampToEdge,
                address_mode_v: wgpu::AddressMode::ClampToEdge,
                ..Default::default()
            })
        };
        let linear = sampler(wgpu::FilterMode::Linear);
        let nearest = sampler(wgpu::FilterMode::Nearest);
        let vbuf_cap = 1 << 20;
        let vbuf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("vertices"),
            size: vbuf_cap,
            usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let mut gfx = Gfx {
            window,
            surface,
            device,
            queue,
            config,
            pipeline,
            bg_pipeline,
            globals_buf,
            globals_bind,
            tex_layout,
            linear,
            nearest,
            textures: Vec::new(),
            vbuf,
            vbuf_cap,
            text: Text::new(),
            adapter_name,
        };
        let white = gfx.upload(1, 1, &[255, 255, 255, 255], false);
        debug_assert_eq!(white, TEX_WHITE);
        let glyphs = gfx.create_texture(crate::text::ATLAS, crate::text::ATLAS, false);
        debug_assert_eq!(glyphs, TEX_GLYPHS);
        Ok(gfx)
    }

    pub fn size(&self) -> (f32, f32) {
        (self.config.width as f32, self.config.height as f32)
    }

    pub fn resize(&mut self, w: u32, h: u32) {
        if w == 0 || h == 0 {
            return;
        }
        self.config.width = w;
        self.config.height = h;
        self.surface.configure(&self.device, &self.config);
    }

    fn create_texture(&mut self, w: u32, h: u32, pixelated: bool) -> TexId {
        let texture = self.device.create_texture(&wgpu::TextureDescriptor {
            label: None,
            size: wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8Unorm,
            usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
        let bind = self.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: None,
            layout: &self.tex_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&view) },
                wgpu::BindGroupEntry {
                    binding: 1,
                    resource: wgpu::BindingResource::Sampler(if pixelated { &self.nearest } else { &self.linear }),
                },
            ],
        });
        let tex = Tex { bind, texture };
        match self.textures.iter().position(Option::is_none) {
            Some(i) => {
                self.textures[i] = Some(tex);
                i
            }
            None => {
                self.textures.push(Some(tex));
                self.textures.len() - 1
            }
        }
    }

    fn write(&self, id: TexId, x: u32, y: u32, w: u32, h: u32, rgba: &[u8]) {
        let Some(t) = self.textures.get(id).and_then(Option::as_ref) else { return };
        self.queue.write_texture(
            wgpu::TexelCopyTextureInfo {
                texture: &t.texture,
                mip_level: 0,
                origin: wgpu::Origin3d { x, y, z: 0 },
                aspect: wgpu::TextureAspect::All,
            },
            rgba,
            wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(4 * w), rows_per_image: Some(h) },
            wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
        );
    }

    /// A new texture from RGBA pixels. `pixelated`: nearest-neighbour scaling (pixel art).
    pub fn upload(&mut self, w: u32, h: u32, rgba: &[u8], pixelated: bool) -> TexId {
        let id = self.create_texture(w, h, pixelated);
        self.write(id, 0, 0, w, h, rgba);
        id
    }

    pub fn free(&mut self, id: TexId) {
        if id > TEX_GLYPHS {
            if let Some(slot) = self.textures.get_mut(id) {
                *slot = None;
            }
        }
    }


    /// Lay out text into the batch; returns its width. `max_w`: cut with "…".
    #[allow(clippy::too_many_arguments)]
    pub fn text(&mut self, b: &mut Batch, font: FontKind, px: f32, x: f32, y: f32, c: Color, s: &str, max_w: Option<f32>) -> f32 {
        let (w, uploads) = self.text.layout(b, font, px, x, y, c, s, max_w);
        for u in uploads {
            self.write(TEX_GLYPHS, u.x, u.y, u.w, u.h, &u.rgba);
        }
        w
    }

    pub fn measure(&mut self, font: FontKind, px: f32, s: &str) -> f32 {
        self.text.measure(font, px, s)
    }

    /// Draw one frame. Returns false when the surface was lost (call again).
    pub fn render(&mut self, batch: &Batch, time: f32, energy: f32, pal: &Palette) -> bool {
        let frame = match self.surface.get_current_texture() {
            wgpu::CurrentSurfaceTexture::Success(f) | wgpu::CurrentSurfaceTexture::Suboptimal(f) => f,
            wgpu::CurrentSurfaceTexture::Timeout | wgpu::CurrentSurfaceTexture::Occluded => return true,
            _ => {
                self.surface.configure(&self.device, &self.config);
                return false;
            }
        };
        let view = frame.texture.create_view(&wgpu::TextureViewDescriptor::default());
        let enc = self.encode(batch, time, energy, pal, &view);
        self.queue.submit([enc.finish()]);
        self.window.pre_present_notify();
        self.queue.present(frame);
        true
    }

    fn encode(&mut self, batch: &Batch, time: f32, energy: f32, pal: &Palette, view: &wgpu::TextureView) -> wgpu::CommandEncoder {
        let globals = Globals {
            screen: [self.config.width as f32, self.config.height as f32],
            time,
            energy,
            bg: pal.bg.0,
            card: pal.card.0,
            accent: pal.accent.0,
        };
        self.queue.write_buffer(&self.globals_buf, 0, bytemuck::bytes_of(&globals));
        let bytes: &[u8] = bytemuck::cast_slice(&batch.verts);
        if bytes.len() as u64 > self.vbuf_cap {
            self.vbuf_cap = (bytes.len() as u64).next_power_of_two();
            self.vbuf = self.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
                label: Some("vertices"),
                contents: &vec![0u8; self.vbuf_cap as usize],
                usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
            });
        }
        if !bytes.is_empty() {
            self.queue.write_buffer(&self.vbuf, 0, bytes);
        }
        let mut enc = self.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("frame") });
        {
            let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("frame"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
                })],
                ..Default::default()
            });
            pass.set_pipeline(&self.bg_pipeline);
            pass.set_bind_group(0, &self.globals_bind, &[]);
            pass.draw(0..3, 0..1);
            pass.set_pipeline(&self.pipeline);
            pass.set_bind_group(0, &self.globals_bind, &[]);
            pass.set_vertex_buffer(0, self.vbuf.slice(..));
            for &(tex, start, n) in &batch.cmds {
                let Some(t) = self.textures.get(tex).and_then(Option::as_ref) else { continue };
                pass.set_bind_group(1, &t.bind, &[]);
                pass.draw(start..start + n, 0..1);
            }
        }
        enc
    }

    /// Draw one frame into a texture and read it back as RGBA (tests, screenshots).
    pub fn capture(&mut self, batch: &Batch, time: f32, energy: f32, pal: &Palette) -> Option<(u32, u32, Vec<u8>)> {
        let (w, h) = (self.config.width, self.config.height);
        let size = wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 };
        let tex = self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("capture"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: self.config.format,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let view = tex.create_view(&wgpu::TextureViewDescriptor::default());
        let mut enc = self.encode(batch, time, energy, pal, &view);
        let bpr = (w * 4).div_ceil(256) * 256;
        let buf = self.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("capture"),
            size: bpr as u64 * h as u64,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        enc.copy_texture_to_buffer(
            wgpu::TexelCopyTextureInfo { texture: &tex, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            wgpu::TexelCopyBufferInfo {
                buffer: &buf,
                layout: wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(bpr), rows_per_image: Some(h) },
            },
            size,
        );
        self.queue.submit([enc.finish()]);
        let slice = buf.slice(..);
        slice.map_async(wgpu::MapMode::Read, |_| {});
        self.device.poll(wgpu::PollType::wait_indefinitely()).ok()?;
        let data = slice.get_mapped_range().ok()?;
        let bgra = matches!(self.config.format, wgpu::TextureFormat::Bgra8Unorm | wgpu::TextureFormat::Bgra8UnormSrgb);
        let mut out = Vec::with_capacity((w * h * 4) as usize);
        for row in 0..h {
            let line = &data[(row * bpr) as usize..(row * bpr + w * 4) as usize];
            for px in line.chunks_exact(4) {
                if bgra {
                    out.extend_from_slice(&[px[2], px[1], px[0], 255]);
                } else {
                    out.extend_from_slice(&[px[0], px[1], px[2], 255]);
                }
            }
        }
        drop(data);
        buf.unmap();
        Some((w, h, out))
    }
}
