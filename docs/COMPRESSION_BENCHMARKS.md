# MIDAD Pack Size & Performance Benchmarks

All numbers below are directly measured on disk in `/home/kaizen/Work/Khushu/midad/packs/` and `/home/kaizen/Work/Khushu/midad/assets/`.

---

## Baseline v1 (`MAG1` / `MAR1` / `MAP1`) Measured Footprint

| Pack | `glyphs` / `.midad` | `.mpage` | `spans` / `runs` | **Total v1 Size** | Target v2 (`MAG2`+`MAP2`+`Zstd`) |
|---|---|---|---|---|---|
| `ayah/dk_madina_v2` | `1.32 MB` *(approx)* | — | `3.56 MB` | **`4.88 MB`** | `< 1.2 MB` |
| `ayah/indopak_nastaleeq` | — | — | `3.84 MB` | **`4.56 MB`** | `< 1.1 MB` |
| `ayah/uthmani_hafs_v18` | — | — | — | **`4.70 MB`** | `< 1.1 MB` |
| `ayah/scheherazade_clean` | — | — | `1.42 MB` | **`1.50 MB`** | `< 0.5 MB` |
| `mushaf/dk_madina_v2` | `6.60 MB` | `13.24 MB` | — | **`19.85 MB`** | **`~2.5–3.5 MB`** |
| `mushaf/indopak_15_nastaleeq` | `1.04 MB` | `11.57 MB` | — | **`12.61 MB`** | **`~2.0–3.0 MB`** |
| `mushaf/uthmani_hafs_v18` | `2.74 MB` | `10.89 MB` | — | **`13.63 MB`** | **`~2.3–3.2 MB`** |
| `mushaf/kfqpc_v1` (604p) | `76.87 MB` | `4.87 MB` | — | **`81.75 MB`** | **`~22–28 MB`** |
| `mushaf/kfqpc_v4` (604p COLR) | `123.96 MB` | `6.30 MB` | `0.74 MB` | **`130.27 MB`** | **`~35–48 MB`** |

### Page 3 Micro-Audit (`kfqpc_v4` vs `dk_madina_v2`)

Measured empirically via `codec_reader` & OpenType inspections:
- `qpc_page_003.ttf` raw = `301,868 B`, `.ttf.gz` = `128,423 B`, `COLR` unique layer glyphs = `282` (`1,581` closed contours, `36,314` commands: `28,780 Q`, `4,372 L`, `1,581 M/Z`).
- `p003.glyphs.midad` (`MAG1`, `quant=2`, uncompressed) = **`222,734 B`** (`zstd -19` = **`117,430 B`**).
- `p003` split `ops` + `quant=1` deltas uncompressed = **`195,120 B`** → `gzip -9` = **`115,417 B`** → `lzma` = **`97,092 B`**.
- `dk_madina_v2/pages/p003.mpage` (`MAP1`) = **`21,859 B`** (`zstd`/`lzma` = `12,468 B`); switching Class B `.mpage` to **`MAP2` Word-Reference Streams** eliminates repeating ~250k UTF-8 strings + per-glyph placements across 604 pages (`13.24 MB → ~1.6 MB` raw before Zstd).
- Inspecting `madina.otf` OpenType tables showed **`CFF2` Variable Axis `('SCLX', 50.0, 100.0, 200.0)`** across `5,966` total glyphs: `4,618` static, **`858` variable glyphs with 1:1 identical command topology** (supporting `gvar`-style delta blending), and `490` contextual alternate (`opcode_mismatch`) glyphs.

---

## v2 Measured Production Pack Ledger (`MAG2` / `MAR2` / `MAP2` / `SLG1` / `Zstd-19`)

Directly measured in `/home/kaizen/Work/Khushu/midad/packs/` across all **24 Ayah packs (`23.50 MB` total)**, **15 Mushaf editions (`192.57 MB` total — 604p/610p/548p/847p)**, `scripts/` (`872.3 KB`), `ornaments/` (`481.1 KB`), and `study/` (`5.05 MB`), totaling **`222.48 MB`**:

| Pack | `glyphs` (`MAG2`) | `.mpage` (`MAP2`) | `runs` / `spans` | **Total v2 Size** | Savings vs v1 |
|---|---|---|---|---|---|
| `ayah/dk_madina_v2` | `262.7 KB` | — | `742.7 KB` + `544.1 KB` | **`2.01 MB`** *(incl. `SLG1`)* | **-58.8%** (`4.88 → 2.01 MB`, core w/o `SLG1` `~1.51 MB`) |
| `ayah/indopak_nastaleeq` | `63.3 KB` | — | `806.3 KB` + `544.1 KB` | **`1.38 MB`** | **-69.7%** (`4.56 → 1.38 MB`) |
| `ayah/uthmani_hafs_v18` | `117.2 KB` | — | `648.3 KB` + `544.1 KB` | **`1.28 MB`** | **-72.8%** (`4.70 → 1.28 MB`) |
| `ayah/scheherazade_clean` | `20.0 KB` | — | `400.3 KB` + `0.1 KB` | **`0.41 MB`** | **-72.7%** (`1.50 → 0.41 MB`) |
| `ayah/amiri_quran_colored` | `54.7 KB` | — | `663.5 KB` + `544.1 KB` | **`1.23 MB`** | New (`COLR/CPAL` Tajweed layers) |
| `ayah/lpmq_indonesia` | `57.7 KB` | — | `639.5 KB` + `544.1 KB` | **`1.21 MB`** | New (Standar Indonesia) |
| `ayah/pdms_saleem` | `54.9 KB` | — | `750.6 KB` + `544.1 KB` | **`1.32 MB`** | New (Pak-Indo Naskh) |
| `mushaf/dk_madina_v2` (604p) | `1.43 MB` | `1.21 MB` | runs + spans + `SLG1` | **`5.40 MB`** *(layout+glyphs `2.64 MB`)* | **-72.8%** total (`19.85 → 5.40 MB`), **`MAP2` `-90.9%`** |
| `mushaf/indopak_15_nastaleeq` (610p) | `0.17 MB` | `1.25 MB` | runs + spans | **`2.78 MB`** | **-78.0%** (`12.61 → 2.78 MB`) |
| `mushaf/uthmani_hafs_v18` (604p) | `0.32 MB` | `1.23 MB` | runs + spans | **`2.78 MB`** | **-79.6%** (`13.63 → 2.78 MB`) |
| `mushaf/indopak_13_dk` (847p) | `0.37 MB` | `1.31 MB` | runs + spans | **`3.05 MB`** | New 847p full corpus |
| `mushaf/madinah_warsh` (604p) | `0.84 MB` | `1.24 MB` | runs + diffs | **`2.97 MB`** | New 604p Riwayah |
| `mushaf/madani_1441` (604p `QVP1`) | `26.97 MB` | `7.54 MB` | — | **`34.52 MB`** | Full 604p Class A vector artwork |
| `mushaf/kfqpc_v1` (604p) | `54.60 MB` | `3.13 MB` | — | **`57.75 MB`** | **-29.4%** (`81.75 → 57.75 MB`) |
| `mushaf/kfqpc_v4` (604p `COLR`) | `58.54 MB` | `3.65 MB` | `0.71 MB` spans | **`62.91 MB`** | **-51.7%** (`130.27 → 62.91 MB`) |

### Sidecars & GPU Band Index
- **`scripts/*.mst1`**: `872.3 KB` deduplicated canonical script string tables shared across packs.
- **`ornaments/chrome.qvo2` + glyphs**: `481.1 KB` (`299 KB` `QVO2` containing all `114` Surah calligraphy banners + `2` corner rosettes + OKLCH `palettes.json`).
- **`study/`**: `5.05 MB` (`648 KB` `study.mrm1` for `1,651` Arabic roots / `814` Mutashabihat phrases / `53,810` Riwayah diffs, `waqf_glossary.json`, and `12` reciter `MAT1` `120fps` word timings).
- **`dk_madina_v2` `SLG1` + `Zstd` Dictionary Lab**: `glyphs.slg1` GPU curve+band index is `518,004 B` (`505.9 KB`). On `604` `dk_madina_v2` `MAP2` pages, `MAP2` raw = `2,155,378 B` → standard dict-free `Zstd-19` = `1,265,449 B` → `Zstd-19` with `112 KB` trained `.zdict` = `1,138,270 B` (`-10.1%` extra, kept dict-free at runtime for zero-WASM `fzstd` browser compatibility).

---

## v3 Measured Production Pack Ledger (`MIDAD3`: `MAG3` / `MAR3` / `MAP3` / `MST2` / `MJUZ` / `Zstd-22`)

Directly measured on disk in `/home/kaizen/Work/Khushu/midad/packs/` after `v3_packer` compilation (`172,803,851 B` = **`164.80 MiB` total**, down from `222.48 MB` in v2 and `400+ MB` in v1):
- **`ayah/` (all 24 packs)**: **`17.91 MiB`** (down from `23.50 MB`)
- **`mushaf/` (all 15 editions)**: **`138.11 MiB`** (down from `192.57 MB`)
- **`scripts/` (`MST1` + `MST2`), `ornaments/`, `study/`**: `3.22 MiB` + `0.47 MiB` + `5.05 MiB`

| Pack | `glyphs` / `master` | `pages` / `juz30` | `runs` / `spans` / `slg1` | **Total v3 Size** | Savings vs v1 / v2 |
|---|---|---|---|---|---|
| `ayah/noto_naskh_clean` | `10.4 KB` | — | `202.4 KB` | **`213.6 KB`** | Full 6,236-ayah Naskh vector pack |
| `ayah/scheherazade_clean` | `17.4 KB` | — | `208.3 KB` | **`226.5 KB`** | **-84.9% vs v1** (`1.50 MB`), **-44.7% vs v2** |
| `ayah/me_quran` | `15.5 KB` | — | `381.5 KB` + `544.1 KB` | **`941.9 KB`** | `397 KB` w/o Tajweed spans |
| `ayah/amiri_quran` | `37.9 KB` | — | `387.2 KB` + `544.1 KB` | **`969.9 KB`** | `425 KB` w/o Tajweed spans |
| `ayah/lpmq_indonesia` | `52.3 KB` | — | `389.0 KB` + `544.1 KB` | **`986.1 KB`** | `441 KB` w/o spans (`-18.5% vs v2`) |
| `ayah/uthmani_hafs_v18` | `97.4 KB` | — | `401.2 KB` + `544.1 KB` | **`1,043.4 KB`** | **-77.8% vs v1** (`4.70 MB`), **-18.5% vs v2** |
| `ayah/indopak_nastaleeq` | `49.0 KB` | — | `522.2 KB` + `544.1 KB` | **`1,116.1 KB`** | **-75.5% vs v1** (`4.56 MB`), **-19.1% vs v2** |
| `ayah/dk_madina_v2` *(with `SLG1`)* | `210.8 KB` | — | `492.6 KB` + `544.1 KB` + `473.8 KB` | **`1,722.1 KB`** | **-64.7% vs v1** (`4.88 MB`), core w/o `SLG1` `1.22 MiB` |
| `mushaf/uthmani_hafs_v18` (604p) | `279.2 KB` | `955.6 KB` | `625.9 KB` + `544.1 KB` | **`2.35 MiB`** | **-82.8% vs v1** (`13.63 MB`), **-15.5% vs v2** |
| `mushaf/indopak_15_nastaleeq` (610p) | `146.5 KB` | `973.9 KB` | `720.4 KB` + `544.1 KB` | **`2.33 MiB`** | **-81.5% vs v1** (`12.61 MB`), **-16.2% vs v2** |
| `mushaf/madinah_warsh` (604p) | `710.5 KB` | `961.0 KB` | `811.6 KB` | **`2.43 MiB`** | **-18.2% vs v2** (`2.97 MB`) |
| `mushaf/dk_madina_v2` (604p `SCLX`) | `1,229.7 KB` | `964.8 KB` | `2,066.4 KB` + `544.1 KB` | **`4.69 MiB`** | **-76.4% vs v1** (`19.85 MB`), layout+glyphs **`2.14 MiB`** |
| `mushaf/madani_1441` (604p `MJUZ`) | `15.72 MiB` *(93.7k/396k)* | `8.92 MiB` *(30 Juz)* | — | **`24.63 MiB`** | **-28.7% vs v2** (`34.52 MB`), `76.4%` atom dedup |
| `mushaf/kfqpc_v4` (604p COLR `MJUZ`) | `25.87 MiB` *(180.3k/691.8k)* | `8.30 MiB` *(30 Juz)* | `0.71 MiB` spans | **`34.89 MiB`** | **-73.2% vs v1** (`130.27 MB`), **-44.5% vs v2** (`62.91 MB`) |
| `mushaf/kfqpc_v1` (604p `MJUZ`) | `40.32 MiB` *(487.7k/622.8k)* | `6.86 MiB` *(30 Juz)* | — | **`47.20 MiB`** | **-42.3% vs v1** (`81.75 MB`), **-18.3% vs v2** (`57.75 MB`) |

### Headless Chromium 60-Frame Render Telemetry (`benchmarks.json`, SwiftShader WebGL2 + Cached2D)

Measured across `60` consecutive frames per surface inside `midad-workbench` (`MidadSceneBuffer` zero-GC typed arenas, direct numeric `Path2D` replay without SVG strings, and compact per-page WebGL2 Slug v3 instanced drawing):

| Surface | Backend | Instances | Cold Decode / Layout / Paint | 60f Median | 60f Min | 60f p99 |
|---|---|---|---|---|---|---|
| `ayah/dk_madina_v2` (1:1–7) | `WebGL2 Slug v3` | `461` atoms (`1` draw call) | `257.4 / 4.1 / 95.9 ms` | **`0.7 ms`** | `0.4 ms` | `8.4 ms` |
| `mushaf/kfqpc_v4` p3 (COLR) | `WebGL2 Slug v3` | `1,174` atoms (`1` draw call) | `2846.3 / 4.9 / 71.3 ms` | **`1.5 ms`** | `1.3 ms` | `6.4 ms` |
| `mushaf/madani_1441` p42 | `WebGL2 Slug v3` | `1,110` atoms (`1` draw call) | `1801.4 / 5.1 / 70.5 ms` | **`2.1 ms`** | `1.7 ms` | `9.0 ms` |
| `mushaf/dk_madina_v2` p42 | `Cached2D v3 (HIT)` | `1,351` glyphs (`1,582` atoms) | `625.1 / 6.7 / 59.4 ms` | **`1.5 ms`** | `1.0 ms` | `8.3 ms` |
| `mushaf/madani_1441` p42 | `Cached2D v3 (HIT)` | `1,062` glyphs (`1,110` atoms) | `1632.1 / 7.2 / 49.8 ms` | **`1.8 ms`** | `1.5 ms` | `11.5 ms` |

---

## v4 Measured Sharding, Cold-Load & Unified WebGL2 Ledger (`MIDAD4`: `MAG4` + `atoms.zdict` + `juz30_tiered` + `zstd-wasm`)

Directly measured on disk in `/home/kaizen/Work/Khushu/midad/packs/` after `v4_packer` lossless-guarded compilation using the native Rust `midad_native` accelerator (`185,129,192 B` = **`176.55 MiB` total**, including `333,220` embedded `QVL4` letter hit-boxes in `madani_1441` and offline `search.matx` + `wbw_en.mwbw`):
- **`ayah/` (24 packs)**: **`17.91 MiB`**
- **`mushaf/` (15 editions)**: **`149.22 MiB`**
- **`study/` (incl. `search.matx` + `wbw_en.mwbw`)**: **`5.70 MiB`** (`search.matx = 254.7 KiB` (`260,801 B`) for `6,236` ayahs / `1,651` roots; `wbw_en.mwbw = 409.3 KiB` for `83,665` English word glosses)
- **`scripts/` + `ornaments/`**: **`3.22 MiB` + `0.47 MiB`**

| Edition (604p `MIDAD4`) | `core_masters` + `atoms.zdict` | `juz01.mjuz` | **Cold p1 Payload** (`juz01` + `core` + `zdict`) | **All 30 Juz Total** *(vs v2)* | Final Masters (`JBIG2` rejected + auto-demoted) |
|---|---|---|---|---|---|
| `madani_1441` *(w/ `QVL4`)* | `218.5 KiB` (`2,139`) + `64.0 KiB` | `914.3 KiB` | **`1.17 MiB`** (`1,225,519 B`) | **`28.02 MiB`** *(-18.8% vs v2 `34.52 MB`)* | `87,371` masters (`58,702` JBIG2 rejected, `29` demoted) |
| `kfqpc_v4` *(COLR Tajweed)* | `444.5 KiB` (`7,650`) + `64.0 KiB` | `1,308.7 KiB` *(+`725 KiB` spans)* | **`1.77 MiB`** (`1,860,752 B` core+zdict+juz01) | **`38.13 MiB`** *(-39.4% vs v2 `62.91 MB`)* | `182,968` masters (`172,899` JBIG2 rejected, `110` demoted) |
| `kfqpc_v1` *(PUA Ligatures)* | `261.1 KiB` (`8,000`) + `64.0 KiB` | `1,625.1 KiB` | **`1.90 MiB`** (`1,997,014 B`) | **`51.69 MiB`** *(-36.8% vs v1 `81.75 MB`)* | `555,985` masters (`101,267` JBIG2 rejected, `6,288` demoted) |

*Note on Sacred Integrity (`madani_1441` / `kfqpc_v4` / `kfqpc_v1`):* Compiling directly from lossless `QVP1` and raw HarfBuzz `.TTF`/`.tar.zst` outlines, enforcing `192 px/em` `1.8%` area-bounded 3x3 eroded XOR during clustering, AND auditing all `594,873 + 179,866 + 88,207` glyphs (`<= 0.030%` hard pixel diff & Euler parity, auto-demoting `29`, `110`, and `6,288` borderline glyphs back to exact raw atoms) keeps `kfqpc_v1` larger than `WOFF2` by deliberate zero-compromise preservation of sacred dots and strokes — verified `8/8` passing in `pytest` Gate `G10`.

### v4 Chromium Telemetry (`benchmarks.json`, `@bokuweb/zstd-wasm` + Unified WebGL2 SDF+Slug + `uCamera`)

| Surface | Mode / Shader | Cold Decode (v3 → **v4**) | Layout / Paint | 60f Median / p99 |
|---|---|---|---|---|
| `madani_1441` p1 (`QVP1` + `QVL4`) | `Cached2D v3` / `WebGL2 v4` (`288` atoms, `5` SDF) | `—` → **`102.0 ms`** / **`118.4 ms`** | `7.7 / 52.1 ms` | `—` |
| `madani_1441` p42 | `Cached2D v3` / `WebGL2 Slug v4` (`1,110` atoms, `4` SDF) | `1,632.1–1,801.4 ms` → **`87.9–117.4 ms`** (**~16× faster**) | `9.8 / 116.9 ms` | **`5.3 ms` / `13.6 ms`** *(2D HIT: `2.6 ms`)* |
| `kfqpc_v4` p3 (`COLR` Tajweed) | `WebGL2 Slug v4` (`1,174` atoms, `4` SDF) | `2,846.3 ms` → **`243.5 ms`** (**11.7× faster**) | `6.3 / 107.7 ms` | **`1.9 ms` / `8.5 ms`** |
| `kfqpc_v4` p3 **Pinch/Scroll `uCamera` Zoom** | Unified WebGL2 Uniform (`renderCameraOnly`) | `224.8 ms` initial | `6.1 / 98.6 ms` | **`0.0 ms` / `0.1 ms`** |
| `kfqpc_v1` p1 | `Cached2D v3` / `WebGL2 Slug v4` (`281` atoms, `4` SDF) | `4,840 ms` *(v3)* → **`150.6–154.3 ms`** (**~32× faster**) | `2.8 / 51.9 ms` | `—` |
| `ayah/dk_madina_v2` (1:1–7) | `WebGL2 Slug v4` (`461` atoms) | `257.4 ms` → `267.3 ms` | `4.1 / 87.6 ms` | **`0.8 ms` / `6.3 ms`** |
| `MATX` Search + `MWBW` + `Hifz` Mask (`35`/`36`) | `WebGL2 Slug v4` (`1,110` / `356` atoms) | `85.6 ms` (`35`) | `10.5 / 124.6 ms` | Instant offline word + root highlight & Hifz heatmap |

---

## v5 Measured Production Ledger (`MIDAD5`: `MAG5` Split-Stream + `MBLK5` 4-Page Shards + `Brotli-11` + `midad-rt.wasm`)

Directly measured on disk in `/home/kaizen/Work/Khushu/midad/packs/` after `v5_packer.py` sharding across all **15 Mushaf editions**, offline **Study packs**, and **`midad-rt` WASM/native binaries**:

- **Offline Study Sidecars (`study/`):**
  - `morphology.mmor`: **`480,426 B`** (`77,429` Quranic words: POS, root, lemma, morph flags)
  - `tafsir_muyassar_ar.mtrf`: **`407,585 B`** (`5,278` refs)
  - `tafsir_ibn_kathir_en.mtrf`: **`1,930,745 B`** (`1,895` refs)
  - `wbw_{en,ur,id,bn,tr}.mwbw`: **`419,173 B`** (en), **`317,649 B`** (ur), **`260,816 B`** (id), **`378,831 B`** (bn), **`282,426 B`** (tr)
  - `search.matx`: **`260,801 B`**; `study.mrm1`: **`648,348 B`**
- **Ornament & Native Runtime Binaries:**
  - `chrome.qvo2` (with KFGQPC `042.qvp` Rub medallion, 4-corner finials, Page 1–2 crown): **`306,767 B`** (`117` items)
  - `midad_rt.wasm`: **`266,511 B`**; `libmidad_rt.so`: **`572,104 B`**

| Edition (`MBLK5` 4-Page Shards) | Blocks | `core_masters_v5` | **`b001.mblk` Cold Shard** *(vs v4 cold)* | **Total v5 Pack** *(w/ spans)* |
|---|---|---|---|---|
| `dk_madina_v2` (604p `SCLX`) | `151` | `0 B` | **`160,834 B`** *(was `3.93 MiB`)* | `29.44 MiB` (`28.91 MiB` blocks) |
| `uthmani_hafs` / `uthmani_hafs_v18` (604p) | `151` | `0 B` | **`46,645 B` / `47,747 B`** *(was `~1.5 MiB`)* | `9.20 / 9.23 MiB` |
| `indopak_15_nastaleeq` (610p) | `153` | `0 B` | **`38,941 B`** | `7.92 MiB` |
| `indopak_13_dk` (847p) | `212` | `0 B` | **`40,742 B`** *(was `1.10 MiB`)* | `11.51 MiB` |
| `indopak_15_dk` (610p) / `16_dk` (548p) | `153 / 137` | `0 B` | **`45,019 B` / `47,009 B`** | `8.85 / 8.58 MiB` |
| `madinah_{warsh,qaloon,shuba,douri}` (604p) | `151` | `0 B` | **`51,684–65,292 B`** *(was `~1.5–1.7 MiB`)* | `11.10–13.73 MiB` |
| `dk_old_madina` (604p) | `151` | `0 B` | **`45,361 B`** *(was `1.0 MiB`)* | `9.96 MiB` |
| `madani_1441` (604p `QVP1`+`QVL4`) | `151` | `207,712 B` | **`124,272 B`** *(p1 payload `332 KB` vs `1.17 MiB`)* | **`25.55 MiB`** *(down from `28.02 MiB` v4, `-8.8%`)* |
| `kfqpc_v4` (604p `COLR` Tajweed) | `151` | `391,528 B` | **`176,892 B`** *(was `1.77 MiB`)* | **`32.98 MiB`** (`32.27 MiB` geom; down from `38.13 MiB` v4, `-13.5%`) |
| `kfqpc_v1` (604p PUA Ligatures) | `151` | `225,807 B` | **`190,830 B`** *(p1 payload `417 KB` vs `1.90 MiB`)* | **`45.69 MiB`** *(down from `51.69 MiB` v4, `-11.6%`)* |

*Note on Class B self-contained `MBLK5` totals vs v3 whole-pack size:* Sharding every `4` pages of Class B packs (`dk_madina_v2`, `uthmani_hafs_v18`, etc.) into independent self-contained `.mblk` blocks intentionally duplicates per-block shared local `runs`/`glyphs` across 151 blocks (`~7.9–29.4 MiB` total vs `2.3–4.7 MiB` monolithic v3) in exchange for **`14–56 ms` instant cold-boot streaming** (`39–161 KB` Page 1 fetch vs loading `1.5–3.9 MiB` upfront) and zero-stall on-demand page paging on mobile.

### v5 Chromium Telemetry (`benchmarks.json`, `MBLK5` + `midad-rt.wasm` + `WebGL2 Slug v5`)

| Surface | Backend | Cold Decode (v4 → **v5**) | Layout / Paint | 60f Median / p99 | Heap (Session) |
|---|---|---|---|---|---|
| `dk_madina_v2` p1 | `Cached2D v3 (Build)` | `863.9 ms` *(v4)* → **`56.1 ms`** (`15.4×`) | `12.8 / 29.3 ms` | — | `22.6 MB` |
| `dk_madina_v2` p42 | `Cached2D v3 (Build)` | `~625 ms` → **`59.5 ms`** | `7.9 / 66.3 ms` | **`1.9 / 5.9 ms`** | `44.2 MB` |
| `dk_madina_v2` Adaptive (`38_v5`) | `WebGL2 Slug v5` (`1,582` atoms) | `701.4 ms` → **`42.9 ms`** (`16.3×`) | `9.1 / 175.3 ms` | — | `84.8 MB` |
| `uthmani_hafs_v18` p42 / Amoled p1 | `Cached2D` / `WebGL2 Slug v5` | `483.3 ms` → **`32.7 ms` / `15.9 ms`** | `3.5–9.9 / 43.6–54.8 ms` | — | `108.4 / 126.7 MB` |
| `indopak_13_dk` (847p) / `kfgqpc_warsh` p1 | `Cached2D v3 (Build)` | **`14.1 ms` / `13.9 ms`** | `3.1–5.0 / 16.1–29.7 ms` | — | — |
| `madani_1441` p1 (`QVP1`+`QVL4`) | `WebGL2 Slug v5` (`288` atoms) | `118.4 ms` → **`49.0 ms`** (`Cached2D`: **`39.2 ms`**) | `2.5 / 42.8 ms` | — | `40.2 MB` |
| `madani_1441` p1+p2 Spread (`39_v5`) | `WebGL2 Slug v5` (`675` atoms) | **`37.4 ms`** *(spread merged tables)* | `4.7 / 62.6 ms` | — | `58.4 MB` |
| `madani_1441` p42 | `WebGL2 Slug v5` (`1,110` atoms) | `117.4 ms` → **`44.1 ms`** | `5.7 / 63.5 ms` | **`2.1 / 5.1 ms`** | — |
| `kfqpc_v1` p1 | `WebGL2 Slug v5` (`281` atoms) | `150.6 ms` → **`55.2 ms`** | `2.7 / 43.0 ms` | — | `51.3 MB` |
| `kfqpc_v4` p3 (`COLR` Tajweed) | `WebGL2 Slug v5` (`1,174` atoms) | `243.5 ms` → **`145.1 ms`** | `4.2 / 83.0 ms` | **`1.6 / 5.3 ms`** | — |
| `kfqpc_v4` p3 `uCamera` Zoom | Unified WebGL2 Uniform | — | — | **`0.0 / 0.1 ms`** | — |
| Cached Tap Word Study (`42_v5`) | `WebGL2 Slug v5` (`288` atoms) | **`4.8 ms`** | `3.3 / 2.1 ms` | — | — |

---

## Architecture & Benchmark Positioning vs External Engines

| Engine / Family | Rendering Pipeline | Pack / Font Footprint | Cold Page-1 Latency | Key Advantages & Tradeoffs |
|---|---|---|---|---|
| **MIDAD v4 (`MIDAD4`)** | KMP (`JVM` + `JS`) zero-GC `MidadAtomBank` + Unified WebGL2 SDF+Slug + `uCamera` zoom | Class B Ayah: **`213.6 KB–1.68 MiB`**; 604p `uthmani_hafs_v18`: **`2.35 MiB`**; `madani_1441` (`+QVL4`): **`28.02 MiB`**; `kfqpc_v4`: **`38.13 MiB`**; `kfqpc_v1`: **`51.69 MiB`** *(down from `90.9 MiB` raw QVP+QVL; `1.17–1.90 MiB` p1 shards)* | **`85.6–243.5 ms`** (`zstd-wasm` + Juz shard; **`0.0 ms`** zoom frames) | Cross-platform vector geometry across `24` styles & `5` Riwayat, diagonal/vertical cut-ligature Tajweed, `333,220` `QVL4` sub-letter hit-boxes, offline `254.7 KiB` `MATX` search + `409.3 KiB` `MWBW` WBW gloss, Hifz heatmap, lossless-guarded `192 px/em` anti-JBIG2 verification (`0.8–5.3 ms` steady frame times, `8/8` `G1`–`G10` gates). `kfqpc_v1` stays larger than `WOFF2` because anti-JBIG2 & whole-glyph XOR parity intentionally preserve `555,985` lossless masters. |
| **`quran.ws` (`QVP1`/`QVL1`)** | Pre-vectorized fixed-page strokes + DOM/Canvas | `90.89 MiB` raw `604` `.qvp` + `.qvl` (`full_pages`) | Per-page `< 50 ms` HTTP fetch | Fast single-page load, exact calligraphy & letter hit-boxes, but locked to one fixed Madani layout without multi-style/multi-Riwayah vector shaping or GPU Slug curves. |
| **`quran.com` (`QCF v1/v2/v4`)** | 604 per-page `WOFF2` PUA fonts + browser HarfBuzz/Skia text shaping | Smaller whole-edition `WOFF2` (`~10–15 MB` v1 reported) via native CFF subroutines | Per-page font `< 50 ms` | Smaller total static font bytes for QCF PUA than lossless `MAG4` `kfqpc_v1`, but depends on OS/browser font rasterizers and lacks cross-engine stroke splitting, offline `MATX`/`MWBW` packs, or unified GPU zoom shaders. |
| **`DigitalKhatt`** | TypeScript HarfBuzz/WASM shaper + Canvas2D variable `SCLX` fonts | Full `.otf`/WASM payloads at runtime | Fast web shaper startup | Best open-source web dynamic justification (`SCLX`), which MIDAD matches cleanly in compiled Class B `dk_madina_v2` (`2.14 MiB` layout+glyphs) without bundling a runtime HarfBuzz WASM shaper. |
| **`QuranApp-Atlas` / `mprea` / OpenType Apps** | Raw `.ttf`/`.otf` fonts + HarfBuzz/Android `Canvas.drawText` | Uncompressed font bundles + runtime shaping overhead | Fast native text, slower rich layout | Simple Android integration, but lacks geometric cut-ligature Tajweed splits, cross-Juz vector artwork shards, and resolution-independent GPU bezier shaders. |
