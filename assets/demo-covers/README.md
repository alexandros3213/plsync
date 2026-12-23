# Covers of the demo library

Sixteen invented album covers for the players' built-in demo library
(`clients/core/src/demo.rs`). They are drawn in SVG by hand for plsync, so there
is no real artwork in the project. Each page shows eight covers, 400 px each.

To change one: edit the SVG, open the page in a browser at 120 % (480 px per
cover), take a screenshot and cut it into `clients/core/assets/demo-covers/al<artist><album>.jpg`
(JPEG, quality 80). The numbers are the positions in `ARTISTS` in `demo.rs`.

| `covers-1.html` | al00 al01 al30 al51 / al70 al71 al61 al60 |
|---|---|
| `covers-2.html` | al10 al11 al20 al21 / al31 al40 al41 al50 |
