# MIDAD — pipeline specification

**Date:** 2026-11-30
**Status:** specification only. No code written.
**Companion:** `RESEARCH.md` (evidence and sources). This document is the contract.

---

## 0. What this document fixes

Three things, and nothing else:

1. **Input** — the exact source classes the pipeline accepts, and their schemas.
2. **Output** — the exact pack the engine consumes. This is the interface. The
   engine never sees a font, a shaper, or a script.
3. **The mapping between them** — which pack fields each user-facing capability
   needs, so nothing is built that no feature reads, and no feature is promised
   that the pack cannot serve.

If a decision is not in this document, it is not decided.

---

## 1. The contract in one page

```
  INPUT                      BUILDER                       OUTPUT            ENGINE
  ─────                      ───────                       ──────            ──────
  artwork (per-page SVG/AI)                                 pack/
  font + Unicode text    ──▶  S0 base                     ──▶  meta.json   ──▶  one Rust core
  glyph font + codes          S1 geometry                     words.bin        no shaping
  layout (QUL)                S2 segmentation                 ayahs.bin        no fonts
  tajweed spans               S3 letter layer                 lines.bin*       no script
                              S4 style binding                letters.bin      draws outlines
                              S5 emit + gates                 spans.bin        answers queries
                                                              atlas.bin        answers queries

  * lines.bin exists only in fixed mode. Its absence is what makes a pack reflow.
```

**The engine's only job:** load a pack, compute geometry, colour and hit-tests,
hand the host a draw list. It never shapes, never loads a font, never parses
markup, never knows which mushaf or script it is rendering.

**The builder's only job:** turn any source into that pack, and prove it with
gates.

That is the whole architecture. Everything below is detail.

---

## 2. Input

Three source classes. Every style in scope is one of these, or a combination.

### 2.1 Class A — artwork

Per-page vector artwork where each word is already a tagged group of outlines.

| Property | Value |
|---|---|
| Example | KFGQPC Madani Hafs 1441H, 604 `.ai`/SVG pages |
| Word identity | group tagged `surah:ayah:word` |
| Letter identity | **not present** — must be derived (S3) |
| Geometry | absolute page coordinates, page units |
| Status | ships today via quran.ws |

**Requirement:** every word group carries its key. Without keys the builder
cannot join to the base table and the page is rejected.

### 2.2 Class B — font + Unicode text + layout

The text path. Any script, any riwayah, any font.

| Property | Value |
|---|---|
| Text | Unicode string per word, from QUL script data |
| Font | TTF/OTF/WOFF2 — QPC Hafs, KFGQPC, IndoPak Nastaleeq, DigitalKhatt, Imlaei |
| Layout | QUL `pages`/`words` join — fixed line map, or none (reflow) |
| Letter identity | **derivable** — HarfBuzz clusters, then geometric division where a glyph covers several letters |
| Geometry | glyph outlines + advances + offsets from shaping |
| Status | **needs a builder run.** This is the work. |

### 2.3 Class C — glyph font + codes

Per-page fonts where one glyph is one whole word.

| Property | Value |
|---|---|
| Example | QCF V1 (604 fonts), QCF V2 (604 fonts), QCF V4 (disabled upstream) |
| Text | PUA code points per word, from the script dataset (`code_v1`/`code_v2`) |
| Layout | QUL layout, required — the glyph has no advance to reflow with |
| Letter identity | **not available** — one glyph is one word, no letter division possible |
| Status | available, word-level addressing only |

### 2.4 What is explicitly not an input

- Page images (PNG/JPEG) — no addressing, no colour, dead end
- Runtime font files — the engine never loads a font
- Tajweed markup as HTML — spans only, as positions
- Any source without word keys

---

## 3. S0 — the canonical base

Every source class joins here. This is the only thing all three share.

```
word_table
  word_index      int      stable id, referenced by layout
  word_key        text     "surah:ayah:word"
  surah, ayah     int
  token_type      enum     word | ayah_marker | waqf_sign | sajda | rub_el_hizb
  text_uthmani    text
  text_imlai      text
  text_search     text     normalised, marks stripped, variants folded
  text_digest     bytes    sha256 of the exact edition string

layout_table
  page_number     int
  line_number     int
  line_type       enum     ayah | surah_name | basmallah
  is_centered     bool
  first_word_id   int  →  word_table.word_index
  last_word_id    int  →  word_table.word_index
  surah_number    int      for surah_name lines
```

**Source:** QUL mushaf layout export (SQLite or JSON) joined to QUL script data.
The join is `first_word_id`/`last_word_id` → `word_index`. That is the base.

**Rules:**
- One base per `(riwayah, counting_system)`. Hafs/Kufi is the default; Warsh has
  6,214 ayahs, Duri 6,217, Sousi 6,218, Bazzi 6,220 — 6,236 is not a constant.
- `token_type` is mandatory. Ayah markers and waqf signs are not words; counting
  them as words is the classic 83,668-vs-77,432 mismatch.
- `text_digest` is per edition and is what every span pack is pinned to.

**Gate S0:** every word referenced by the layout exactly once; word count per
ayah matches the edition; digest recorded.

---

## 4. S1 — geometry acquisition

Per source class, produce the same intermediate: **outlines in page units, with
a word assignment**.

| Class | How |
|---|---|
| A — artwork | parse the page file, take word groups as-is. Lossless. |
| B — font | shape with HarfBuzz → glyph ids, advances, offsets. Extract glyph outlines from `glyf`/`CFF`. Position by the shaper's output, then by the layout line map. |
| C — glyph font | map word → PUA code point → glyph id in the page font. Take the glyph's outline and advance. Position by the layout line map. |

**Output of S1:** for each page, a list of paths with `{outline, word_index,
kind, mark, family, flags}` plus the placement transform.

**Gate S1:** every word in the layout has at least one path; every path belongs
to exactly one word or one decoration; no path is orphaned.

---

## 5. S2 — segmentation

Turn paths into addressable runs: words, and where possible letters.

### 5.1 Word runs

Already known from S1. Emit `{first_path, path_count, surah, ayah, word,
line_index, ayah_fragment_index}`.

### 5.2 Letter division — the hard step

Three cases, in increasing difficulty:

| Case | Method | Result |
|---|---|---|
| One glyph per letter | HarfBuzz cluster → character index | exact |
| One glyph per word (Class C) | none possible | word-level only, by design |
| One glyph covering several letters (lam-alef, joined forms) | **geometric division** | approximate, needs gates |

For the third case the tool exists: `medinamushafanalyzer` (DigitalKhatt, MIT,
sponsored by Tarteel). It decides where a joined stroke divides between letters
from the outline geometry. quran.ws's letter layer is built from its output.

**Stated limit, carried forward:** the division is a convention, not a fact of
the print. `quran-svg-elements` says it "quotes no accuracy figure, because it
measured none." Cut edges can differ from the artwork by under 0.0125 units.
This is acceptable for colouring and hit-testing; it is **not** acceptable as a
source of print-exact outlines. Words archive for print, letter layer for
addressing.

**Gate S2:** every letter's offset points at its own character in the word text;
letter count matches the source index; body and mark members partition the word's
paths.

---

## 6. S3 — letter layer

The optional per-page file that makes letter-level colour and hit-testing
possible. It does not change the page; it adds pieces.

```
letters.bin (per page)
  page_digest      u64      refuses the layer if the page differs
  letters[]        {word, at (code-point offset), text, members[]}
  members[]        {path | piece, flags: body | mark}
  pieces[]         {source_path, geometry coded against that path}
```

**Rule:** a path is drawn whole while all its letters share one colour. When one
letter needs its own colour, the engine swaps the path for its pieces. This is
what makes tajweed colour cheap: no per-letter glyph splitting at runtime.

**Gate S3:** attaching the layer changes no drawing when no letter rule is
active; a colour on one letter swaps exactly the affected paths; reattaching to
a different page is refused.

---

## 7. S4 — style binding

Tajweed, theme, highlight are **data**, applied after geometry.

```
spans.bin
  text_digest      bytes    must match the base edition
  spans[]          {start, end, rule_id}    character offsets in the ayah
palette.json
  rule_id → colour index    themes resolve at draw time
```

**Source:** the quran.ws Quran Tajweed corpus — 182 authored rules, 127
producing spans, 147,255 spans over 6,235 ayahs, CC BY 4.0, tied to a digest of
the exact text.

**Hard constraint:** spans are edition-bound. The corpus is explicitly "not for
annotating your own text edition." For a different script (IndoPak) you need
QUL's own tajweed markup (scripts 58 / 87) and a separate span pack.

**Gate S4:** every span's digest matches the base; every offset lands inside its
ayah; no span crosses an ayah boundary.

---

## 8. Output — the render-unit model

The pack is not organised around pages. It is organised around **words**, and
page and ayah are two views over them.

```
WORD   the atom. text forms, letter segmentation, geometry.
AYAH   an ordered word range + ayah marker + tajweed spans. Renderable anywhere.
PAGE   an ordered list of line ranges. A presentation binding, not a container.
```

Neither page nor ayah owns a word. A word belongs to one ayah and appears on one
page, but it can be **rendered** in a card, a notification, a share image or a
search result without either. That is the level the model has to sit at.

### 8.1 The 2×2 that one flag hid

Two independent questions, not one:

| | **fixed lines** (precomputed) | **reflow** (computed at render) |
|---|---|---|
| **artwork geometry** | Madani mushaf — 604 pages, absolute outlines | passage from a page — card, tooltip, share image |
| **font geometry** | QUL fixed layout + Unicode font | ayah reading view, any width |

All four cells are real and shipped somewhere:

- quran.ws fills the top row — pages, plus `qvp_passage_*` for passages.
- QUL layout 4/27 fills the bottom-left — a fixed mushaf page for Unicode text.
- Tarteel's ayah mode fills the bottom-right.

So `position_source` is not one flag. It is two:

```
geometry_source:  artwork | font
position_source:  fixed   | reflow
```

They correlate in practice but are not the same thing. Collapsing them is what
made the earlier spec too low-level.

### 8.2 What each cell needs

| | fixed lines | reflow |
|---|---|---|
| **artwork** | `lines.bin` + absolute paths + `boxes.bin` | absolute paths + advances derived from outlines |
| **font** | `lines.bin` + glyph ids + advances | glyph ids + advances only |

The structural discriminator: **`lines.bin` exists only in the fixed column.** In
reflow there are no lines to store — line breaking is a runtime decision against
the container width. A pack that carries `lines.bin` is fixed. A pack that does
not is reflow. That is not a flag, it is a shape.

### 8.3 The pack

```
pack/
  meta.json       style id, riwayah, counting system, script,
                  geometry_source, position_source, font provenance,
                  data version, text digests, gate results
  words.bin       per word: word key, text forms, ayah ref, page ref,
                  geometry (path run | glyph run), letter range
  ayahs.bin       ayah → [first_word, last_word], ayah marker ref, span range
  lines.bin       FIXED ONLY: page → line → [first_word, last_word], centered, type
  letters.bin     per word: letter segmentation + piece geometry (optional)
  spans.bin       tajweed spans, pinned to digest (optional)
  palette.json    rule → colour (optional)
  atlas.bin       page/surah/juz/hizb index, cross-page lookup
  boxes.bin       word and letter boxes (fixed: precomputed; reflow: derived)
```

`ayahs.bin` is the reflow unit. `lines.bin` is the fixed unit. `words.bin` is
shared by both.

### 8.4 Storage unit

- **fixed / artwork** → one file per page, as quran.ws does. 604 files.
- **reflow / font** → one file per ayah, or per surah. 6,236 or 114 files.
- **both** → word runs stored once, indexed twice.

Never one concatenated blob. The unit is whatever the mode navigates by: a page
in mushaf mode, an ayah in reading mode.

### 8.5 Passage rendering

Taking an ayah out and rendering it freely is not a special case. It is the
reflow path applied to a word range. Needs: the ayah's word range, each word's
geometry, and advances to break lines. No page, no line map, no ornament frame
unless the caller wants the ayah marker.

quran.ws does this from page data (`qvp_passage_*`), which works because a word's
outline does not change when it moves to a new row. What it cannot do is give
typographic spacing, because it measures advances from outlines rather than from
a font. For a card that is fine. For a full reading view it is not.

### 8.6 Line-breaking quality — where "weird breaks" come from

Reflow has three failure modes that a fixed line map never has:

1. **Breaking inside a cluster.** Arabic must break at word boundaries only.
   Breaking inside a lam-alef or a base+mark cluster produces disconnected
   letterforms. The breaker must treat a cluster as atomic.
2. **No justification.** Fixed pages are justified by the calligrapher. Reflow
   either stretches (kashida, DigitalKhatt) or goes ragged-right. Stretching
   without kashida distorts the script; ragged-right looks wrong next to a
   mushaf. This is a design decision, not a rendering detail.
3. **Inconsistent line fill across ayahs.** Each ayah reflowed independently
   leaves a ragged block. A reading view needs the ayahs of a passage broken as
   one paragraph, not one ayah at a time.

That is why reflow is a different product surface, not a flag on the mushaf
renderer.

**What the pack never contains:** a font file, a font name the engine reads, a
shaping table, HTML, or per-page bitmaps.

### 8.7 Freeing the page — three scales that are currently fused

A mushaf page fuses three things that should be independent.

1. **Word sequence** — never changes. Sacred.
2. **Line assignment** — which words share a line. The calligrapher's decision.
3. **Visual layout** — rows, pitch, container, frame.

On a printed page all three are one thing, because the page frame fixes the
pitch: `page height / line count`. That is exactly why a page "can't resize
properly". Change the container and you either letterbox it (empty paper above
and below) or distort it. There is no third option while the frame owns the
rhythm.

Free them:

| Scale | Mushaf | Reading |
|---|---|---|
| word sequence | fixed | fixed |
| line assignment | **fixed** (spatial memory) | free |
| visual layout | **free** | free |

The line map becomes data. The frame becomes a preset. The rhythm becomes a
parameter. That is what "freeing the page" means concretely — not breaking
anything, but stopping the frame from owning the layout.

#### The four modes

A ladder of how much of the page you keep:

| Mode | Line map | Frame | Rhythm | Use |
|---|---|---|---|---|
| **Printed** | fixed | yes | derived from page | exact reproduction |
| **Fitted** | fixed | no | fills container | phone, no empty paper |
| **Adaptive** | fixed | no | variable, may split a line | narrow screens |
| **Reading** | none | no | free | ayah view, cards |

**Printed → Fitted is the big win.** Same line breaks, same word order, no
letterboxing, page grows to fill the container. Spatial memory intact because the
line map did not move.

**Adaptive is the extension quran.ws does not do.** When a logical line does not
fit the width, it occupies two or more visual rows. Line identity is kept as
metadata, so the renderer still knows which logical line each row belongs to.
Word order untouched. This is not reflow: you are not re-deciding the line map,
only splitting a line that was already decided.

#### Variable rhythm, with a floor

quran.ws already parameterises pitch (`lineSpacing`, `lineGap`, `fillHeight`,
`nominalLines`). Its constraint, quoted:

> "Printed lines are not equally tall, and ink often reaches into the line above,
> so the engine snaps nothing to a grid. Spacing only opens up: the printed
> spacing is the floor, and the width is always the screen's width."

That floor is geometric, not stylistic. A line's ink has a top and a bottom in
page units. So:

```
pitch(line)  = max(inkHeight(line), minPitch)
pageHeight   = sum(pitch) + sum(gaps)
```

Content-driven height, not frame-driven. Resizing is then just recomputing pitch
and scale — which is what "resize properly" actually means.

#### The hard constraint, stated plainly

Because spacing only opens up, a mushaf page has a **minimum height at a given
width**. Sum its lines' ink heights; that is the floor. If the container is
shorter, you scroll or you shrink. You cannot compress a mushaf page below its
ink.

That is geometry, not a design choice. Any plan promising a mushaf page "fits
any screen" is lying. What you can promise: no letterboxing, no distortion, and
content-driven height.

#### What this changes in the pack

- `lines.bin` gains per-line **ink extent** (top, bottom) in page units. Without
  it the renderer recomputes from outlines on every layout; with it, layout is
  arithmetic.
- `meta.json` gains `frame: none | ornaments`, so the frame is a render choice,
  not a data assumption.
- The layout call takes: container width, optional height, pitch mode, scale
  mode. Nothing about pages.

**Mushaf mode never breaks a word cluster.** Clusters are atomic everywhere. The
only thing that ever splits is a *line*, only in Adaptive mode, and only at word
boundaries.

### 8.8 The layout contract

One call. It returns a transform and a row list. It draws nothing.

```
layout({
  containerW, containerH?,      // containerH omitted = content-driven height
  mode: 'printed'|'fitted'|'adaptive'|'reading',
  frame: 'none'|'ornaments',
  pitchMode: 'ink'|'uniform'|'fill',
  scaleMode: 'fitWidth'|'fitBoth'|'fixed',
}) → {
  scale, ox, oy,
  rows: [{ logicalLine?, words: [{word, x, y}], top, bottom }],
  contentH,
  overflow: 'none'|'scroll'|'shrink',
}
```

- `printed` requires a frame and derives pitch from the page.
- `fitted` drops the frame, keeps the line map, fills the width.
- `adaptive` may emit more rows than logical lines; each row carries its
  `logicalLine`.
- `reading` ignores the line map entirely and breaks by container width.

`overflow` is the honest answer to "it does not fit": the caller scrolls or
shrinks. The engine never silently distorts to make it fit.

---

## 9. Capability matrix — feature → required fields

This is the check that nothing is built for nothing. Each capability the user
listed, and the exact pack data it needs.

| Capability | Needs | Missing → feature unavailable |
|---|---|---|
| **Tajweed colour per letter** | `letters.bin` + `spans.bin` + `palette.json` | no letter layer → word-level colour only |
| **Recitation highlight (word)** | `boxes.bin` word boxes + `words.bin` | — |
| **Recitation highlight (letter)** | `letters.bin` + letter boxes | word-level only |
| **Memorisation: hide/reveal by word** | `words.bin` + `lines.bin` + ayah grouping | — |
| **Memorisation: by voice** | word boxes + timing segments (audio data, not pack) | pack is sufficient; audio is separate |
| **Zoom** | vector outlines (all packs have them) | — |
| **Reflow for small screen** | `ayahs.bin` + advances + cluster-atomic breaker | fixed-only pack (has `lines.bin`, no `ayahs.bin`) cannot reflow |
| **Render one ayah anywhere** (card, share, tooltip) | `ayahs.bin` word range + word geometry + advances | fixed-only pack can only render whole pages |
| **Resize without letterboxing** | `lines.bin` ink extents + `frame: none` | frame-bound pack can only fit, never fill |
| **Fit a narrow screen** | ink extents + Adaptive mode (split a logical line at word boundaries) | Printed mode only → shrink or scroll |
| **Change paper and ink** | `palette.json` + theme layer | — |
| **Word under a finger** | `boxes.bin` word boxes, gap-aware | — |
| **Letter under a finger** | `letters.bin` + piece geometry | word-level only |
| **Search** | `words.bin` text forms + `atlas.bin` | needs `text_search` normalisation |
| **Select a range** | `words.bin` keys + `atlas.bin` citation | — |
| **Crop an ayah to SVG** | outlines + `words.bin` ayah ranges | — |

**Read this table as the build order.** Any pack field that appears in no row is
not built. Any row whose fields are all present is a shippable feature.

---

## 10. Coverage — what each style costs

| Style | Mode | Source class | Letter addressing | Status |
|---|---|---|---|---|
| Madani Hafs, plain | mushaf | A | yes (analyzer) | **ships today** |
| Madani Hafs, tajweed | mushaf | A + spans | yes | **ships today** |
| Uthmani | mushaf | A (same rasm) | yes | same pack as Madani |
| QCF V1 (1405H) | mushaf | C | **no** — word only | available, limited |
| IndoPak Nastaleeq | mushaf | B | **needs builder run** | the work |
| IndoPak Nastaleeq | unicode | B | needs builder run | the work |
| QPC Hafs Unicode | unicode | B | yes (clusters) | builder run |
| Imlaei / simple | unicode | B | yes (clusters) | builder run |
| Other riwayat | either | B | yes | builder run per riwayah |

**The honest summary:** Class A styles ship today because someone already did the
artwork split. Class B styles are the pipeline's real job, and IndoPak is the
first one that matters because it has neither page art nor a letter layer.

---

## 11. Gates

Non-negotiable for a sacred text. Each gate names what it proves.

| Gate | Proves | Method |
|---|---|---|
| **G1 text digest** | the pack matches the edition | sha256 of the edition string, recorded in `meta.json` |
| **G2 word coverage** | no word lost or duplicated | every `word_index` referenced exactly once by the layout |
| **G3 render identity** | geometry is faithful | render source and pack at 4×, fail above 0.05% differing pixels |
| **G4 letter partition** | letters tile the word | body+mark members partition every path; no overlap, no gap |
| **G5 span parity** | tajweed offsets are right | decode spans against a known oracle: exact start/end/rule |
| **G6 colour diff** | colours match a published mushaf | compare rendered colours to a reference coloured mushaf |
| **G7 hit-test** | touch resolves correctly | sample points on a grid, assert each names the ink's word/letter |
| **G8 perf budget** | it is fast enough | page load, cached draw, allocations per frame |

**G3 is the one the previous plan could not run**, because it named a reference
that does not exist. The fix: the reference is the **source**, not another
engine. Convert from source, render back, compare to source. quran.ws does
exactly this and all 604 pages pass.

---

## 12. Size — dev vs ship

**Decision (user, 2026-11-30): size is not a constraint for local development.
Packs ship on demand. Do not optimise for size while building.**

That splits the concern cleanly:

| | Local development | Shipping |
|---|---|---|
| Pack compression | none — raw, uncompressed | brotli per file |
| Styles built | all in scope, all riwayat | only what the user selects |
| Delivery | files on disk | per-page fetch, on demand |
| Size budget | **not a gate** | a gate, measured at ship time |

### 12.1 The constraint that survives

Size is not a gate locally, but **the pack must be split by its navigation unit,
never one concatenated blob.** That is a format decision and it is expensive to
reverse.

- **Mushaf / fixed** → one file per page, plus one atlas. 604 files, as quran.ws
  does. A reader loads the page it shows and frees the one it left.
- **Reflow** → one file per ayah, or per surah. There is no page to navigate by,
  so per-page files would be the wrong unit.

Build it that way from day one and on-demand shipping is a packaging step, not a
refactor.

### 12.2 Measured figures, for later

Recorded here so ship-time sizing does not require re-research. These are
quran.ws's own numbers from `docs/MEASURED.md`:

| Item | Measured |
|---|---|
| 604 page files raw | 81.2 MB |
| 604 page files, brotli -q 11 | 37.2 MB |
| 604 letter layers raw | 8.3 MB |
| 604 letter layers, brotli | 3.9 MB |
| wasm engine | 527 KB |

quran.ws marketing says "26 MB as one bundle." That does not reconcile with the
measured release above. [UNSOURCED: the 26 MB claim is marketing copy; the table
is from `docs/MEASURED.md`.] Treat 41 MB brotli as the working figure for pages
plus layers until someone reproduces 26 MB.

**None of this gates development.** It gates the day you decide what to ship.

---

## 13. Build order

**Dev policy:** build everything raw and uncompressed. Size is not a gate until
shipping. The only structural rule is: split by navigation unit (§12.1).

Build the **mushaf path first**, because it is the one with a known-good
reference to prove gates against. Then build the reading path, which is a
different surface and not a flag on the first.

### Track 1 — mushaf (fixed / artwork)

1. **S0 base** — QUL join for Hafs, with `token_type` and digests. Gates G1, G2.
2. **Class A consumption** — use quran.ws packs as-is. Prove G3, G7, G8 against a
   known-good source before writing any builder.
3. **S4 spans** — bind the tajweed corpus to the base. Prove G5, G6.

After step 3 you have a letter-accurate, tajweed-coloured Madani mushaf with **no
builder of our own**. That is the milestone that de-risks everything after it.

### Track 2 — reading (reflow)

4. **`ayahs.bin` + reflow core** — ayah word ranges, advances, cluster-atomic
   line breaking. Prove G3 against the font's own rendering at several widths.
5. **Passage layout** — break a multi-ayah passage as one paragraph, not per
   ayah. This is what makes a reading view look right rather than ragged.
6. **Justification decision** — kashida (DigitalKhatt) or ragged-right. A design
   call, made once, recorded in `meta.json`.

### Track 3 — the builder

7. **Class B builder, Unicode first** — HarfBuzz → outlines → pack, reflow mode.
8. **S2/S3 letter division** — integrate `medinamushafanalyzer` logic for the
   ligature cases. Prove G4.
9. **IndoPak** — Class B with the fixed line map. The first style that needs
   everything above.
10. **Class C** — QCF V1 glyph fonts, word-level only, for print fidelity.
11. **Other riwayat** — repeat S0 per riwayah; the rest is the same pipeline.

**Ship step (deferred, not forgotten):** once the format is frozen, add a
packaging pass — brotli per file, versioned manifest with digests, per-style
selection. A build script, not an architecture change, because the packs are
already split by navigation unit.

---

## 14. Open decisions

1. **Justification in reflow: kashida or ragged-right?** Kashida needs
   DigitalKhatt-style stretchable components per font. Ragged-right needs nothing
   but looks wrong beside a mushaf. Biggest open design call on the reading path.
2. **Does reflow break per ayah or per passage?** Per ayah is simpler; per
   passage looks right. Recommend per passage for reading, per ayah for cards.
3. **Is Adaptive mode in scope for v1?** Fitted mode covers most of the resize
   problem. Adaptive (splitting a logical line across rows) is the extension that
   makes narrow screens work without shrinking. It is also the only mode that
   changes what a reader sees on a mushaf page, so it needs a deliberate yes.
4. **Where does the letter division live?** Port `medinamushafanalyzer` logic into
   the builder, or shell out to it? It is C++/Qt; the builder is likely
   TypeScript or Rust. Porting the division algorithm is the smaller job.
5. **One pack per style, or one pack with style layers?** Per style is simpler and
   matches quran.ws. Shared layers save space if many styles share a script.
6. **Word id authority.** QUL `word_index` vs quran.ws `surah:ayah:word`. Pick one
   as canonical and map the other. The base table should own this.
7. **Does IndoPak mushaf mode ship at all**, or is IndoPak unicode-only? This
   decides whether step 9 exists.

---

## 15. Sources

See `RESEARCH.md` §12. Key documents for this spec:

- QVP1 / QVL1 format — quran.ws `docs/FORMAT.md`
- Page data and provenance — quran.ws `docs/DATA.md`
- Measured figures — quran.ws `docs/MEASURED.md`
- QUL layout schema — <https://qul.tarteel.ai/docs/mushaf-layout>
- Letter division tool — <https://github.com/DigitalKhatt/medinamushafanalyzer>
- HarfBuzz clusters — <https://harfbuzz.github.io/clusters.html>
- Tajweed corpus — <https://quran.ws/blocks/quran-tajweed/>
