# NOTICE

playthru is a toolkit for making video-game-style music videos (Godot 4 + Python + Blender).
Licence: MIT, see LICENSE.

This repository contains **code and data schemas only**. It does not contain, and must not receive:
- meshes, textures, photos or likenesses of real people, song audio, renders, or generated art from any project;
- third-party datasets (motion capture etc.): those are fetched by downloader scripts listed in
  `motion/catalog.schema.json`-style catalogs, each entry carrying its own source URL, licence and credit line;
- secrets of any kind (API keys live in the user's ~/.config, never in this tree).

Third-party software this toolkit runs with (not bundled): Godot Engine (MIT), Blender (GPL-3.0, run as an
external program), NumPy / SciPy (BSD-3-Clause), Node.js + puppeteer-core (MIT/Apache-2.0, review-page checks only).
Ported code: godot/addons/playthru/world/ ports three.js algorithms (MIT, Copyright (c) 2010-2024 three.js authors).
Credits for anything bundled or downloaded: docs/ATTRIBUTION.md.
