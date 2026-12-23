-- Build C-90's props (v4.1) from ui_sprites_data.lua: one .aseprite per sprite
-- under assets/aseprite/, and a one-row sheet plus JSON under static/sprites/.
-- 1. python assets/aseprite/ui_sprites_src.py
-- 2. aseprite -b --script assets/aseprite/export_ui_sprites.lua   (run from the project root)
--    (or set the global ROOT to the project root, with a trailing slash, before dofile)
local root = ROOT or ""
local base = root .. "assets/aseprite/"
local out = root .. "plsync/web/static/sprites/"
local data = dofile(base .. "ui_sprites_data.lua")

local colors = {}
for ch, c in pairs(data.palette) do colors[ch] = Color{ r = c[1], g = c[2], b = c[3], a = c[4] } end

for _, s in ipairs(data.sprites) do
  local spr = Sprite(s.w, s.h, ColorMode.RGB)
  for i, rows in ipairs(s.frames) do
    if i > 1 then spr:newEmptyFrame() end
    local img = Image(s.w, s.h, ColorMode.RGB)
    for y, row in ipairs(rows) do
      for x = 1, #row do
        local c = colors[row:sub(x, x)]
        if c then img:drawPixel(x - 1, y - 1, c) end
      end
    end
    spr:newCel(spr.layers[1], i, img, Point(0, 0))
    spr.frames[i].duration = 1 / s.fps
  end
  spr.layers[1].name = s.name
  local tag = spr:newTag(1, #s.frames)
  tag.name = s.name
  spr:saveAs(base .. s.name .. ".aseprite")

  local sheet = Image(s.w * #s.frames, s.h, ColorMode.RGB)
  for k = 1, #s.frames do
    local frame = Image(s.w, s.h, ColorMode.RGB)
    frame:drawSprite(spr, k, Point(0, 0))
    sheet:drawImage(frame, Point((k - 1) * s.w, 0))
  end
  sheet:saveAs(out .. s.name .. ".png")
  local f = io.open(out .. s.name .. ".json", "w")
  f:write(string.format('{"sheet": "%s.png", "frameWidth": %d, "frameHeight": %d, "frames": %d, "fps": %d}\n',
    s.name, s.w, s.h, #s.frames, s.fps))
  f:close()
  print(s.name .. ": " .. #s.frames .. " frames")
  spr:close()
end
