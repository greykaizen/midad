# MIDAD — research findings and recommended approach

**Date:** 2026-11-30
**Status:** research only. No code written. No decision taken.
**Supersedes:** `~/.opencode/plan/midad-engine-ground.md` as the basis for planning.
That document is kept as a font/script inventory, which is its real value.

---

## 0. Scope of this research

Read and cited below:

- QUL docs: glyph-based fonts, mushaf layout schema
- Quran Foundation API docs: font rendering guide
- quran.ws: engine reference, how-it-works, measured benchmarks, licensing,
  choosing-a-block, Quran Tajweed block
- Tarteel engineering blog: *From Page to Screen*

Not read (stated so nobody assumes otherwise): the opencode session
`ses_dd3c40803ffeZOEApDlmevJM8v` ("QuranApp vs mprea rendering"). It lives in a
287 MB SQLite file and this session had no shell. Nothing below depends on it.

---

## 1. The headline

**The two systems that actually ship Quran rendering at scale both reject the
architecture the previous agent proposed.**

| System | Approach | MSDF? | Pre-shaped IR? | Runtime shaping? |
|---|---|---|---|---|
| **Tarteel** (millions of users, 4 editions) | Text + custom font + Skia canvas | No | No | Yes, at runtime, via Skia |
| **quran.ws** (604 pages, letter-level tajweed) | Pre-drawn vector outlines + platform canvas | No | No | No shaping at all |
| **Previous agent's plan** | Pre-shaped glyph IR + MSDF/GPU atlas | Yes | Yes | No |

Neither production system uses MSDF. Neither compiles a shaped glyph IR. The
previous plan invented a third architecture that has no shipped precedent, and
then wrote verification gates for it.

That is the fumble. Not the font research, which is good. The architecture.

---

## 2. The three approaches, as the literature defines them

Tarteel's blog names them precisely, and it is the clearest framing available:

### 2.1 Page images
Static image per page. Perfect calligraphy, zero interactivity, large assets,
can't isolate words, locked to the original aspect ratio.

### 2.2 Image-based word segmentation — i.e. glyph fonts
Pages broken into word-level components, most commonly delivered as
page-segmented font files (QCF V1/V2/V4). Word-level interaction and colouring
is easy. Letter-level styling "introduces significant rendering overhead and
even more extensive manual preparation."

QUL confirms the shape: **604 font files, one per page, each word mapped to a
single glyph.** V4 embeds tajweed colour in the font itself.

### 2.3 Text-based rendering
Character text + font. Small assets, precise interaction, flexible layout. The
cost is aesthetic and spatial: reproducing exact page layout requires distorting
spacing or size, which breaks calligraphy and — critically — **spatial memory**,
the technique memorisers rely on.

### 2.4 What Tarteel actually built
A hybrid: text foundation + per-edition custom fonts with **DigitalKhatt**
stretchable components (kashida) for justification + QUL layout data + Skia
canvas. Their words:

> "We began with a text-based foundation to keep assets small and enable
> letter-level control. This required structured data describing exactly which
> words belong on each line and page for each edition."

And the rendering loop:
1. Allocate words to page/line per edition (pre-determined, bundled; data from QUL)
2. Compute font size from available screen space, clamped to aspect-ratio bounds
3. Render each line, measure, expand stretchable letter components until the line fills
4. Apply character-level (tajweed) and word-level styling from regex patterns + index positions
5. Record word coordinates for touch
6. Compensate for wide lines and canvas height limits
7. Draw

**No pre-shaping. No atlas. No MSDF. Shaping happens at runtime in Skia.**

### 2.5 What quran.ws built
The opposite trade. Every letter, dot and mark is a **vector outline**, converted
from per-page SVG into a compact binary (`.qvp`). The engine computes geometry,
layout and colour; the host draws with its own canvas.

- 604 pages, ~134 KB each, 81 MB raw / 37 MB brotli
- Optional **letter layer** (`.qvl`): 333,220 letters, 261,953 pieces cut from
  89,853 joined paths. 8.3 MB raw / 3.9 MB brotli
- Rust core, ~190 C functions, 527 KB wasm
- Measured: page load 2.4 ms, exact hit-test 1.4 µs, cached Android canvas draw
  0.57 ms, **0 allocations per cached draw**, letter layer decode 0.484 ms/page

The letter layer exists precisely because letter-level colour on a *shaped* run
is hard. quran.ws sidesteps it by pre-cutting joined outlines at build time and
swapping whole paths for pieces only when one letter needs its own colour:

> "The engine keeps drawing a cut path whole while all its letters have one
> colour. When one letter of it gets a different colour, the engine draws the
> path's pieces in its place."

---

## 3. Why the previous plan's architecture is wrong

### 3.1 MSDF is a display-type rasteriser, not a reading-type one
MSDF's win is crisp scaling for large display text. Quran reading happens at
small sizes with hairline marks and stacked diacritics. Neither reference system
chose it. Tarteel uses Skia's native text rendering; quran.ws uses vector paths
with no rasterisation step at all. The plan picked MSDF because it makes zoom
crisp, which is a demo property, not a legibility property.

### 3.2 The hard problem it claims to solve is already solved, twice
The plan's stated reason for pre-shaping is cross-platform shaping consistency.
Khushu is Android-only. The payoff is unearned. Meanwhile the actual hard
problem — per-letter tajweed colour on a shaped run — is solved by quran.ws
(pre-cut paths) and by Tarteel (runtime Skia, with a patched library).

### 3.3 Its central verification gate is unfalsifiable
"604 golden pages, pixel diff against a reference." There is no reference
renderer to diff against. quran.ws output is a different engine with different
coordinates. Tarteel's pages are not published. The gate cannot be run.

By contrast, quran.ws states its own gate concretely: convert from the split
source SVG, render back at 4×, a pixel differs when alpha differs by more than
48, fail if more than 0.05% of pixels differ (1,518 of 3,036,000). All 604 pages
pass. That is what a real gate looks like.

### 3.4 It has no canonical word model
Its own open decision #3 admits it: 83,668 QUL tokens vs 77,432 quran.ws words,
no mapping. That mapping is the base. Everything keys off it. The plan deferred
the foundation and specified the roof.

---

## 4. The real axes — and the answer to the mushaf/unicode question

The question "should mushaf and unicode fonts be separated" is the wrong cut.
quran.ws states the correct one:

> "They trade **coverage** against **how deeply you can address** the page."

| | Coverage | Addressing |
|---|---|---|
| Quran SVG | every vectorised mushaf | an ayah |
| Quran SVG Elements | only split mushafs | word, letter, mark |
| Quran Engine | split mushafs, on mobile | word, letter, mark, fast |
| Glyph fonts (QCF) | per-page fonts | word (one glyph = one word) |
| Text + font | any script, any layout | character |

And the warning, which is the single most useful sentence in all of this:

> "Quran SVG, Quran SVG Elements and Quran Engine are **not three stages of one
> pipeline**, and not a queue where the others eventually catch up... Quran SVG
> is the archive, not a stepping stone. Splitting a mushaf is hard, and not every
> one of them will ever be split."

So: **mushaf vs unicode is not a font split. It is coverage vs addressing depth.**
A "mushaf" is a fixed line map. "Unicode" is a text encoding. They are
orthogonal, and QUL proves it — its layout schema is a fixed page/line map that
points at a word table, and that word table can hold any script.

### 4.1 The canonical base is the QUL join, not a glyph IR

QUL's layout schema is the one artifact every approach shares:

```
pages:  page_number, line_number, line_type (ayah | surah_name | basmallah),
        is_centered, first_word_id, last_word_id, surah_number
words:  word_index, word_key (surah:ayah), surah, ayah, text
```

`first_word_id`/`last_word_id` reference `word_index`. That join **is** the base.
Glyph fonts consume it (word → glyph code). Text rendering consumes it (word →
text, laid out per line). quran.ws consumes it (word → outline group, keyed
`surah:ayah:word`).

Build that table first, per riwayah, with a text digest. Everything else is a
renderer choice made later, and reversible.

---

## 5. Options, with real costs

### Option A — Adopt quran.ws engine for the printed-mushaf surface
- **What you get:** 604 pages, letter-level tajweed colour, word/letter
  hit-testing, highlight bands, masking/reveal, search with Arabic normalisation,
  crop-to-SVG, atlas cross-page lookup. Android AAR on Maven Central
  (`ws.quran:qvp-android`), MIT engine.
- **Cost:** 37 MB brotli page data + 3.9 MB letter layers. Page data carries
  KFGQPC terms, not MIT — free for personal, institutional, digital publishing,
  websites and software, but not yours to relicense.
- **Coverage limit:** the Madani Hafs mushaf. Not IndoPak, not other riwayat.
- **Risk:** dependency on an external data release (v0.6.0) and its versioning.
- **Effort:** weeks, not months. Most of it integration and verification.

### Option B — Text-based, Tarteel-style
- **What you get:** every QUL script and layout. Small assets. Full control.
- **Cost:** you own justification (DigitalKhatt kashida, or accept reflow), the
  RTL letter-colour bug, and the proofreading pipeline.
- **Known landmine:** Tarteel had to **patch and rebuild Skia** because it draws
  Arabic letters left-to-right internally, so individually coloured letters
  overlap at joins. That is a real, shipped, expensive fix. It is not in the
  previous plan's risk list.
- **Second landmine:** DigitalKhatt stretches but does not shrink. Lines that
  overflow even unstretched need horizontal compression as a fallback.
- **Third:** iOS Metal max texture height crashed on long ayahs at large sizes;
  fixed by splitting across canvases. Android unaffected, but it shows the class
  of problem.
- **Effort:** months, and the proofreading is ongoing labour.

### Option C — Glyph fonts (QCF V2/V4)
- **What you get:** pixel-perfect print fidelity, simplest possible renderer.
- **Cost:** 604 font files, per-page loading, LRU cache, no letter-level
  addressing, and **V4 is currently disabled by QUL pending proofreading** — so
  the flagship tajweed font is not available today.
- **Effort:** low to build, but it caps what you can ever do.

### Option D — Build the compiler + MSDF runtime (previous plan)
- **What you get:** nothing that A doesn't already ship, plus cross-platform
  shaping consistency you don't need yet.
- **Cost:** months, an unproven rasterisation choice, an unfalsifiable gate, and
  a letter-segmentation problem that quran.ws solved with pre-cut paths.
- **Verdict:** strictly dominated. Do not do this.

---

## 6. Recommendation

**Do not build a renderer. Build the base, then adopt.**

1. **Base (the only thing worth building):** the QUL word table + layout table
   join, per riwayah, with a text digest and a letter/token type column
   (word / ayah-marker / waqf-sign / sajda). This is small, testable, and every
   later choice depends on it. Verification: digest match, word count per ayah,
   layout coverage (every word referenced exactly once), and a small
   human-reviewed sample per edition.

2. **Printed-mushaf surface:** adopt quran.ws engine. It already passes a real
   604-page gate, already solves letter-level tajweed, and is MIT on Android.
   Writing your own is Option D, which is dominated.

3. **Reflowable / other-script surface:** QUL layout + text + a compatible font,
   with the Quran Foundation's two documented traps handled (see §7). Defer
   DigitalKhatt justification until someone actually complains about line fill.

4. **Tajweed data:** use the quran.ws Quran Tajweed corpus (182 rules, 127
   producing spans, 147,255 spans over 6,235 ayahs, CC BY 4.0, tied to a text
   digest). Do not re-derive rules from regex.

This gives letter-level tajweed and a real 604-page mushaf in weeks, keeps every
QUL script reachable, and leaves the base in a shape where a different renderer
can be swapped in later without redoing the data work.

---

## 7. Traps, documented by the sources

These are cheap to read and expensive to discover:

1. **End markers must use the Unicode font, not the QCF glyph font.** Quran
   Foundation: "When rendering QCF fields (`code_v1`, `code_v2`), use the Unicode
   font (UthmanicHafs) for end markers, not QCF fonts, as the verse number glyphs
   render better with the Unicode font."
2. **IndoPak text only renders correctly with its exact compatible font**
   (`indopak-nastaleeq-waqf-lazim-v4.2.1`). Other fonts break waqf signs and
   verse-end markers.
3. **Surah headings and bismillah are not in the word data.** 226 empty lines
   across 604 pages: 114 name lines, 112 bismillah lines. Derive them from the
   data, never hard-code pages — heading placement differs between mushafs
   (QCF V2 puts An-Nisa's name on page 76 line 15; V4 puts both lines on page 77).
4. **Pages 1 and 2 have 8 lines, not 15.**
5. **`nAyahs` is not the ayah count.** It counts one fragment per printed line,
   so a wrapped ayah contributes several. Use `ayahKeys()`.
6. **An ayah can continue onto the next page.** `ayahWordCount` returns
   `complete: false`; building a highlight from one page's words truncates the
   verse.
7. **QUL V4 glyph font is disabled upstream** pending proofreading. Any plan that
   depends on it is blocked today.

---

## 8. Open questions for the user

1. **Which surface is the actual product?** Printed mushaf page, or reflowable
   ayah text? A serves the first, B serves the second. This decides everything.
2. **Is non-Hafs riwayah in scope within a year?** If yes, B is unavoidable for
   those editions and A is a Hafs-only shortcut.
3. **Is a hard dependency on quran.ws data releases acceptable?** It is the
   cheapest path to letter-level tajweed, but it is a dependency with its own
   cadence.
4. **What is the user-visible defect being fixed?** If it is "tajweed colour and
   script switching", A + QUL text ships it in weeks. If it is "our own engine for
   its own sake", that is a different, much longer project and should be named as
   such.

---

## 9. Coverage matrix — which visual, which path

The question: can one approach serve every font source, mushaf *and* unicode,
without mixing the visuals?

**Yes for the model. No for a single engine.** What unifies is the **pack format
and the base tables**, not the runtime. Two render paths, three data sources,
one base.

### 9.1 Mushaf mode — fixed page, spatial memory intact

| Visual tradition | Best available path | Status |
|---|---|---|
| King Fahd Madani Hafs (QCF V2 print) | quran.ws `.qvp` vector pages + `.qvl` letter layer | **Ships today.** Best in class. |
| King Fahd Madani, tajweed colour | same `.qvp` pages; colour from tajweed spans applied to the letter layer | **Ships today** — see 9.3 |
| Uthmani | same as Madani. The Madani print *is* the Uthmani rasm; there is no separate vector "Uthmani" page set | no extra work |
| IndoPak Nastaleeq (13/15/16-line) | QUL layout + Nastaleeq font, justified per line | **No vector page art.** This is layout-driven text, not page art. |
| QCF V1 (1405H print) | QUL layout + QCF V1 glyph fonts (604 files) | available, but word-level addressing only |

### 9.2 Unicode mode — reflowable

| Visual tradition | Best available path |
|---|---|
| QPC Hafs Unicode | `UthmanicHafs1Ver18` + quran.ws tajweed spans |
| Uthmani | `text_uthmani` + same font |
| IndoPak Nastaleeq | `text_indopak_nastaleeq` + `indopak-nastaleeq-waqf-lazim-v4.2.1` — **exact font required**, others break waqf signs and end markers |
| Imlaei / simple | open Naskh fallback (Noto Naskh, Scheherazade, Amiri) |

### 9.3 Correction: the disabled V4 font does not block tajweed colour

Earlier I listed "QUL V4 glyph font is disabled pending proofreading" as a
blocker for the flagship tajweed visual. That is only true on the **glyph-font**
path, where colour is baked into the font.

On the quran.ws path, colour comes from **spans applied to the letter layer**:

> "Tajwid colouring is the main use. Quran Tajweed gives each ruling as character
> positions in an ayah, and `Sel.wordChars` colours those characters and nothing
> else in the word."

So the flagship coloured-mushaf visual is available today **without** the
disabled font. The V4 font is not needed for colour at all.

### 9.4 The real limit is data, not engineering

`qvp-convert` is MIT and the `.qvp` format is documented, so the engine is not
mushaf-specific — it is format-driven. Any mushaf that has been **split into
per-word SVG** can be converted and rendered by the same engine.

The constraint is upstream, and quran.ws states it plainly:

> "Splitting a mushaf is hard, and not every one of them will ever be split."

So "best visuals for every font source in mushaf mode" is bounded by **which
mushafs have been split**, not by what you can build. Madani Hafs is split
today. IndoPak is not, as far as this research established.

### 9.5 Two gaps to accept or close

1. **IndoPak has no letter-level addressing.** No split page art, and the
   quran.ws letter layer is built from the Madani letters archive. IndoPak mushaf
   mode is therefore line-level at best until someone splits an IndoPak mushaf.
2. **Tajweed spans are edition-bound.** quran.ws states the corpus is "tied to a
   digest of the exact text they were computed from" and is explicitly "not for
   annotating your own text edition." For IndoPak you need QUL's own tajweed
   markup (scripts 58 / 87) instead.

### 9.6 What this settles

- **Two render paths, not one:** vector page (`.qvp`) and text (font + layout).
  The layout source — fixed line map vs reflow — is a flag on the text path.
  This is the same logical model as §4, arrived at from the data side.
- **One base:** the QUL `pages`/`words` join, per riwayah, with a text digest.
- **Best visuals per tradition:** Madani/Uthmani → quran.ws vector; IndoPak →
  QUL layout + Nastaleeq text; unicode → text + font + spans.
- **Do not chase one runtime.** The previous plan's "one IR, one MSDF runtime"
  was wrong for a reason it never considered: the data differs per tradition, and
  no single engine covers them.

---

## 10. Can the quran.ws logic be applied to Unicode fonts?

**Yes — and the builder for it already exists.** This section corrects the
pessimism of §9.4. The limit there was "which mushafs have been split". That is
the limit on *existing data*, not on the architecture.

### 10.1 The format is already font-independent

QVP1 stores outlines, path runs, and — critically — a **glyph-instance path
kind** (flags bit 4) with a shared glyph outline table and per-placement affine
transforms:

```
Glyph outlines:  run length, box (glyph space)
Glyph instances: glyph index, a b c d e f  (page = M · glyph)
```

That is a font mechanism. The format already knows how to hold a glyph once and
place it many times under a transform. Nothing in QVP1 references a font file, a
font name, or a shaping engine. **The engine never knows what produced the
outlines.** It is format-driven, not mushaf-driven.

So the architecture you described — a builder that handles different font types,
feeding an engine that doesn't care — is not a new idea to invent. It is what
quran.ws already is. It has simply only been *fed* one source so far.

### 10.2 The builder exists: `medinamushafanalyzer`

This is the missing piece, and it is MIT:

> "The analyzer supplies word, letter, dot, and mark assignments... The pipeline
> reads the AI artwork directly and writes the catalog."

- DigitalKhatt (Amine Anane), MIT licence, Copyright 2023–2026
- **Sponsored by TarteelAI**
- Reads the 1441 Hafs Illustrator artwork (604 `.ai` files)
- Emits word, letter, dot and mark assignment data
- Regenerates pages with individual letter colours

quran.ws's letter layer is built from this tool's output. `DATA.md` says so
explicitly, and asks republishers to carry the attribution line.

**This is the "builder" you were describing.** It is not mushaf-specific in
principle: it is a geometric analyzer over Arabic calligraphic outlines that
decides where a joined stroke divides between letters. Point it at outlines from
any source and the same logic applies.

### 10.3 The Unicode path: same builder, different front end

The pipeline for a Unicode font is the same shape, with one extra step at the
front:

```
Unicode text + font
   │
   ├─ HarfBuzz: shape → glyph IDs, advances, offsets, CLUSTERS
   │            (cluster = character index per glyph)
   │
   ├─ extract glyph outlines from the font (glyf/CFF → paths)
   │
   ├─ medinamushafanalyzer-style geometric division
   │            (only needed where one glyph covers several letters)
   │
   └─ emit QVP1: glyph outlines + instances, or paths + letter layer
```

Two facts make this work:

1. **HarfBuzz clusters give you the character→glyph map for free.** The manual:
   "a client program using HarfBuzz can utilize the cluster information to
   implement features such as... Applying text attributes (such as color or
   underlining) to part, but not all, of a word." That is exactly the tajweed
   colouring problem, and HarfBuzz already exposes the answer at cluster level.

2. **The format already has the slot for it.** A glyph instance carries a
   transform; a letter layer carries character offsets (`at` is a code-point
   offset in the word's `qpc` text). Both concepts exist in QVP1/QVL1 today.

### 10.4 The one hard limit, stated honestly

**HarfBuzz clusters are not letters.** The manual is explicit:

> "A cluster is a sequence of characters that needs to be treated as a single,
> indivisible unit... When two letters form a ligature, however, they combine
> into a single glyph. They are then part of the same cluster."

So for lam-alef, and for any joined form the font produces as one glyph,
HarfBuzz will give you **one cluster covering two or more letters**. It cannot
tell you where inside that glyph the lam ends and the alef begins. That
information does not exist in the shaped output.

This is precisely why `medinamushafanalyzer` exists: it recovers the division
**geometrically**, from the outline, not from the shaping. And quran.ws's own
gates admit the limit — the counter check cannot see a counter that a cut
divides, and "Quran.ws did not measure where a joined outline divides between two
letters."

**Conclusion:** HarfBuzz gets you cluster-level addressing. Geometric analysis
gets you letter-level. You need both, and the second one is the tool that
already exists.

### 10.5 What this means for the plan

The previous plan's instinct — one IR, one engine, all fonts — was directionally
right and architecturally wrong. The right version is:

- **One pack format** (QVP1-style: outlines, instances, words, letter layer).
  Font-agnostic by construction.
- **One engine** (format-driven, no shaping, no font loading). Already exists.
- **N builders, one per source type.** Artwork → analyzer. Font → HarfBuzz +
  outline extraction + analyzer for the ligature cases. Same output format.

That is your "builder and engine which deal with different types of fonts". It
is achievable, and most of it is already written.

---

## 11. "A new Arabic language / flex font via AI" — no, and here's what is real

### 11.1 The flex font already exists

DigitalKhatt is the variable Arabic font with dynamic justification. Tarteel
built on it:

> "we developed custom fonts for each edition that not only replicate calligraphic
> style but also support dynamic justification. This works by identifying
> stretchable components within certain letters — such as the kashida — that can
> be extended horizontally without distorting the overall shape."

So the "flex font" idea is not hypothetical. It ships, in Tarteel, at millions of
users. Building a new one would be redoing DigitalKhatt, worse.

### 11.2 Its known limits

- **Stretch only, no shrink.** Tarteel: "DigitalKhatt's dynamic justification
  currently implements letter stretching but not shrinking." Their interim fix is
  horizontal compression of overflowing lines.
- **Skia draws Arabic letters left-to-right internally.** Tarteel had to patch
  and rebuild Skia so individually coloured letters don't overlap at joins. A
  real, shipped, expensive fix.

### 11.3 What an AI agent can and cannot do here

Can help with:
- Mark/dot classification in the analyzer (it already uses validation weights)
- Generating and running the diff gates
- Proofreading triage: surfacing pages where a render diverges
- Writing the HarfBuzz → outline → pack pipeline

Cannot do:
- **Design a calligraphically correct Arabic typeface.** The letterforms are the
  artwork and the calligraphers. This is not a generation problem.
- **Guarantee a sacred text.** Verification is digests, gates and human
  proofreaders, not model confidence.
- **Invent a better variable-font model than DigitalKhatt** without years of
  type-design work.

The honest framing: AI is useful in this project as a *pipeline builder and gate
runner*, not as a type designer. The previous plan's failure was treating an
architecture decision as something to be generated rather than derived.

### 11.4 The one genuinely novel thing worth considering

Not a new font. A **font→pack compiler** with the analyzer in the loop:

```
any Arabic font (QCF V1/V2, KFGQPC, IndoPak Nastaleeq, DigitalKhatt, Imlaei)
        │
        ├─ HarfBuzz shape (clusters)
        ├─ outline extraction
        ├─ geometric letter division (analyzer logic)
        └─ QVP1 pack + letter layer
```

That would let you take **IndoPak Nastaleeq** — which has no vector page art and
no letter layer today — and produce both, from the font, at build time. It would
also let you produce letter-level tajweed for any Unicode script. That is the
real prize, and it is a compiler, not a typeface.

**Cost:** this is the one place where the previous plan's "offline compiler"
instinct was correct. It is a real project, weeks to months, and it should be
attempted **after** the base tables exist and **only if** IndoPak letter-level
addressing is actually required.

---

## 12. Sources

- QUL glyph-based fonts — <https://qul.tarteel.ai/docs/glyph-based>
- QUL mushaf layout schema — <https://qul.tarteel.ai/docs/mushaf-layout>
- QUL scripts — <https://qul.tarteel.ai/resources/quran-script>
- Quran Foundation font rendering guide — <https://api-docs.quran.com/docs/tutorials/fonts/font-rendering/>
- quran.ws engine reference — <https://quran.ws/docs/reference/quran-engine>
- quran.ws how it works — <https://raw.githubusercontent.com/quran-ws/quran-engine/main/docs/HOW-IT-WORKS.md>
- quran.ws measured — <https://raw.githubusercontent.com/quran-ws/quran-engine/main/docs/MEASURED.md>
- quran.ws choosing a block — <https://quran.ws/docs/start/choosing-a-block/>
- quran.ws licensing — <https://quran.ws/docs/reference/licensing/>
- quran.ws Quran Tajweed block — <https://quran.ws/blocks/quran-tajweed/>
- Tarteel, *From Page to Screen* — <https://tarteel.ai/blog/from-page-to-screen-rethinking-quran-rendering-for-the-digital-age/>
- DigitalKhatt — <https://digitalkhatt.org>
