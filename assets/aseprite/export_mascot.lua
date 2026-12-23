-- Rebuild mascot.aseprite (layers body/face/props, one tag per mood) from
-- mascot_data.lua and export the sheet (one row per tag) plus its JSON.
-- 1. python assets/aseprite/mascot_src.py
-- 2. aseprite -b --script assets/aseprite/export_mascot.lua   (run from the project root)
--    (or set the global ROOT to the project root, with a trailing slash, before dofile)
local root = ROOT or ""
local base = root .. "assets/aseprite/"
local out = root .. "plsync/web/static/sprites/"
local data = dofile(base .. "mascot_data.lua")
local W, H = data.w, data.h

local spr = Sprite(W, H, ColorMode.RGB)
local layers = { body = spr.layers[1] }
layers.body.name = "body"
layers.face = spr:newLayer()
layers.face.name = "face"
layers.props = spr:newLayer()
layers.props.name = "props"

local colors = {}
for ch, c in pairs(data.palette) do colors[ch] = Color{ r = c[1], g = c[2], b = c[3], a = c[4] } end
local function imageOf(rows)
  local img = Image(W, H, ColorMode.RGB)
  for y, row in ipairs(rows) do
    for x = 1, #row do
      local c = colors[row:sub(x, x)]
      if c then img:drawPixel(x - 1, y - 1, c) end
    end
  end
  return img
end

for i, fr in ipairs(data.frames) do
  if i > 1 then spr:newEmptyFrame() end
  for _, name in ipairs({ "body", "face", "props" }) do
    spr:newCel(layers[name], i, imageOf(fr[name]), Point(0, 0))
  end
  spr.frames[i].duration = 1 / fr.fps
end
for _, t in ipairs(data.tags) do
  local tag = spr:newTag(t.from, t.to)
  tag.name = t.name
end
spr:saveAs(base .. "mascot.aseprite")

-- sheet: one row per tag, frames left to right, so CSS can step through a row
local sheet = Image(W * data.columns, H * #data.tags, ColorMode.RGB)
for row, t in ipairs(data.tags) do
  for k = t.from, t.to do
    local frame = Image(W, H, ColorMode.RGB)
    frame:drawSprite(spr, k, Point(0, 0))
    sheet:drawImage(frame, Point((k - t.from) * W, (row - 1) * H))
  end
end
sheet:saveAs(out .. "mascot.png")

local parts = {}
for row, t in ipairs(data.tags) do
  parts[#parts + 1] = string.format('    "%s": {"row": %d, "frames": %d, "fps": %d}', t.name, row - 1, t.to - t.from + 1, t.fps)
end
local f = io.open(out .. "mascot.json", "w")
f:write(string.format('{\n  "sheet": "mascot.png",\n  "frameWidth": %d,\n  "frameHeight": %d,\n  "columns": %d,\n  "tags": {\n%s\n  }\n}\n',
  W, H, data.columns, table.concat(parts, ",\n")))
f:close()
print("mascot: " .. #data.frames .. " frames, " .. #data.tags .. " tags")
