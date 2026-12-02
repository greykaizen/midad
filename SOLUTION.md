# MIDAD — the solution

**Date:** 2026-11-30
**Status:** proposal for verification. No code written.
**Evidence:** `RESEARCH.md` (citations). **Contract:** `PIPELINE.md` (field-level spec).
**This document:** the proposal itself — what we build, why it works, what can go
wrong, and how to check it.

---

## 0. The proposal in one paragraph

Adopt quran.ws's **format and engine** (QVP1/QVL1, MIT, Rust, ships on four
platforms) and build the one thing they did not: a **source-agnostic compiler**
that emits that format from *any* Quran source — hand-split artwork, a Unicode
font, or a per-page glyph font. The engine never changes. It already renders
outlines, indexes words and letters, colours by rule, hit-tests, and reflows.
What it lacks is input. We supply the input.

**The work is the compiler, not the engine.** That is the whole thesis, and it is
what makes this achievable rather than a multi-year rewrite.

---

## 1. What quran.ws actually is

Strip the marketing. The engine is:

- **Input:** 604 per-page SVG files where every word is a tagged group of vector
  outlines (`surah:ayah:word`), plus a letters archive where words are already
  divided into letters.
- **Converter:** `qvp-convert` reads the SVG, writes a compact binary page
  (`.qvp`, ~134 KB). Lossless. Verified by rendering back at 4× and diffing
  against the source — all 604 pages pass.
- **Letter layer:** an optional per-page file (`.qvl`) that says which paths draw
  which letter, with pieces cut from joined outlines.
- **Engine:** Rust core, ~190 C functions, 527 KB wasm, draws via each platform's
  own canvas. Computes geometry, layout, colour, hit-tests. Never shapes, never
  loads a font.
- **Output:** a draw list of outlines with colours.

**Why it only covers one mushaf:** because the *input* is one mushaf's hand-split
artwork. The format is not mushaf-specific. The converter is not mushaf-specific.
The pipeline is simply fed from one source.

That is the opening.

---

## 2. The insight

> **The letter analyzer does not care where an outline came from.**

`medinamushafanalyzer` (DigitalKhatt, MIT, sponsored by Tarteel) decides where a
joined Arabic stroke divides between letters. It works on **outlines**. It has no
knowledge of SVG, Illustrator, or the Madani print. It is a geometric procedure
over curves.

A font's `glyf`/`CFF` table is also outlines.

Therefore: **the same analyzer that divides artwork can divide a font's glyphs.**
That single observation is what lets one pipeline serve every source.

Second observation, equally load-bearing:

> **HarfBuzz already gives you most of the letter division for free.**

Arabic letters connect but are usually **separate glyphs** (isolated, initial,
medial, final forms). HarfBuzz returns one glyph per letter with a cluster value
pointing at the character index. `بِسْمِ` shapes to three glyphs, three clusters,
three letters. No analyzer needed.

The analyzer is required only for **true ligatures** — glyphs that merge two or
more letters into one outline. In Arabic that is a small, enumerable set: lam-alef
(لا) is the canonical case, plus whatever a specific font chooses to ligate.

So the division problem is not "solve Arabic letter segmentation." It is:

| Case | Method | Cost |
|---|---|---|
| Separate glyph per letter | HarfBuzz cluster | free |
| Mark glyph over a base | HarfBuzz cluster (marks share the base's cluster) | free |
| True ligature | geometric division (analyzer) | small, enumerable per font |

That is a tractable problem, and it is the honest version.

---

## 3. Architecture

```
        SOURCES                    COMPILER                    PACK            ENGINE
        ───────                    ────────                    ────            ──────
  A  artwork (SVG/AI)  ─┐
  B  font + Unicode    ─┼──▶  normalize → segment → emit  ──▶  QVP1/QVL1  ──▶  quran.ws
  C  glyph font+codes  ─┘      + gates                        + sidecars       core
                                                                              (MIT)
```

**One format. One engine. Three front ends.**

The engine is not forked. It is consumed as a dependency: `ws.quran:qvp-android`
from Maven Central, MIT. If we need behaviour it lacks, we add it to *our* wrapper
or propose it upstream — we do not rewrite a 190-function Rust core that already
passes 604-page gates.

### 3.1 Why not write our own engine

Because the previous plan's failure was exactly that: inventing an engine
(pre-shaped IR + MSDF) with no reference to verify against. quran.ws has a
reference: the source artwork. We inherit a working, gated engine for free. The
only thing missing is more inputs.

### 3.2 Why not just use the platform text stack for fonts

That is the Tarteel approach and it is legitimate. It is also the fallback if the
compiler proves too hard. Tradeoffs in §10.

---

## 4. The compiler — the actual deliverable

Name it `midad-compile`. Stages, each with a gate.

### Stage 1 — normalize to a common intermediate

Every source reduces to the same thing:

```
PageIR {
  page: int
  words: [{
    key: "surah:ayah:word"
    text: {uthmani, imlai, search}
    paths: [Outline]        // absolute page units
    letters: [{
      charOffset: int       // code-point offset in the word text
      members: [PathRef]    // body ink + marks
    }]
    inkExtent: {x0,y0,x1,y1}
  }]
  lines: [{lineNo, firstWord, lastWord, centered, type}]
  decorations: [Outline]    // ayah marks, surah names, frames
}
```

| Source | How it fills PageIR |
|---|---|
| **A artwork** | parse SVG, take tagged word groups as-is; letters from the letters archive |
| **B font** | shape each word with HarfBuzz → glyph ids, advances, clusters; extract glyph outlines from the font; letters from clusters, analyzer for ligatures |
| **C glyph font** | map word → PUA code point → glyph id in the page font; take outline + advance; **no letters** (one glyph = one word) |

**Gate 1:** every word in the layout appears in PageIR exactly once; every path
belongs to exactly one word or decoration.

### Stage 2 — segment letters

Only Class B needs real work here.

```
for each glyph in shaped word:
    cluster = glyph.cluster                 // char index
    if cluster maps to exactly one letter:  assign directly
    else:                                   mark for geometric division
for each marked glyph:
    run analyzer on its outline → letter boundaries
```

**Gate 2:** every letter's `charOffset` matches HarfBuzz's cluster for its glyph;
letter members partition the word's paths with no overlap and no gap.

### Stage 3 — emit

Write QVP1 page files, QVL1 letter layers, words sidecar, atlas. Format is
quran.ws's; we implement a writer, not a new format.

**Gate 3:** render the emitted pack at 4× and diff against the **source** — the
SVG for Class A, the font rendered by FreeType at the same size for Class B.
Fail above 0.05% differing pixels.

This gate is falsifiable for every class, which the previous plan's was not.

### Stage 4 — bind styles

Tajweed spans from the quran.ws corpus (182 rules, 147,255 spans, CC BY 4.0),
pinned to a text digest. Palette separate from spans.

**Gate 4:** every span's digest matches the base edition; every offset lands
inside its ayah.

---

## 5. Worked example — one word, three sources

Word `1:1:1` = بِسْمِ. Target: identical pack output from all three classes.

**Class A (artwork).** SVG group `1:1:1` holds paths: bā' body, sīn body, mīm
body, plus mark paths. Letters archive gives: letter 0 (ب) → [p3], letter 1 (س) →
[p7,p8], letter 2 (م) → [p11]; marks assigned to their letters. Emit directly.

**Class B (font).** HarfBuzz shapes `بِسْمِ` → glyphs [g1,g2,g3] with clusters
[0,1,2] and advances. Each glyph is one letter's form, so cluster = letter, exact.
Extract outlines from `glyf`. Marks come back as separate glyphs sharing their
base's cluster, so mark→letter is exact too. **No analyzer run.** Emit.

**Class C (glyph font).** The QCF V2 page font maps the PUA code point for this
word to one glyph. Take its outline and advance. No letters — the pack records
`letters: null` for this word. Emit.

**Result:** three packs, same `words.bin` structure, same addressing, same
engine. Class C is word-level only; A and B are letter-level. The engine does not
know or care which produced the file.

That is the proof the architecture works. Everything else is engineering.

---

## 6. Freeing the page

The mushaf page fuses three scales that must be separable:

1. **Word sequence** — sacred, never changes.
2. **Line assignment** — which words share a line. The calligrapher's decision.
3. **Visual layout** — rows, pitch, container, frame.

On paper all three are one because the frame fixes `pitch = pageHeight / nLines`.
That is why a page cannot resize: change the container and you letterbox or
distort. No third option while the frame owns the rhythm.

### 6.1 Modes

| Mode | Line map | Frame | Rhythm | Artwork | Font |
|---|---|---|---|---|---|
| **Printed** | fixed | yes | from page | ✓ | ✓ |
| **Fitted** | fixed | no | scale to width, crop to ink | ✓ | ✓ |
| **Adaptive** | fixed | no | split a line across rows | ⚠ needs re-space | ✓ |
| **Reading** | none | no | free | ✗ | ✓ |

**Fitted** is the answer to "can't resize properly": scale the page uniformly to
the container width, then crop the frame and margins to the ink extent. Same line
breaks, same word order, no empty paper, spatial memory intact.

**Adaptive** is the extension quran.ws does not do. A logical line that does not
fit the width occupies two or more visual rows. Line identity survives as
metadata. For fonts this is natural re-layout. **For artwork it requires
re-spacing words within each split row**, because justification is baked into
word x-positions — so it changes the look and is a deliberate design decision,
not a free win.

### 6.2 Rhythm

```
pitch(line) = max(inkHeight(line), minPitch)
contentH    = sum(pitch) + sum(gaps)
```

Content-driven height, not frame-driven. quran.ws states the constraint:
*"Spacing only opens up: the printed spacing is the floor."* That floor is
geometric — a line's ink has a top and a bottom.

**Consequence, stated plainly:** a mushaf page has a **minimum height at a given
width** = sum of ink heights × scale. Below that you scroll or shrink. You cannot
compress a mushaf page below its ink. Any proposal promising otherwise is wrong.

### 6.3 Layout contract

One call, returns a transform and rows, draws nothing.

```
layout({containerW, containerH?, mode, frame, pitchMode, scaleMode})
  → {scale, ox, oy, rows:[{logicalLine?, words:[{word,x,y}], top, bottom}],
     contentH, overflow: 'none'|'scroll'|'shrink'}
```

The engine never silently distorts to fit. `overflow` is the honest answer.

---

## 7. Pack format — deltas from QVP1

We adopt QVP1/QVL1 as-is. What we add, and why:

| Addition | Why | Where |
|---|---|---|
| per-line ink extent | layout arithmetic without recomputing from outlines | `lines.bin` |
| `frame: none \| ornaments` | frame is a render choice, not a data assumption | `meta.json` |
| `geometry_source`, `position_source` | the 2×2 (§8) | `meta.json` |
| `letters: null` marker | Class C words have no letter layer | `words.bin` |
| `ayahs.bin` | ayah word ranges as the reflow unit | sidecar |

**Compatibility:** QVP1 has a version field and per-section lengths. Additions go
in a version bump or in sidecars. If the upstream engine rejects an unknown
version, we either keep extensions in sidecars (preferred, preserves interop) or
fork the MIT engine (allowed, but a maintenance cost we should avoid).

**Decision: sidecars first.** Keep `.qvp` byte-compatible with quran.ws so their
engine and tooling keep working, and put MIDAD-only metadata beside it.

---

## 8. The 2×2

Two independent axes, not one flag:

| | **fixed lines** | **reflow** |
|---|---|---|
| **artwork** | Madani mushaf, 604 pages | passage from a page (card, share) |
| **font** | QUL fixed layout + Unicode font | ayah reading view, any width |

All four are real and shipped somewhere: quran.ws fills the top row, QUL layout
4/27 is bottom-left, Tarteel's ayah mode is bottom-right.

`geometry_source: artwork | font` and `position_source: fixed | reflow`. They
correlate in practice, which is exactly why collapsing them is a mistake.

**Structural discriminator:** a pack carrying `lines.bin` is fixed; one without
is reflow. Not a flag — a shape.

---

## 9. Capability matrix

Every feature, and the pack data it needs. Any field in no row is not built.

| Capability | Needs | Missing → |
|---|---|---|
| Tajweed colour per letter | letter layer + spans + palette | word-level colour only |
| Recitation highlight (word) | word boxes | — |
| Recitation highlight (letter) | letter layer + letter boxes | word-level only |
| Memorisation hide/reveal | words + lines + ayah grouping | — |
| Zoom | vector outlines | — |
| Resize without letterboxing | ink extents + `frame: none` | fit only, never fill |
| Fit narrow screen | ink extents + Adaptive (font) | shrink or scroll |
| Reflow / reading view | `ayahs.bin` + advances + cluster-atomic breaker | fixed packs cannot reflow |
| Render one ayah anywhere | `ayahs.bin` + word geometry + advances | whole pages only |
| Change paper and ink | palette + theme layer | — |
| Word under a finger | word boxes, gap-aware | — |
| Letter under a finger | letter layer + piece geometry | word-level only |
| Search | text forms + atlas | — |
| Select a range | word keys + atlas citation | — |
| Crop ayah to SVG | outlines + ayah ranges | — |

---

## 10. The alternative, and why it is the fallback

**Hybrid:** packs for artwork (quran.ws), platform text stack for fonts
(Tarteel-style).

- **Pro:** no compiler, no analyzer risk, uses proven text stacks, ships in weeks.
- **Con:** two renderers with two behaviour sets. Letter-level colour hits the
  Skia problem — Tarteel had to **patch and rebuild Skia** because it draws
  Arabic letters left-to-right internally, so individually coloured letters
  overlap at joins. No cross-platform consistency. No unified hit-testing.

**Verdict:** the hybrid is the de-risking path, not the destination. It is what
you ship if the compiler stalls. It does not satisfy "one pipeline for all fonts,"
which is the actual requirement.

---

## 11. Risk register

Ordered by how likely they are to kill the project.

| # | Risk | Likelihood | Mitigation |
|---|---|---|---|
| **R1** | **The analyzer does not transfer to font outlines.** It was built for Illustrator artwork with specific structure. | **High** | **Spike first (§12 step 0).** If it fails, Class B falls back to HarfBuzz-only letter division, which covers everything except true ligatures — a much smaller loss than it sounds. |
| **R2** | **Nastaleeq is much harder than Naskh.** Deep vertical stacking, different joining, kashida-heavy. Madani Naskh assumptions may not hold. | **High** | Treat IndoPak as a separate risk track, not a checkbox. Budget a spike. Accept line-level-only for IndoPak v1 if letter division fails. |
| **R3** | Ligature set per font is unknown. | Medium | Enumerate per font at build time; the set is small and inspectable. Fail loudly on an unhandled ligature rather than silently mis-segmenting. |
| **R4** | quran.ws engine API may not expose what we need (e.g. custom pitch modes). | Medium | Check the C header before committing. If missing, wrapper-level workaround or upstream PR. |
| **R5** | Artwork reflow lacks typographic spacing (advances from outlines, not a font). | Medium | Accept for cards; use font packs for reading views. Do not promise typographic reflow from artwork. |
| **R6** | Licensing per source. KFGQPC terms are free-use but not ours to relicense; printing restrictions apply. | Low (known) | Record licence per pack in `meta.json`. Do not relicense. |
| **R7** | Upstream data release churn (quran.ws data versions). | Low | Pin versions; digest every file. |

**R1 and R2 are the two that decide whether this works.** Everything else is
engineering.

---

## 12. Build order

### Step 0 — the spike (do this before anything else)

**Question:** does geometric letter division work on a font's glyph outlines?

- Take one font (QPC Hafs), one page of words.
- Shape with HarfBuzz, extract outlines.
- Run the analyzer's division on the ligature cases only.
- Render the result and compare to the font rendered directly.

**If yes:** the whole proposal holds. **If no:** Class B is HarfBuzz-only, and
ligature letters are addressed at cluster granularity. Still shippable, smaller
claim.

This spike is days, not weeks, and it de-risks the entire project.

### Track 1 — mushaf, no compiler of our own

1. **S0 base** — QUL `pages`/`words` join for Hafs, `token_type`, digests.
2. **Consume quran.ws packs as-is.** Prove render identity, hit-test, perf against
   a known-good source.
3. **Bind tajweed spans.** Prove span parity and colour diff.

After step 3: a letter-accurate, tajweed-coloured Madani mushaf, shipped, with no
builder written. This is the milestone that proves the engine choice.

### Track 2 — the compiler

4. **Class A writer** — re-emit quran.ws packs from source artwork, byte-compare
   to theirs. Proves the writer is correct before it handles anything new.
5. **Class B, Unicode Naskh** — HarfBuzz → outlines → pack, reflow mode.
6. **Letter division integration** — analyzer for ligatures (per the spike).
7. **Class B, fixed layout** — IndoPak with the QUL line map. The first style
   that needs everything above.
8. **Class C** — QCF V1 glyph fonts, word-level only.

### Track 3 — layout

9. **Fitted mode** — scale to width, crop to ink. Solves resizing for artwork.
10. **Adaptive mode** — line splitting. Font first; artwork only if re-spacing is
    accepted as a design decision.

---

## 13. What we deliberately do not do

- **Do not write an engine.** Consume quran.ws's.
- **Do not invent a font format.** QVP1 exists and is documented byte by byte.
- **Do not use MSDF.** Neither shipping system does; it is a display-type
  rasteriser and Arabic reading happens at small sizes with hairline marks.
- **Do not build a variable font.** DigitalKhatt exists; Tarteel ships it.
- **Do not promise typographic reflow from artwork.** Advances come from outlines,
  not a font.
- **Do not promise a mushaf page fits any screen.** It has a minimum height at a
  given width.
- **Do not use page images.** No addressing, no colour, dead end.
- **Do not let an AI agent design letterforms.** The artwork and the calligraphers
  are the source. AI is useful as a pipeline builder and gate runner.

---

## 14. Open decisions

1. **Justification in reading mode: kashida or ragged-right?** Kashida needs
   DigitalKhatt-style stretchable components per font. Ragged-right needs nothing
   but looks wrong beside a mushaf. Biggest design call on the reading path.
2. **Is Adaptive mode in scope for v1?** Fitted covers most resizing. Adaptive is
   the only mode that changes what a reader sees on a mushaf page.
3. **Does IndoPak mushaf mode ship, or is IndoPak unicode-only?** Decides whether
   step 7 exists.
4. **Word id authority.** Use `surah:ayah:word` as the key, carry QUL
   `word_index` as an alias. Recommend this; confirm.
5. **Sidecars or format fork for MIDAD extensions?** Recommend sidecars, to keep
   byte-compatibility with quran.ws tooling.

---

## 15. What to verify

For an agent checking this proposal, the falsifiable claims are:

| Claim | How to check |
|---|---|
| QVP1 is font-independent | Read `docs/FORMAT.md` — glyph instances, affine transforms, no font reference |
| The analyzer is MIT and Tarteel-sponsored | `github.com/DigitalKhatt/medinamushafanalyzer` README |
| quran.ws letter layers come from the analyzer | `docs/DATA.md`, "Letter division by DigitalKhatt medinamushafanalyzer" |
| HarfBuzz clusters give character→glyph mapping | HarfBuzz manual, "Clusters" |
| Arabic usually shapes one glyph per letter | Shape any word with `hb-shape`; inspect clusters |
| quran.ws engine is MIT and on Maven Central | `docs/reference/licensing`, `ws.quran:qvp-android` |
| quran.ws passes a 604-page pixel gate | `docs/DATA.md`, identity gate |
| Spacing only opens up | `docs/HOW-IT-WORKS.md`, "How the lines spread" |
| Tarteel patched Skia for RTL letter colour | Tarteel blog, "Skia painting direction" |
| QUL V4 glyph font is disabled | `qul.tarteel.ai/docs/glyph-based` |
| Tajweed corpus is 147,255 spans, CC BY 4.0 | `quran.ws/blocks/quran-tajweed` |

**Claims marked as inference, not verified:**
- That the analyzer works on font outlines (R1 — needs the spike).
- That Nastaleeq transfers (R2 — needs a spike).
- That HarfBuzz gives per-letter glyphs for *most* Arabic (expected; verify per
  font).

---

## 16. Sources

Full citations in `RESEARCH.md` §12. Primary:
quran.ws `docs/FORMAT.md`, `docs/DATA.md`, `docs/MEASURED.md`,
`docs/HOW-IT-WORKS.md`, `docs/reference/licensing`;
QUL `docs/glyph-based`, `docs/mushaf-layout`;
Quran Foundation font rendering guide;
Tarteel *From Page to Screen*;
HarfBuzz *Clusters*;
`DigitalKhatt/medinamushafanalyzer`.
