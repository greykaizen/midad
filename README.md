# MIDAD (مِداد) — Unified Quran Rendering Engine & Compiler

**MIDAD** (*مِداد*, calligraphic ink) is Khushu's cross-platform Quran typography, layout, and rendering engine.

## Structure
- **`midad-core/`** — Pure Kotlin Multiplatform (`jvm` + `js`) rendering IR, binary codecs (`MIDAD` + `QVP1`/`QVL1`), layout engine (`Printed`, `Fitted`, `Adaptive`, `Reading`), Tajweed/Hifz/Theme style layers, hit-tester, and SVG exporter. Zero Android or browser runtime dependencies; imported directly into `khushu-engine` (JVM) and `midad-workbench` (JS).
- **`midad-compile/`** — Build-time Python (`uv` + `uharfbuzz` + `fonttools` + `freetype-py`) pipeline that normalizes QUL/quran.ws/mprea inputs into canonical `S0` word/layout tables, shapes scripts, deduplicates glyph geometry, cuts multi-rule ligatures, emits compact packs, and enforces Gates G1–G8.
- **`midad-workbench/`** — Bun + TypeScript + HTML5 Canvas2D visual workbench importing the compiled `midad-core` JS module for rapid multi-font visual iteration and automated Chromium pixel verification.
