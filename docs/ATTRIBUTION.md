# Attribution / licence ledger

Single source of truth for everything in (or fetched by) playthru that is not original code.
Projects generate their end credits from this file + their own motion catalog at picture lock.

| item | where | source | licence | credit line | redistributed? |
|---|---|---|---|---|---|
| 100STYLE dataset (BVH walk styles) | fetched by motion/download.py, catalog motion/catalog.example.json | Zenodo record 8127870 (Mason, Starke, Komura, DOI 10.1145/3522618) | CC BY 4.0 | 100STYLE dataset – Ian Mason (CC BY 4.0) | no (downloader only) |
| CMU Graphics Lab Motion Capture Database | fetched by motion/download.py | mocap.cs.cmu.edu | free for all uses incl. in commercial products; no direct resale | acknowledgement text stored verbatim in the catalog | no (downloader only) |
| synthetic test content (stick figures, stand-in characters, test-pattern clips, primitive scenes) | generated at test time (qa/tests, cast/tests, motion/tests, review/tests, godot/tests) | this repo | MIT (repo licence) | - | generated, not stored |

Downloaded-not-bundled data is listed per entry in the motion catalog (`motion/catalog.example.json`),
fields `source`, `licence`, `credit`. Rule: ship the downloader + catalog entry, not the data, unless the
licence clearly allows redistribution (CC0, or CC BY with this ledger updated).
