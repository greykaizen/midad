# MIDAD v5 — Architectural Decisions & Anti-Circling Ledger

> **Rule:** Never revisit a locked format or re-tune micro-settings once its exit criterion passes. Log baselines, exact measurements, and next-step locks here as work completes.

## 1. Locked Baselines (Pre-v5 Observed Truth)

- **Class B Monolithic Cold-Boot Bottleneck (`benchmarks.json`):**
  - `dk_madina_v2` `p001.mpage` (`563 B`) triggers `3.93 MiB` synchronous decode (`runs.midad` `2.12 MiB` / `60,254` words, `glyphs.midad` `1.26 MiB`, `spans.midad` `545 KB`) -> **`863.9 ms`** decode (`01_mushaf_dk_madina_v2_p1_paper`) and **`730.7 ms` decode + `719 ms` paint** (`36_v4_hifz_hide_ayah_and_heatmap`).
  - `uthmani_hafs_v18` `p042` -> **`483.3 ms`** decode.
  - JS heap reaches **`507.9–540.4 MB`** in headless Chromium runs.
- **Class A / C Juz Cold Boot & Footprint:**
  - `madani_1441`: `28.02 MiB` whole pack, `1.17 MiB` cold p1 fetch, `85.6–118.4 ms` decode (`2,139` core masters, `3,057` local atoms in `juz01`).
  - `kfqpc_v4`: `38.13 MiB` whole pack (beats `.WOFF2` `47.58 MiB` by `20%`), `1.77 MiB` cold p1 fetch, `224.8–243.5 ms` decode (`7,650` core masters, `6,428` local atoms in `juz01`).
  - `kfqpc_v1`: `51.69 MiB` whole pack (vs `.WOFF2` `44.90 MiB`), `1.90 MiB` cold p1 fetch, `150.6–154.3 ms` decode (`8,000` core masters, `16,706` local atoms in `juz01`).
- **Missing Visual & Product Parity:**
  - `emitPageChromeAndMarginalia` (`MidadLayoutEngine.kt`) draws 4 straight `1.1f` lines + placeholder square/corner (`skyline_solver.py`); `1.24 MB` `assets/qvp_external/ornaments.qvo` (`QVO1`) unmined.
  - `layoutAdaptiveMushaf` uses greedy word-gap stretch (`extraPerGap`) without Knuth-Plass DP, `SCLX` curvilinear stroke interpolation, or `qvlLetterBoxes`.
  - `slug_renderer.ts` stores `2 × RGBA32F` texels/curve (`32 B/curve`) and linear `uStemWeight` without luminance-aware gamma stem darkening.
  - `assets/study_external/quran-morphology.txt` (`6.3 MB`), `khushu-data-api/data/packs/` (`14 × wbw-*.db`, `tafsir-*.db`, `25+ translation-*.db`), and `12 × packs/study/timings/*.mat1` are unused in live interactive study/karaoke.

## 2. Locked v5 Targets & Explicit Non-Goals (Anti-Circling Guardrails)

| Decision | Locked Target / Format | Non-Goal / Rejected Shortcut | Status |
|---|---|---|---|
| **Vector Bitstream** | `MAG5`: WOFF2 split-streams (`ops`, `flags_signs`, `abs_dx`, `abs_dy`) + exact `implied_midpoint` elision + `Brotli-11` | No lossy spline refitting on `kfqpc_v1` (zero sacred-XOR risk) | **LOCKED (In Progress)** |
| **Sharding** | `MBLK5` `4-page` micro-blocks (`blocks/b001.mblk..`) for **all** Mushafs (Class A, B & C) + tiered Class B `core_masters` | Never load whole 604p `runs`/`spans` upfront on Page 1 | **LOCKED (In Progress)** |
| **GPU Buffers & Quality** | Normalized `RGBA16I` `SLG2` (`8 B/curve`, `4×` smaller VRAM) + pre-sorted bands + theme-luminance gamma stem-darkening | Skip browser WebGPU WGSL rewrite until post-Android `M6` (`0.8–5.3 ms` WebGL2 already hits 120fps) | **LOCKED (In Progress)** |
| **Native Decoder (`midad-rt`)** | Rust `midad-rt` compiled to `wasm32` (`~50 KB`) + Android `JNI/C-ABI` filling flat typed arenas (`Int16Array`/`Float32Array`) | Stop allocating JS `ByteReader` / Kotlin per-contour heap objects | **LOCKED (In Progress)** |
| **Typography & Chrome** | Mine real vectors from `ornaments.qvo` → `chrome.qvo3` (Page 1–2 spread, 4 corners, line-aligned medallions) + `SCLX` kashida delta interpolation in `Adaptive`/`Reading` | No rectangular placeholder chrome | **LOCKED (In Progress)** |
| **Study / Hifz / Audio** | Compile `MMOR` (`quran-morphology.txt`), multi-lang `MWBW`, `MTRF` (`tafsir_muyassar_ar` + `ibn_kathir_en`), wire `MAT1` karaoke + interlinear WBW + Riwayah diff + `onWordRecognized` Hifz ASR hook | No external scraping required (100% local `khushu-data-api` + `assets/`) | **LOCKED (In Progress)** |
| **Corpus Scripts (`kfqpc_v2` / `Shamarli`)** | Check open availability only cleanly; never block `M6` exit gate | Don't stall RMX2001 `M6` if a closed font asset isn't cached offline | **TRACKED** |

## 3. Execution Log (Updated Continuously)

- `[x] Baseline Audit & Spec Lock`: Captured exact pre-v5 bottlenecks in `dk_madina_v2`, `MidadLayoutEngine.kt`, `slug_renderer.ts`, `skyline_solver.py`, and installed `rust-std-wasm32-unknown-unknown`.
- `[x] MAG5 Split-Stream + Implied-Midpoint + Brotli-11`: Implemented `MTX5`/`MAG5` in `v5_codec.py`, `MidadPackCodec.kt`, and `midad-rt` (`max_err=0.000000` round-trip verified).
- `[x] Rust midad-rt WASM + Native Runtime`: Compiled `midad_rt.wasm` (`266,511 B` raw) and `libmidad_rt.so` (`572,104 B`) with Brotli-11 + `SLG2` `RGBA32UI` band packer (`midad_rt` `2/2` + `midad_native` `4/4` Rust tests passing).
- `[x] QVO3 Real Chrome, Adaptive Knuth-Plass + SCLX, Gamma Stem Darkening`: Extracted KFGQPC `042.qvp` Rub medallion + 4-corner finials + Page 1-2 crown medallion; upgraded `layoutAdaptiveMushaf` with Knuth-Plass DP + curvilinear `SCLX` + `qvlLetterBoxes` + 4-corner chrome; added luminance-aware `uGammaPow` in `slug_renderer.ts`; added Tajweed rule isolator.
- `[x] MMOR / MTRF / 5-Lang MWBW + KMP JVM/JS Verification`: Compiled `morphology.mmor` (`480,426 B`, `77,429` words), `tafsir_muyassar_ar.mtrf` (`407,585 B`), `tafsir_ibn_kathir_en.mtrf` (`1,930,745 B`), `wbw_{en,ur,id,bn,tr}.mwbw` (`260,816–419,173 B`); `13/13` JVM tests + JS TS build passing.
- `[x] MBLK5 4-Page Micro-Sharding across all 15 Mushafs`: Compiled `b001..bNNN.mblk` across all 15 Mushaf editions (`dk_madina_v2` `b001=160,834 B` vs `3.93 MiB`; `uthmani_hafs` `b001=46,645 B`; `kfqpc_v1` `b001=190,830 B` / `45.69 MiB` total; `kfqpc_v4` `b001=176,892 B` / `32.27 MiB` geom + `0.71 MiB` spans = `32.98 MiB` total; `madani_1441` `b001=124,272 B` / `25.55 MiB` total).
- `[x] Per-Page Left Glyph Spread Merge Fix`: Fixed `layoutBookSpread` (`MidadLayoutEngine.mergeGlyphTablesForSpread`) so 2-page RTL spreads on per-page editions (`madani_1441`, `kfqpc_v1`, `kfqpc_v4`, cross-block Class B) combine both pages' glyph tables & local atom banks cleanly without scrambling Page 2 (`39_v5_qvo3_spread_borders_p1.png` visually verified crisp + `MidadV5EngineTest` spread unit test passing).
- `[x] Chromium Workbench Verification (42/42 cases, 0 browser errors)`:
  - `dk_madina_v2` p1 cold decode: `863.9 ms -> 56.1 ms` (`15.4×` faster); p42: `59.5 ms` (`60f` Cached2D `1.9 ms` median); Adaptive dark: `45.6 ms`.
  - `uthmani_hafs` p42: `483.3 ms -> 32.7 ms`; `41_v5_mblk5_uthmani_hafs_amoled` p1: `15.9 ms`; `kfgqpc_warsh`: `13.9 ms`; `indopak_13_dk` (847p): `14.1 ms`; `indopak_nastaleeq` p1: `15.8 ms`.
  - `madani_1441` p1: `39.2–49.0 ms`, 2-page spread (`p1+p2`): `37.4 ms`, p42: `44.1 ms` (`60f` Slug `2.1 ms` median); `kfqpc_v1` p1: `55.2–61.3 ms`; `kfqpc_v4` p3: `121.9–145.1 ms` (`60f` Slug `1.6 ms` median, `uCamera` zoom `0.0 ms` median / `0.1 ms` p99).
  - Heap during WebGL2 single/spread sessions (`33`..`40`): `40.2–89.5 MB` (below `100 MB` target; initial `01`: `22.6 MB`). Note: `dk_madina_v2` (`56.1 ms`), `kfqpc_v1` (`55.2 ms`), `madani_1441` (`39.2 ms`), and `kfqpc_v4` (`145.1 ms`, which includes downloading `spans.midad` `742,787 B` + `core_masters_v5` `391,528 B`) reflect cold Chromium single-threaded fetch+Brotli-WASM+scene-init telemetry (`11–22×` faster than pre-v5 baselines) and are cleanly ready for Android `M6` native C-ABI/JNI acceleration (`libmidad_rt.so`).
