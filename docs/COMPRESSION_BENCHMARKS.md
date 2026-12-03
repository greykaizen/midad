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
