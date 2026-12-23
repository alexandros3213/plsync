-- Export the favicon and badges from their .aseprite sources.
--   aseprite -b --script assets/aseprite/export_sprites.lua   (run from the project root)
--   (or set the global ROOT to the project root, with a trailing slash, before dofile)
-- The mascot sheet itself comes from export_mascot.lua; this only takes its
-- first idle frame (all layers) as the 48x48 favicon.
local root = ROOT or ""
local base = root .. "assets/aseprite/"
local out = root .. "plsync/web/static/sprites/"
local m = app.open(base .. "mascot.aseprite")
local face = Image(m.width, m.height, ColorMode.RGB)
face:drawSprite(m, 1)
local fav = Sprite(m.width, m.height, ColorMode.RGB)
fav:newCel(fav.layers[1], 1, face, Point(0, 0))
fav:saveCopyAs(out .. "favicon.png")
fav:close()
m:close()
for _, n in ipairs({"gem", "shield"}) do
  local spr = app.open(base .. n .. ".aseprite")
  spr:saveCopyAs(out .. n .. ".png")
  spr:close()
end
print("exported favicon (" .. face.width .. "x" .. face.height .. "), gem, shield")
