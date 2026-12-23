-- Build the CD-mascot plugin's sprites from cd_mascot_data.lua: one .aseprite
-- per sheet under assets/aseprite/ (cd_<name>.aseprite, one tag per row) and a
-- sheet (one row per animation, frames left to right) plus JSON in the plugin.
-- 1. python assets/aseprite/cd_mascot_src.py
-- 2. aseprite -b --script assets/aseprite/export_cd_mascot.lua   (run from the project root)
--    (or set the global ROOT to the project root, with a trailing slash, before dofile)
local root = ROOT or ""
local base = root .. "assets/aseprite/"
local out = root .. "plugins/cd-mascot/static/"
local data = dofile(base .. "cd_mascot_data.lua")

local colors = {}
for ch, c in pairs(data.palette) do colors[ch] = Color{ r = c[1], g = c[2], b = c[3], a = c[4] } end

for _, s in ipairs(data.sheets) do
  local spr = Sprite(s.w, s.h, ColorMode.RGB)
  local n = 0
  local tags = {}
  for _, row in ipairs(s.rows) do
    local from = n + 1
    for _, rows in ipairs(row.frames) do
      n = n + 1
      if n > 1 then spr:newEmptyFrame() end
      local img = Image(s.w, s.h, ColorMode.RGB)
      for y, line in ipairs(rows) do
        for x = 1, #line do
          local c = colors[line:sub(x, x)]
          if c then img:drawPixel(x - 1, y - 1, c) end
        end
      end
      spr:newCel(spr.layers[1], n, img, Point(0, 0))
      spr.frames[n].duration = 1 / row.fps
    end
    local tag = spr:newTag(from, n)
    tag.name = row.tag
    tags[#tags + 1] = { name = row.tag, from = from, to = n, fps = row.fps }
  end
  spr.layers[1].name = s.name
  spr:saveAs(base .. "cd_" .. s.name .. ".aseprite")

  local sheet = Image(s.w * 4, s.h * #tags, ColorMode.RGB)
  local parts = {}
  for r, t in ipairs(tags) do
    for k = t.from, t.to do
      local frame = Image(s.w, s.h, ColorMode.RGB)
      frame:drawSprite(spr, k, Point(0, 0))
      sheet:drawImage(frame, Point((k - t.from) * s.w, (r - 1) * s.h))
    end
    parts[#parts + 1] = string.format('"%s": {"row": %d, "frames": %d, "fps": %d}', t.name, r - 1, t.to - t.from + 1, t.fps)
  end
  sheet:saveAs(out .. s.name .. ".png")
  local f = io.open(out .. s.name .. ".json", "w")
  f:write(string.format('{"sheet": "%s.png", "frameWidth": %d, "frameHeight": %d, "columns": 4, "tags": {%s}}\n',
    s.name, s.w, s.h, table.concat(parts, ", ")))
  f:close()
  print(s.name .. ": " .. n .. " frames, " .. #tags .. " tags")
  spr:close()
end
