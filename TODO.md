# MIDAD (مِداد) — Engine & Pipeline TODO Ledger

**Goal:** Peak-quality, font-agnostic Quran rendering engine for Mushaf + Ayah modes — KMP core (`midad-core`) + build-time compiler (`midad-compile`) + interactive Web Visual Workbench (`midad-workbench`), later imported into `khushu-engine` → `khushu-orchestrator` → `Khushu-new`.

## Milestones

- [x] **M0 · Research Audit & `jj` Initialization**
  - Audited `GROUND.md`, `RESEARCH.md`, `PIPELINE.md`, `SOLUTION.md` vs `Khushu-new`, `khushu-data-api`, `mprea`, `QuranApp`, and web engines.
  - Initialized colocated `jj` repository in `midad/` (`mmsnstru` baseline).
- [x] **M1 · Project Scaffolding (`midad-core` KMP + `midad-compile` Python + `midad-workbench` Bun)**
  - `midad-core` KMP (`jvm` + `js` with TypeScript definitions, matching `khushu-engine` Kotlin 2.4.10 & JDK 21).
  - `midad-compile` (`uv` Python 3.13 + `uharfbuzz` + `fonttools` + `freetype-py` + `numpy` + `pillow`).
  - `midad-workbench` (`bun` Canvas2D/Path2D + Chromium visual gate runner).
- [x] **M2 · S0 Canonical Base & Multi-Source Font/Data Ingestion**
  - Canonical `(riwayah, counting_system)` base from `khushu-data-api/data/packs/quran-core.db` + `mprea/data/qul/` + `token_type` + SHA-256 `text_digest`.
  - Tajweed span ingestion (`quran.ws` 147,255 spans + QUL `qpc-hafs-tajweed.json` + `mprea` `md5` spans).
  - Collective font registry & acquisition (Uthmani Hafs, DigitalKhatt V1/V2, DigitalKhatt IndoPak, IndoPak Nastaleeq Waqf Lazim, Amiri Quran, Scheherazade New, Noto Naskh, PDMS Saleem, KFQPC V1/V2, plus Class A Madani 1441H QVP1/QVL1).
- [x] **M3 · `midad-compile` Shaper, Deduplicated Geometry & Ligature Splitter**
  - HarfBuzz RTL shaper + DigitalKhatt kashida/proportional line-justification + multi-digit QUL rosette synthesis + `me_quran` `U+065E → U+064C` tanween restoration.
  - Deduplicated vector glyph table (`glyphs.midad` — `279 KB–5.1 MB` per 604/610-page Class B Mushaf) + per-page `.mpage` + per-script `runs.midad` + `ornaments/glyphs.midad` + Class C `kfqpc_v1`.
  - Geometric ligature cutter (Naskh vertical + Nastaleeq 35° diagonal spine split for multi-rule Tajweed glyphs).
  - `QVP1` ingestion & continuous delta origin fix (`0.00 pt` rosette placement).
- [x] **M4 · `midad-core` KMP Engine (`jvm` + `js`)**
  - Binary pack decoders (`MidadPackCodec`, `QvpCodec`).
  - Layout modes: `Printed`, `Fitted`, `Adaptive` (word-boundary Mushaf line wrap), `Reading` (Ayah flow).
  - Style layers: `Theme` (`Light` / `Paper` / `Sepia` / `Dark` / `AMOLED`), `Tajweed`, `RecitationFocus`, `HifzMask` (`Words` / `Ayahs` / `FirstLetter`), `Mutashabihat`.
  - Gap-aware word/letter/mark hit-tester + lossless SVG crop exporter + JS bridge.
- [x] **M5 · MIDAD v2 Pipeline, WebGL2 Slug, QUL/Riwayah Corpus & Verification**
  - Implemented `MAG2`/`MAR2`/`MAP2`/`MST1`/`QVO2`/`MRM1`/`MAT1`/`SLG1` + `Zstd-19` across `midad-compile`, `midad-core` KMP (`jvm` + `js`), and `midad-workbench`.
  - Compiled full corpus (`24` Ayah packs / `23.50 MB`, `15` Mushaf editions / `192.57 MB` including full 604p `madani_1441`, `kfqpc_v1`, `kfqpc_v4`, 847p `indopak_13_dk`, and 4 KFGQPC Riwayah Mushafs, plus `chrome.qvo2` 114 Surah calligraphy banners & `study.mrm1` + `12` reciters).
  - Verified KMP `jvmTest` + `jsProductionLibraryCompileSync`, WebGL2 Slug + `30` Chromium visual checks (`0` browser errors), and `G1`–`G9` quality gates (`<= 0.35 UPM` Hausdorff & Euler/dot topological parity).
- [x] **M5.5 · MIDAD v3 Extreme Compression & Zero-GC High-Speed Runtime**
  - Implemented `curve_refit.py` (corner-preserving quadratic Bézier refitter), `atom_clusterer.py` (Vector-JBIG2 `MasterAtomPool` with quantized affine instancing), `v3_codec.py` + `v3_packer.py` (`MAG3` / `MAR3` / `MAP3` / `MST2` / `MJUZ` + `Zstd-22`), cutting the entire corpus from `222.48 MB → 164.80 MiB` (`kfqpc_v4`: `130.27 MB → 34.89 MiB` / `-73.2%`, `ayah`: `23.50 MB → 17.91 MiB`).
  - Built zero-GC primitive `MidadSceneBuffer` & runtime `MidadSlugBuilder` (`midad-core`) + universal per-page compact WebGL2 Slug v3 & direct numeric `Path2D` rendering (`midad-workbench`).
  - Verified `7/7` pytest gates (`G1`–`G9` + `kfqpc_v1` `MasterAtomPool` Euler parity), Gradle JVM+JS suites, and `32/32` Chromium visual checks + 60-frame benchmarks (`0.7–2.1ms` median frame time, `0` browser errors).
- [x] **M5.8 · MIDAD v4 ("Total Dominance") Tiered Sharding, Rust JBIG2-Safe Engine & Unified WebGL2**
  - Built `midad-compile/rust` PyO3 accelerator (`fast_refit_batch`, `cluster_atoms_batch` with zero-area-clean Euler parity + `192 px/em` `1.8%` area 3x3 eroded XOR anti-Xerox JBIG2 guard + `+/-20%` mark stretch, `try_split_subwords_batch`, `verify_raster_xor_batch`, `zdict` trainer; `4/4` Rust release tests passing).
  - Implemented `MIDAD4` codecs (`MAG4` + `atoms.zdict` + `MJUZ v4` `juz30_tiered` + `QVL4` + `MATX` + `MWBW`) across `midad-compile` and zero-GC `MidadAtomBank` + `MidadSearchEngine` in `midad-core` (`10/10` JVM tests + JS compile/TS validation passing).
  - Compiled all 604 pages directly from lossless raw `QVP1` / HarfBuzz `.TTF`/`.tar.zst` sources with whole-glyph `0.030%` XOR auto-demotion (`madani_1441`: `28.02 MiB`, `1.17 MiB` p1, `29/594,873` demoted; `kfqpc_v4`: `38.13 MiB`, `1.77 MiB` p1, `110/179,866` demoted; `kfqpc_v1`: `51.69 MiB`, `1.90 MiB` p1, `6,288/88,207` demoted) + `search.matx` (`254.7 KiB`) + `wbw_en.mwbw` (`409.3 KiB`).
  - Upgraded `midad-workbench` to `@bokuweb/zstd-wasm` (`11–32×` faster cold p1 decode: `85.6–243.5 ms`) + Unified WebGL2 SDF+Slug shader with zero-CPU-reupload `uCamera` zoom (`0.0 ms` median / `0.1 ms` p99 across 60 zoom frames) + `37/37` Chromium visual checks (`0` browser errors) + `8/8` `pytest` gates (`G1`–`G10`).
- [x] **M5.9 · MIDAD v5 ("Structural Leaps") `MAG5`/`MBLK5`, Rust `midad-rt`, Offline Study Packs & `QVO3` Chrome**
  - Implemented `MAG5` (WOFF2 split-streams + exact implied-midpoint elision + `Brotli-11`), `MBLK5` 4-page micro-sharding across all `15` Mushaf editions (`b001 = 38.9–190.8 KB`; `dk_madina_v2` p1 cold `863.9 → 56.1 ms`, `uthmani_hafs` p1 `15.9 ms`, `madani_1441` p1 `39.2–49.0 ms`, `kfqpc_v1` `45.69 MiB` / `55.2 ms`, `kfqpc_v4` `32.98 MiB` / `145.1 ms`), plus spread `leftGlyphTable` merging (`mergeGlyphTablesForSpread`) for facing per-page editions.
  - Built portable Rust `midad-rt` crate (`midad_rt.wasm` `266.5 KB` for Web + `libmidad_rt.so` `572.1 KB` C-ABI/JNI for Android `M6`, `midad_rt` `2/2` + `midad_native` `4/4` tests passing) with `SLG2` band packing and zero-GC Brotli arena decode.
  - Compiled offline `study/` packs (`morphology.mmor` `480.4 KB` / `77,429` words, `tafsir_muyassar_ar.mtrf` `407.6 KB`, `tafsir_ibn_kathir_en.mtrf` `1.93 MB`, `wbw_{en,ur,id,bn,tr}.mwbw` `260.8–419.2 KB`), KFGQPC `042.qvp` filigree borders/finials/medallions into `chrome.qvo2` (`306.8 KB`), Knuth-Plass DP Adaptive layout + `SCLX` kashida, gamma-corrected WebGL2 stem darkening, Tajweed rule isolator, and verified `13/13` JVM tests + `42/42` Chromium visuals (`0` errors) + `9/9` `pytest` (`G1`–`G11`) gates.
- [ ] **M6 · Family Integration (`khushu-engine` → `khushu-orchestrator` → `Khushu-new`)**
  - Import `midad-core` JVM artifact into `khushu-engine`.
  - Add MIDAD pack plans & endpoints in `khushu-orchestrator` + `QuranSettingsDto` updates in `khushu-engine:store`.
  - Wire `MidadWordCanvas` (`Canvas.drawGlyphs` + cut-ligature `Path`) and `MidadMushafCanvas` in `Khushu-new`, fixing script selection and verifying on RMX2001.
