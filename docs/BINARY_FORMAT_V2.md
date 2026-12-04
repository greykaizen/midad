# MIDAD Binary Pack Specifications (v1 Baseline + v2 + v3 `MIDAD3`)

All multi-byte integers are **little-endian**. `quant` is fixed-point units per design-coordinate unit (`1` for high-UPM `>= 2000` PUA fonts, `2–10` for smaller fonts). Coordinates use **relative delta + zigzag varint** encoding. Screen coordinates follow **Y-down** convention.

---

## 1. Compatibility Matrix

| Magic | Role | Status | Notes |
|---|---|---|---|
| `MAG1` | Glyph Table v1 | Supported | Whole-glyph paths + RTL ligature cut pieces |
| `MAG2` | **Atomized Glyph Table v2** | v2 Target | Sub-glyph `AtomPool` (`BASE`/`DOT`/`HARAKAT`/`WAQF`/`MEDALLION`), `cu2qu` quadratic curves, MTX implied midpoints, sparse `CFF2 SCLX` `(dx, dy)` morph deltas, optional `Zstd` chunking |
| `MAR1` | Word Run Pack v1 | Supported | Per-pack UTF-8 words + shaped glyph steps |
| `MAR2` | **Shared-Dict Word Run Pack v2** | v2 Target | External script UTF-8 table + `ss01`/`sclx` elasticity weights + 16-slice X/Y Skylines + optical protrusion |
| `MAP1` | Mushaf Page Layout v1 | Supported | Full per-word inline glyph placements |
| `MAP2` | **Word-Ref Mushaf Page v2** | v2 Target | Class B references `MAR2` unique word variants (`~8×` smaller); Class C links cross-page `MAG2` atoms; carries Ruku/Rub/Sajdah marginalia & Waqf taxonomy |
| `MAS1` | Tajweed & Span Pack | Extended | Supports Tajweed rules `1..10`, QPC V4 medallions `11..12`, + `RIWAYAH_DIFF` (`20..29`) & Waqf semantics |
| `QVO2` | **Ornaments & Page Chrome v2** | v2 Target | `quran.ws` `ornaments.qvo` + Surah banners + corner Juz/Hizb medallions + illuminated double page borders |
| `SLG1` | **Eric Lengyel Slug GPU Buffers** | v2 Target | `Atom`-level spatial `H × V` curve bands + quadratic Bézier control texels (`RGBA32F`/`RG32UI`) |
| `MAT1` | **Audio Word Timings** | v2 Target | Quantized `[surah, ayah, wordIdx, startMs, endMs]` recitation sync arrays |
| `MRM1` | **Study Overlays Pack** | v2 Target | `quran_mutashabihat_phrase_ayah` spans + triliteral morphological roots & lemmas |

---

## 2. `MAG2` Layout (Atomized + MTX Implied-Midpoint + Sparse `SCLX` Deltas)

```text
Header:
  magic[4]      = "MAG2"
  version: u16  = 2
  flags: u16    // bit 0: hasSclxDeltas, bit 1: zstdCompressedPayload, bit 2: crossPageShared
  quant: u16
  upem: f32
  ascender: f32
  descender: f32
  atomCount: u32
  glyphCount: u32
  cutCount: u32

Payload (raw or zstd-compressed using tradition .zdict):
  1. AtomPool[atomCount]:
     - kind: u8           // 0=BASE, 1=DOT, 2=HARAKAT, 3=WAQF_MARK, 4=MEDALLION
     - windingMeta: u8    // packed (outerLoopCount:4, innerHoleCount:4) for Gate G9
     - bbox[4]: zigzag    // origin normalized at (0,0) -> (0, 0, w, h)
     - MTX Curve Stream:
       - contourCount: varint
       - opsBits (2-bit packed op flags: MOVE_START / LINE / QUAD / QUAD_IMPLIED_MID)
       - dx[], dy[] separate streams (relative from prev point, implied midpoints omitted)
  2. Glyphs[glyphCount]:
     - nativeGid: u32
     - variantTag: u16
     - bbox[4]: zigzag
     - atomRefCount: varint
     - AtomRef[]: (atomIdx: varint, offX: zigzag, offY: zigzag)
     - sclxDeltaFlag: u8  // 0=none, 1=lo(50)+hi(200) point deltas for continuous blend
       [optional per-point zigzag dx/dy deltas when sclxDeltaFlag == 1]
  3. CutLigatures[cutCount]:
     - glyphIdx: varint, pieceCount: u8, sub-piece atom geometries
```

---

## 3. `MAP2` Word-Reference Layout

```text
Header:
  magic[4]      = "MAP2"
  version: u16  = 2
  quant: u16
  pageNumber: u16
  pageWidth: f32
  pageHeight: f32
  flags: u16        // bit 0: wordRefMode (Class B), bit 1: hasMarginalia, bit 2: zstdPayload
  lineCount: u16
  wordCount: u16
  inlineGlyphCount: u32   // 0 for Class B wordRefMode!
  marginMarkerCount: u16

Lines[]: same line metrics + topSkyline[16], bottomSkyline[16] quantized heights
Words[]:
  - surahNo: u16, ayahNo: u16, wordPos: u16
  - tokenMeta: u8         // low 3 bits = tokenType, high 5 bits = waqfCode (0..7)
  - refIdx: varint        // wordRefMode -> index in MAR2 uniqueWords; inlineMode -> index in MAP strings
  - x, y: zigzag
  - kashidaVariantOrInlineCount: varint
Marginalia[]:
  - kind: u8              // 1=RUB_EL_HIZB, 2=RUKU, 3=SAJDAH, 4=JUZ_CORNER, 5=MANZIL
  - unitNo: u16, subQuarter: u8, anchorLine: u8, surah: u16, ayah: u16
```

---

## 4. `SLG1` GPU Curve & Spatial Band Buffers

Packed at **`MAG2` Atom granularity** (`~15–35 Q curves` per atom) for minimal fragment shader divergence:
- **`curveTexels` (`Float32` `RGBA` × `N`):** Stores quadratic segments `(p0x, p0y, p1x, p1y)` with `p2` stored in contiguous strip or paired next texel (`(p2x, p2y, bandTerminate, 0)`).
- **`bandHeaders` (`Uint32` `RG` × `M`):** `(curveStartOffset, curveCount)` for `B_h` horizontal bands + `B_v` vertical bands per atom, pre-sorted descending by curve `maxX` (horizontal rays) and `maxY` (vertical rays) for early loop termination in GLSL ES 3.0.

---

## 5. `MIDAD3` Columnar SoA, Velocity Prediction & `MJUZ` JBIG2 Architecture (`MAG3` / `MAR3` / `MAP3` / `MST2` / `MJUZ`)

| Magic | Role | Status | Key v3 Gains |
|---|---|---|---|
| `MAG3` | **Columnar SoA + Velocity MTX3 Glyph Table** | Production v3 | Separates `kind[]`, `windingMeta[]`, column-wise `bbox[4][]`, `refCounts[]`, `atomRefs[]`, affine `(sx_permille, sy_permille)`, conditional `hasSclx`, and `MTX3` 2nd-order velocity-predicted coordinates compressed via dict-free `Zstd-22`. |
| `MST2` | **Canonical Script Strings + Ayah Skeleton** | Production v3 | Adds sorted canonical Ayah `(surah, ayah, [(stringIdx, tokenType, waqfCode)])` skeletons across all 12 script traditions (`2.36 MiB` total). |
| `MAR3` | **Sparse Step-Mask + Skeleton Word Runs** | Production v3 | Uses `stepZeroMask` (`bit0=xAdv!=0, bit1=xOff!=0, bit2=yOff!=0, bits 3..7=flags`) with tuple-local correlation + optional `omitAyahTokens` (reconstructed 1:1 from `MST2`), shrinking Ayah packs to **`10–210 KB` glyphs + `202–534 KB` runs**. |
| `MAP3` | **Columnar SoA Mushaf Page** | Production v3 | Stores delta-coded `ayahId`, columnar coordinates, `(1000+zigzag)` `scaleX`, and SoA lines/words/glyphs (`~908–1053 KB` total for 604–847 pages). |
| `MJUZ` | **Solid 30-Juz Streamable Archive + `MasterAtomPool`** | Production v3 | Pairs a deduplicated edition-wide `master_atoms.midad` (`Vector-JBIG2` Hausdorff + Euler parity + quantized affine instancing) with 30 solid `Zstd-22` `juzXX.mjuz` archives (`~230–310 KB` per Juz). |

---

## 6. `MIDAD4` Tiered Core+Juz Sharding, `QVL4`, `MATX`, & `MWBW` (`MAG4` / `MJUZ v4` / `QVL4` / `MATX` / `MWBW`)

Built for sub-160 ms cold loads (`1.17–1.90 MiB` first-page boot across `madani_1441`, `kfqpc_v4`, and `kfqpc_v1`), sacred anti-Xerox JBIG2 parity (`192 px/em` `1.8%` area 3x3 eroded XOR `hard_err == 0` + `0.030%` whole-glyph auto-demotion), sub-word letter selection, and zero-dependency offline Quran study:

| Magic | Role | Status | Key v4 Design |
|---|---|---|---|
| `MAG4` | **Dictionary-Trained Tiered Vector Atoms (`core_masters` + `atoms.zdict`)** | Production v4 | Extends `MAG3` with flag bit `4` (`has_external_shared_atoms`, pooling `core_masters.midad` <= 8,000 cross-Juz core atoms + per-Juz local atom banks) and flag bit `16` (`uses_dict` via `64 KiB` trained `atoms.zdict`), plus quantized affine `(sx, sy)` instance scaling (`+/-20%` mark stretch). |
| `MJUZ v4` | **Tiered `juzXX.mjuz` Shard (`header[4:6] == 0x04 0x00`)** | Production v4 | Bundles a Juz-local `MAG4` atom bank (`juz01`: `914.3 KiB–1.59 MiB`), all Juz `.mpage` layouts, per-page `MAG4` ref chunks, and optional `QVL4` letter hit-boxes into one HTTP fetch alongside `core_masters.midad` + `atoms.zdict`. |
| `QVL4` | **Columnar Sub-Word Letter & Tashkeel Hit-Box Stream** | Production v4 | Stores quantized `(word_idx, char_start, char_len, codepoint, bbox)` spans for `madani_1441` (`333,220` letters / `261,953` pieces across `604` pages) enabling exact letter-level tap, selection, and Tajweed inspection inside pre-shaped Mushafs. |
| `MATX` | **Offline Inverted Search Pack (`study/search.matx`)** | Production v4 | Zstd-compressed canonical normalized text (with QUL Uthmani alef equivalence folds) + Arabic triliteral root index (`6,236` ayahs, `1,651` roots, **`254.7 KiB`** / `260,801 B`) for instant offline word/substring/root search. |
| `MWBW` | **Offline Word-by-Word Gloss Pack (`study/wbw_*.mwbw`)** | Production v4+ | Columnar deduplicated Word-by-Word glossaries (`wbw_en.mwbw`: `83,665` words across `6,236` ayahs, `409.3 KiB`; extensible per locale `wbw_ur`, `wbw_id`, `wbw_bn`, `wbw_tr`, etc.). |

---

## 7. `MIDAD5` Sub-WOFF2 Split-Streams, `4-Page` Micro-Blocks, & Rich Study (`MAG5` / `MBLK5` / `SLG2` / `QVO3` / `MMOR` / `MTRF`)

Designed to eliminate synchronous Class B `864 ms` cold boots, crush `.WOFF2` losslessly across every vector script, share one native Rust decoder across WebAssembly + Android JNI (`midad-rt`), and package full offline study tools:

| Magic | Role | Key v5 Format Architecture |
|---|---|---|
| `MAG5` | **Split-Stream Implied-Midpoint Geometry Table (`Brotli-11` / `Zstd`)** | Separates vector commands into 4 independent homogeneous streams: `ops[]` (nibble-packed 2 ops/byte), `flags_signs[]` (sign bits + `implied_on_curve_midpoint` elision bit), `abs_dx[]` (uintvar), `abs_dy[]` (uintvar), plus optional quantized **`SCLX` variable kashida delta planes** and **`QVL4` sub-word letter span tables**. Compressed via **`Brotli-11`** (`content_flags` records exact compression codec). |
| `MBLK5` | **`4-Page` Micro-Sharded Block (`blocks/b001.mblk`..)** | Universal 4-page bundle for **both** Class A/C (`madani_1441`, `kfqpc_v1`, `kfqpc_v4`) and Class B (`dk_madina_v2`, `uthmani_hafs_v18`, IndoPak, Riwayat): packs block-local `MAG5` glyphs/atoms + `MAP3` page maps + sliced `MAR3` unique words (`Class B`) + sliced `MAS` Tajweed spans + `QVL4` spans (`~45–120 KB` cold p1 fetch!). |
| `SLG2` | **Normalized `RGBA16I` Slug GPU Buffer** | Packs each quadratic Bezier `(p0, p1, p2)` into normalized `[-32767..32767]` `Int16` coordinates (`8 B` header-paired / `12 B` unpacked vs `32 B` `RGBA32F`), paired with **monotonically sorted band references** `(curveStart, curveCount)` for instant GLSL ES 3.0 upload and `4×` smaller VRAM footprint. |
| `QVO3` | **Illuminated Mushaf Chrome & Border Art (`ornaments/chrome.qvo3`)** | Mines genuine calligraphy/floral frames from `ornaments.qvo` (`QVO1`) + QUL headers: full Page 1–2 double-spread frame motifs, 4-corner geometric finials, braided border tiles, and line-anchored `Juz`/`Hizb`/`Sajdah` medallions. |
| `MMOR` | **Offline Quran Morphology & I'rab (`study/morphology.mmor`)** | Dictionary-columnar table built from `quran-morphology.txt` mapping `(surah, ayah, wordPos)` → `POS` tags, triliteral root, lemma, morphological features, and inflections compressed via `Brotli-11`. |
| `MTRF` | **Offline Chunked Tafsir (`study/tafsir_*.mtrf`)** | Surah/100-ayah indexed dictionary chunks (`Brotli-11`) compiled from `tafsir-ar-tafsir-muyassar.db` and `tafsir-en-tafisr-ibn-kathir.db` (`< 100 KB` cold chunk fetch, `0` SQLite runtime dep on Web). |
