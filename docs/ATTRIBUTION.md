# Attribution / licence ledger

Single source of truth for everything in (or fetched by) playthru that is not original code.
Projects generate their end credits from this file + their own motion catalog at picture lock.

| item | where | source | licence | credit line | redistributed? |
|---|---|---|---|---|---|
| 100STYLE dataset (BVH walk styles) | fetched by motion/download.py, catalog motion/catalog.example.json | Zenodo record 8127870 (Mason, Starke, Komura, DOI 10.1145/3522618) | CC BY 4.0 | 100STYLE dataset – Ian Mason (CC BY 4.0) | no (downloader only) |
| CMU Graphics Lab Motion Capture Database | fetched by motion/download.py | mocap.cs.cmu.edu | free for all uses incl. in commercial products; no direct resale | acknowledgement text stored verbatim in the catalog | no (downloader only) |
| three.js geometry / matrix / colour / extrude algorithms (ported to GDScript, not bundled as JS) | godot/addons/playthru/world/ | github.com/mrdoob/three.js | MIT | Copyright (c) 2010-2024 three.js authors | yes (ported code) |
| synthetic test content (stick figures, stand-in characters, test-pattern clips, primitive scenes) | generated at test time (qa/tests, cast/tests, motion/tests, review/tests, godot/tests) | this repo | MIT (repo licence) | - | generated, not stored |

Downloaded-not-bundled data is listed per entry in the motion catalog (`motion/catalog.example.json`),
fields `source`, `licence`, `credit`. Rule: ship the downloader + catalog entry, not the data, unless the
licence clearly allows redistribution (CC0, or CC BY with this ledger updated).

## three.js (MIT) notice

Applies to godot/addons/playthru/world/ (ports of three.js algorithms).

Copyright (c) 2010-2024 three.js authors

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright notice and
this permission notice shall be included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED
"AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
