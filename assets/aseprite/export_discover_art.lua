-- Rebuild discover_art.aseprite from discover_art_data.lua and export the
-- "How Discover works" masks: one PNG per scene and layer (ink, accent).
-- 1. python assets/aseprite/discover_art_src.py
-- 2. aseprite -b --script assets/aseprite/export_discover_art.lua   (run from the project root)
--    (or set the global ROOT to the project root, with a trailing slash, before dofile)
local root = ROOT or ""
local base = root .. "assets/aseprite/"
local out = root .. "plsync/web/static/sprites/discover/"
local scenes = dofile(base .. "discover_art_data.lua")
local W, H = 64, 36
local spr = Sprite(W, H, ColorMode.RGB)
local ink = spr.layers[1]
ink.name = "ink"
local accent = spr:newLayer()
accent.name = "accent"
-- preview colours only: the page uses the PNGs as alpha masks and colours them by theme
local colors = { ["#"] = Color{ r = 150, g = 150, b = 150, a = 255 }, ["+"] = Color{ r = 255, g = 255, b = 255, a = 255 } }
local function layerImage(scene, ch)
  local img = Image(W, H, ColorMode.RGB)
  for y, row in ipairs(scene.rows) do
    for x = 1, #row do
      if row:sub(x, x) == ch then img:drawPixel(x - 1, y - 1, colors[ch]) end
    end
  end
  return img
end
for i, sc in ipairs(scenes) do
  if i > 1 then spr:newEmptyFrame() end
  spr:newCel(ink, i, layerImage(sc, "#"), Point(0, 0))
  spr:newCel(accent, i, layerImage(sc, "+"), Point(0, 0))
  local tag = spr:newTag(i, i)
  tag.name = sc.name
end
spr:saveAs(base .. "discover_art.aseprite")
app.fs.makeAllDirectories(out)
for i, sc in ipairs(scenes) do
  for _, pair in ipairs({ { ink, "ink" }, { accent, "accent" } }) do
    local one = Sprite(W, H, ColorMode.RGB)
    one:newCel(one.layers[1], 1, pair[1]:cel(i).image, Point(0, 0))
    one:saveCopyAs(out .. sc.name .. "-" .. pair[2] .. ".png")
    one:close()
  end
end
print("exported " .. #scenes .. " scenes")
