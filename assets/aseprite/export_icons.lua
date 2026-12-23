-- Rebuild icons.aseprite from icons_data.lua and export one PNG per icon.
-- 1. python assets/aseprite/icons_src.py   (validates the 16x16 grids, writes icons_data.lua)
-- 2. aseprite -b --script assets/aseprite/export_icons.lua   (run from the project root)
-- 3. update "icons" in plsync/web/static/sprites/manifest.json if you added or removed one
--    (or set the global ROOT to the project root, with a trailing slash, before dofile)
local root = ROOT or ""
local base = root .. "assets/aseprite/"
local out = root .. "plsync/web/static/sprites/icons/"
local icons = dofile(base .. "icons_data.lua")
local spr = Sprite(16, 16, ColorMode.RGB)
local layer = spr.layers[1]
layer.name = "icon"
local ink = Color{ r = 0, g = 0, b = 0, a = 255 }  -- only alpha matters: icons are CSS masks
for i, ic in ipairs(icons) do
  if i > 1 then spr:newEmptyFrame() end
  local img = Image(16, 16, ColorMode.RGB)
  for y, row in ipairs(ic.rows) do
    for x = 1, #row do
      if row:sub(x, x) == "#" then img:drawPixel(x - 1, y - 1, ink) end
    end
  end
  spr:newCel(layer, i, img, Point(0, 0))
  local tag = spr:newTag(i, i)
  tag.name = ic.name
end
spr:saveAs(base .. "icons.aseprite")
app.fs.makeAllDirectories(out)
for i, ic in ipairs(icons) do
  local one = Sprite(16, 16, ColorMode.RGB)
  one:newCel(one.layers[1], 1, spr.layers[1]:cel(i).image, Point(0, 0))
  one:saveCopyAs(out .. ic.name .. ".png")
  one:close()
end
print("exported " .. #icons .. " icons")
