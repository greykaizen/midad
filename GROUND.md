# MIDAD — Universal Quran Rendering Engine (Ground Document)

**Status:** thinking/planning baseline, 2026-11-30. Nothing here is implemented yet.
**Purpose:** a single reference to hand to other agents. It fixes the scope (fonts/scripts), the logical model, the chosen architecture, the data format sketch, the verification gates, and the build order.
**Location:** `Work/Khushu/midad/GROUND.md` (draft also kept at `~/.opencode/plan/midad-engine-ground.md`).

---

## 0. The decision in one paragraph

Do **not** build separate Mushaf and Unicode renderers. Compile every QUL script/font/layout into **one canonical pre-shaped word-glyph IR** at build time (agents do this), then render every style with **one MSDF/GPU-instanced runtime**. A "style" is just an `EditionDescriptor` that points at a compiled pack. Fixed mushaf pages and reflowable ayah text are the same word runs; the only difference is whether you consume the precomputed line map or re-flow the runs to the current width. Runtime never shapes Arabic, never loads 604 page fonts, never swaps fonts per page, and never parses tajweed markup.

---

## 1. Logical model (keep this fixed; it stops the confusion)

There are exactly **3 ways to put ink on a screen**:

| Primitive | Call | Who created the shape | Examples |
|---|---|---|---|
| Text | `drawText(string, font)` | font + shaper at runtime | Unicode scripts **and** QCF per-page glyph fonts — same software path |
| Blit | `drawImage(atlas, srcRect → dstRect)` | precomputed glyph masks + placements | QuranApp atlas, our MSDF atlas |
| Path | `drawPath(outline)` | precomputed vector outlines | quran.ws QVP, SVG |

A whole-page PNG is a degenerate blit (one image per page). There is a **fourth, orthogonal axis**: who decides positions — **pre-placed** (mushaf) or **computed now** (reflow). And a **fifth, orthogonal layer**: style (tajweed, theme, highlight, mask). Style is data applied after geometry, never a renderer.

**Consequence for MIDAD:** after compilation there is only one primitive (instanced MSDF blits), one position-source flag, one style engine.

---

## 2. Scope — the font/script list we are going to cover

Provenance IDs below are QUL resource IDs where known. Licensing is the user's responsibility; this list is about *availability and rendering value*. General OFL Arabic fonts are listed only as simple-script fallbacks — they are not mushaf fonts.

### Tier 1 — must ship first

| Style | Script dataset (QUL) | Font(s) | Layout source | Notes |
|---|---|---|---|---|
| **KFGQPC V4 1441H, Hafs, with tajweed** | quran.ws QVP pages + `.qvl` letter layer | none at runtime | quran.ws page data `data-v0.6.0` | Flagship. 147,255 reviewed tajweed spans, letter-level colour/hit-test. QUL's own V4 font is disabled for proofreading — use quran.ws pages instead. |
| **KFGQPC V2, Madani print, plain** | QPC V2 Glyph WBW **61** / ayah **80** | QPC V2 Font **249** (604 per-page glyph fonts) | QUL layout **1** / **5** | The standard print in QuranApp/mushaf.js/Quran.com; our current atlas is derived from this. |
| **Uthmani / QPC Hafs Unicode, ± tajweed** | QPC Hafs WBW **86** / ayah **312**; Tajweed WBW **58** / ayah **87** | QPC Hafs Font **245**; Quran Foundation `UthmanicHafs1Ver18` | QUL layout **4** / **27** | Text mode + per-character spans; the widest audience. |
| **IndoPak Nastaleeq** | Indopak Nastaleeq WBW **59** / ayah **89**; QPC Nastaleeq **52** | Indopak Nastaleeq **242**; KFGQPC Nastaleeq **462**; Digital Khatt Indopak **568** | QUL layouts **6, 7, 17** (13/15/16-line) | South Asian reading tradition; needs compatible font for waqf/ayah markers. |

### Tier 2 — next

| Style | Script | Font | Layout |
|---|---|---|---|
| KFGQPC V1 (1405H print) | QPC V1 Glyph WBW **57** / ayah **81** | QPC V1 Font **238** | layout **2** |
| Imlaei / Imlaei simple / Uthmani simple | **84, 60, 53, 82, 54** | open Naskh fallback (Noto Naskh Arabic / Scheherazade New / Amiri / Lateef — OFL, general Arabic, **not** mushaf fonts) | no fixed print |
| Digital Khatt V2 / V1 (stretchable kashida) | **48 / 85** | Digital Khatt V2 **247**, V1 **248** (variable OTF) | layouts **20, 22** |
| Tajweed on Unicode text | QUL `<rule>` markup **58** / quran.ws Tajweed corpus | styled spans/palette | any |

### Tier 3 — later / data-only

- **Other riwayat:** Warsh, Qalun, Duri, Sousi, Shubah, Bazzi. QUL scripts for Warsh; fonts QPC Warsh **583**, Qaloun **584**, Sousi **585**, Douri **586**, Shuba **587**. quran.ws Quran Text provides 7 editions with shared word IDs and ayah mapping (6,236 is **not** a constant — Warsh has 6,214, Duri 6,217, Sousi 6,218, Bazzi 6,220). Five mushafs are available as ayah-addressable SVG pages from quran.ws.
- **Decorations:** surah name fonts v1/v2/v4 **456 / 455 / 457**, V4 Surah Name Color Font **237**, surah header **458**, juz name **459**, surah/juz header fonts **591 / 593**, surah-name header SVGs; quran.ws `surah-names.woff2` and `ornaments.qvo` (frames/headers/ayah markers from 8 mushafs).
- **Deferred:** Kemenag/ISEP Misbah and the Muslim Pro bundled fonts — not openly obtainable, so cannot be compiled. Image-based scripts (Black Images **49**, Tajweed Images **50**) and Arabic Sign Language **575** — low value, high effort.

### Explicitly excluded from v1

Runtime font files, 604-font LRU caches, bitmap atlases, per-platform text shaping, OCR/page-image rendering, a font→vector compiler, Kemenag, QUL V4 glyph font.

---

## 3. Chosen architecture

```
  QUL script JSON/SQLite + QUL layout DB + downloaded font + tajweed markup
                              │
                    AGENT COMPILER (offline)
                              │
   ┌──────────────────────────┼───────────────────────────┐
   ▼                          ▼                           ▼
 shape words              dedupe + rasterize         pin spans to
 (HarfBuzz)               glyphs → MSDF atlas        text SHA-256
   └──────────────────────────┼───────────────────────────┘
                              ▼
                      STYLE PACK (per edition)
                              ▼
        RUST/WASM CORE → Web / Android / iOS / Flutter
                              │
              fixed line map OR reflow word runs
                              │
              one instanced MSDF draw per page
```

### 3.1 Offline compiler (`midad-compile`)

- Inputs: QUL script data, QUL mushaf layout, one font file (build-time download), tajweed markup, text edition digest.
- Steps:
  1. Normalize text into stable word keys (`surah:ayah:word`) and map to the engine's word IDs.
  2. Shape every **unique** word once with HarfBuzz → glyph IDs, advances, offsets, letter/mark segmentation.
  3. Dedupe glyphs; rasterize to an **MSDF** atlas (`msdfgen`/`msdf-atlas-gen` pipeline); store MTSDF if per-letter colour needs true distance in alpha.
  4. Emit `words` runs, `lines` ranges, `spans`, `palette`, `meta` into one pack.
  5. For Digital Khatt variable fonts, precompute stretchable kashida deltas per word for reflow justification.
- Runs in Bun/TypeScript first (HarfBuzz via WASM); may be ported to Rust once formats stabilize.

### 3.2 Runtime core

- Rust core compiled to **WASM** for web, JNI/Android, Swift/iOS, Dart FFI/Flutter. Thin wrappers draw only.
- One primitive: **instanced MSDF quads** — `{position, UV, colour}` per glyph; one texture; one draw call per page.
- Layout: fixed (mushaf) or reflow (ayah) from the same word runs; no re-shaping at runtime.
- Style engine: layers (base/theme/highlight/selection/top), handles to restyle/unstyle, selectors down to letter/mark — semantics borrowed from quran.ws.
- Hit-testing: word/letter boxes computed at compile time, gap-aware fallback between words.
- Extras: highlight bands, mask/reveal, crop-to-SVG, search over normalized text forms, passage layout for cards/tooltips.

### 3.3 Data format sketch

```
pack/
  meta.json      edition, riwayah, counting system, script, layout, font provenance, digests
  words.bin      per word: glyph run (gid, xAdvance, xOffset, yOffset), letter spans, word ID
  lines.bin      page → line → [firstWord, lastWord], centered flag, line type
  spans.bin      rule ID + char offsets, pinned to meta.textSha256
  palette.json   rule ID → colour index; themes resolve at draw time
  atlas.png      MSDF/MTSDF RGB(A) texture
  atlas.json     glyph rects, bearing, advance, pxRange
  boxes.bin      word/letter boxes for hit-testing
```

Packs are downloaded on demand per style. Users never download raw fonts for rendering; fonts remain build inputs. Optional: ship an on-device compiler path for user-supplied fonts later.

---

## 4. Verification (non-negotiable for a sacred text)

1. **Text integrity:** digest of the exact edition string; every span pack records the digest it was computed against.
2. **Golden pages:** capture all 604 pages × every edition, compare pixel-by-pixel against a reference, gate on any diff. Borrow Tarteel's page-comparison tool and human proofreading step.
3. **Colour diff:** compare rendered tajweed colours against a published coloured mushaf.
4. **Span parity:** test decoded spans against a known oracle (mprea's Frida oracle style: exact start/end/rule/colour).
5. **Performance budget:** frame time, allocations per cached frame, page-load time, memory. Targets informed by quran.ws measurements (cached draw <1 ms, zero allocations; page load ~2–5 ms).

---

## 5. Build order

1. **Tooling spike (Bun + web):** load quran.ws demo data, prove WebGL MSDF instancing with a small glyph set. Establish pack format.
2. **Compiler for KFC V2:** we already have QUL layout, corpus, and a device-verified atlas output to compare against. Prove pixel parity.
3. **Runtime core + fixed layout:** render a full 604-page KFC V2 mushaf in the browser; add hit-test, highlight, theme.
4. **Uthmani Unicode + tajweed spans:** text mode, per-character colour, reflow.
5. **IndoPak Nastaleeq:** compatible font, layout variants, kashida justification.
6. **KFGQPC V4 via quran.ws backend** (or compile its pages into the same pack format) — flagship tajweed style.
7. **Port core to Android/iOS/Flutter** once the web format is frozen.
8. **Tier 2/3 styles** and the optional font→vector compiler.

---

## 6. Why this wins

- vs 604 per-page fonts: no font I/O, no LRU, no 50–320 MB, no platform shaping drift.
- vs bitmap atlas: zoom is crisp at any size; colour is per instance, not baked.
- vs vector paths: cheaper draws and smaller packs; vectors remain available for export only.
- vs CSS/TextView spans: colour computed offline, no runtime analysis.
- vs quran.ws: same feature set, but for **every** QUL style, not one mushaf.

---

## 7. Open decisions

1. MSDF vs MTSDF vs dual-layer masks for per-letter tajweed colour on glyph fonts.
2. Fixed line map for all styles, or allow limited reflow even in mushaf mode (quran.ws supports line-spacing reflow).
3. Where to store word IDs: QUL's ~83,668 tokens vs quran.ws's 77,432 numbered words — need a permanent mapping table with token-type filtering (ayah markers, waqf signs).
4. Whether to make the Rust core canonical from day one, or keep Bun/WASM compiler + TS runtime until the format is frozen.

---

## 8. Sources

- QUL scripts: <https://qul.tarteel.ai/resources/quran-script>
- QUL script docs: <https://qul.tarteel.ai/docs/quran-script>
- QUL fonts: <https://qul.tarteel.ai/resources/font>
- QUL glyph-based fonts (V1/V2/V4): <https://qul.tarteel.ai/docs/glyph-based>
- QUL mushaf layouts (30+ editions): <https://qul.tarteel.ai/mushaf_layouts>
- QUL layout docs: <https://qul.tarteel.ai/docs/mushaf-layout>
- Quran.ws engine reference: <https://quran.ws/docs/reference/quran-engine>
- Quran.ws "how it works": <https://raw.githubusercontent.com/quran-ws/quran-engine/main/docs/HOW-IT-WORKS.md>
- Quran.ws measured benchmarks: <https://raw.githubusercontent.com/quran-ws/quran-engine/main/docs/MEASURED.md>
- Quran.ws choosing a block / coverage: <https://quran.ws/docs/start/choosing-a-block/>
- Quran.ws Tajweed corpus: <https://quran.ws/blocks/quran-tajweed/>
- Tarteel, *From Page to Screen*: <https://tarteel.ai/blog/from-page-to-screen-rethinking-quran-rendering-for-the-digital-age/>
- Quran Foundation font rendering guide: <https://api-docs.quran.com/docs/tutorials/fonts/font-rendering/>
- `mushaf.js` (QCF V2 web reference): <https://github.com/YouBar/mushaf-js>
- `open-quran-view`: <https://github.com/adelpro/open-quran-view>
- `qcf_quran_lite` (Flutter reference): <https://pub.dev/packages/qcf_quran_lite>
- `QuranApp` atlas engine (local reference): `Work/Khushu/QuranApp/app/src/main/java/com/quranapp/android/utils/reader/atlas/`
- `mprea` recovered Muslim Pro span engine (local reference): `Work/Khushu/mprea/impl/quran_render/`, `06-qul-rendering.md`
- MSDF atlas generator: <https://github.com/Chlumsky/msdf-atlas-gen>
