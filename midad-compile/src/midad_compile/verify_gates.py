"""Automated correctness & quality verification gates (G1..G5) for compiled MIDAD packs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import freetype
import numpy as np

from .codec_reader import (
    decode_mag_any,
    decode_map_any,
    decode_mar_any,
    decode_mas1,
    decode_mat1,
    decode_mrm1,
    decode_qvo2,
)
from .compile_pack import ALL_AYAH_FONTS
from .font_catalog import ASSETS_DIR, FONTS_BY_ID, REPO_ROOT
from .ligature_cutter import extract_topological_invariants
from .v2_packer import measure_hausdorff_upm

PACKS_DIR = REPO_ROOT / "packs"


def flatten_commands(cmds: list[tuple], scale: float) -> list[np.ndarray]:
    polys: list[np.ndarray] = []
    cur: tuple[float, float] | None = None
    start: tuple[float, float] | None = None
    seg: list[tuple[float, float]] = []

    for cmd in cmds:
        op = cmd[0]
        if op == "M":
            if len(seg) >= 2:
                polys.append(np.array(seg, dtype=np.float64))
            cur = (cmd[1] * scale, cmd[2] * scale)
            start = cur
            seg = [cur]
        elif op == "L":
            cur = (cmd[1] * scale, cmd[2] * scale)
            seg.append(cur)
        elif op == "Q":
            assert cur is not None
            p0 = cur
            p1 = (cmd[1] * scale, cmd[2] * scale)
            p2 = (cmd[3] * scale, cmd[4] * scale)
            for t in np.linspace(0.0, 1.0, 17)[1:]:
                u = 1.0 - t
                seg.append((
                    u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                    u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
                ))
            cur = p2
        elif op == "C":
            assert cur is not None
            p0 = cur
            p1 = (cmd[1] * scale, cmd[2] * scale)
            p2 = (cmd[3] * scale, cmd[4] * scale)
            p3 = (cmd[5] * scale, cmd[6] * scale)
            for t in np.linspace(0.0, 1.0, 25)[1:]:
                u = 1.0 - t
                seg.append((
                    u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
                ))
            cur = p3
        elif op == "Z":
            if start is not None and len(seg) >= 2:
                if seg[-1] != start:
                    seg.append(start)
                polys.append(np.array(seg, dtype=np.float64))
            seg = []

    if len(seg) >= 2:
        if start is not None and seg[-1] != start:
            seg.append(start)
        polys.append(np.array(seg, dtype=np.float64))
    return polys


def rasterize_nonzero_winding(
    cmds_list: list[list[tuple]],
    scale: float,
    width: int,
    height: int,
    origin_x: float,
    origin_y_down: float,
) -> np.ndarray:
    xs = np.arange(width, dtype=np.float64) + origin_x + 0.5
    ys = np.arange(height, dtype=np.float64) + origin_y_down + 0.5
    union_mask = np.zeros((height, width), dtype=bool)
    for cmds in cmds_list:
        polys = flatten_commands(cmds, scale)
        winding = np.zeros((height, width), dtype=np.int32)
        for poly in polys:
            x0, y0 = poly[:-1, 0], poly[:-1, 1]
            x1, y1 = poly[1:, 0], poly[1:, 1]
            for yi, y in enumerate(ys):
                up = (y0 <= y) & (y1 > y)
                dn = (y1 <= y) & (y0 > y)
                mask = up | dn
                if not np.any(mask):
                    continue
                x_int = x0[mask] + (y - y0[mask]) * (x1[mask] - x0[mask]) / (y1[mask] - y0[mask])
                signs = np.where(up[mask], 1, -1)
                for xi, sgn in zip(x_int, signs):
                    winding[yi, xs > xi] += sgn
        union_mask |= (winding != 0)
    return union_mask


def _core_pixel_diff_pct(ref_mask: np.ndarray, test_mask: np.ndarray) -> float:
    h, w = ref_mask.shape
    pad = np.pad(ref_mask, 1)
    dil = (
        pad[:-2, :-2] | pad[:-2, 1:-1] | pad[:-2, 2:]
        | pad[1:-1, :-2] | pad[1:-1, 1:-1] | pad[1:-1, 2:]
        | pad[2:, :-2] | pad[2:, 1:-1] | pad[2:, 2:]
    )
    ero = (
        pad[:-2, :-2] & pad[:-2, 1:-1] & pad[:-2, 2:]
        & pad[1:-1, :-2] & pad[1:-1, 1:-1] & pad[1:-1, 2:]
        & pad[2:, :-2] & pad[2:, 1:-1] & pad[2:, 2:]
    )
    hard_err = int(np.sum((~dil & test_mask) | (ero & ~test_mask)))
    return 100.0 * hard_err / max(1, h * w)


def _iter_mushaf_pages(
    mdir: Path,
    *,
    mar_data: dict | None = None,
    page_nums: set[int] | None = None,
    eager_reconstruct: bool = True,
):
    """Yield (page_no, page_dict, page_mag) across either v2 pages/ or v3 juz30 MJUZ archives."""
    juz_dir = mdir / "juz"
    zdict_file = mdir / "atoms.zdict"
    dict_bytes = zdict_file.read_bytes() if zdict_file.exists() else None
    core_file = mdir / "core_masters.midad"
    master_file = mdir / "master_atoms.midad"
    shared_atoms = None
    if core_file.exists():
        shared_atoms = decode_mag_any(core_file.read_bytes(), dict_bytes=dict_bytes, eager_reconstruct=False).atoms
    elif master_file.exists():
        shared_atoms = decode_mag_any(master_file.read_bytes(), dict_bytes=dict_bytes, eager_reconstruct=False).atoms
    shared_mag = None
    if (mdir / "glyphs.midad").exists():
        shared_mag = decode_mag_any(
            (mdir / "glyphs.midad").read_bytes(),
            shared_atoms=shared_atoms,
            eager_reconstruct=eager_reconstruct,
        )

    if juz_dir.exists() and any(juz_dir.glob("juz*.mjuz")):
        from .v3_codec import decode_mjuz
        from .v4_codec import decode_mag4, decode_mjuz_v4

        entries: list[tuple[int, bytes, bytes, list | None, bytes | None]] = []
        for jf in sorted(juz_dir.glob("juz*.mjuz")):
            jb = jf.read_bytes()
            if jb[4:6] == b"\x04\x00":
                dec = decode_mjuz_v4(jb, dict_bytes=dict_bytes)
                for pno, (mp_b, mg_b, qvl_b) in dec.pages.items():
                    if page_nums is None or pno in page_nums:
                        entries.append((pno, mp_b, mg_b, dec.local_atoms, qvl_b))
            else:
                for pno, (mp_b, mg_b) in decode_mjuz(jb).items():
                    if page_nums is None or pno in page_nums:
                        entries.append((pno, mp_b, mg_b, None, None))
        entries.sort(key=lambda x: x[0])
        for pno, mp_b, mg_b, local_atoms, _qvl_b in entries:
            pg = decode_map_any(mp_b, mar_data=mar_data)
            if mg_b[:4] == b"MAG4":
                mg = decode_mag4(
                    mg_b,
                    shared_atoms=shared_atoms,
                    local_bank_atoms=local_atoms,
                    dict_bytes=dict_bytes,
                    eager_reconstruct=eager_reconstruct,
                )
            elif mg_b:
                mg = decode_mag_any(mg_b, shared_atoms=shared_atoms, eager_reconstruct=eager_reconstruct)
            else:
                mg = shared_mag
            assert mg is not None, f"Missing page glyph pack for {mdir.name} p{pno}"
            yield pno, pg, mg
        return

    pages_dir = mdir / "pages"
    is_paged = (pages_dir / "p001.glyphs.midad").exists()
    for pf in sorted(pages_dir.glob("p*.mpage")):
        pno = int(pf.stem[1:])
        if page_nums is not None and pno not in page_nums:
            continue
        pg = decode_map_any(pf.read_bytes(), mar_data=mar_data)
        mg = (
            decode_mag_any((pages_dir / f"{pf.stem}.glyphs.midad").read_bytes(), shared_atoms=shared_atoms, eager_reconstruct=eager_reconstruct)
            if is_paged
            else shared_mag
        )
        assert mg is not None
        yield pno, pg, mg


def verify_gate_g1() -> dict:
    """Gate G1: Exact canonical SHA-256 and 6,236-ayah text equality."""
    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    script_sha = dict(db.execute("SELECT script_code, text_sha256 FROM scripts").fetchall())
    words_by_script_ayah: dict[tuple[str, int, int], list[str]] = {}
    for sc, s_no, a_no, txt in db.execute(
        "SELECT script_code, surah_no, ayah_no, text FROM words ORDER BY script_code, ayah_id, word_index"
    ):
        words_by_script_ayah.setdefault((sc, s_no, a_no), []).append(txt)
    db.close()

    results = {}
    ayah_count_by_script: dict[str, int] = {}
    for (sc, _s, _a) in words_by_script_ayah:
        ayah_count_by_script[sc] = ayah_count_by_script.get(sc, 0) + 1

    for fid in ALL_AYAH_FONTS:
        pdir = PACKS_DIR / "ayah" / fid
        mar = decode_mar_any((pdir / "runs.midad").read_bytes())
        mas = decode_mas1((pdir / "spans.midad").read_bytes())
        meta = json.loads((pdir / "meta.json").read_text())
        sc = mar["scriptCode"]
        expected_sha = script_sha[sc]
        expected_ayahs = ayah_count_by_script[sc]
        assert mar["textSha256"] == expected_sha, f"G1 SHA mismatch in MAR for {fid}"
        assert mas["textSha256"] == expected_sha, f"G1 SHA mismatch in MAS1 for {fid}"
        assert meta["textSha256"] == expected_sha, f"G1 SHA mismatch in meta.json for {fid}"
        assert len(mar["ayahs"]) == expected_ayahs, f"G1 ayah count {len(mar['ayahs'])} != {expected_ayahs} for {fid}"

        uwords = mar["uniqueWords"]
        word_total = 0
        # Verify zero non-control / non-spacer character clusters produce invisible/empty ink
        import unicodedata
        mag = decode_mag_any((pdir / "glyphs.midad").read_bytes())
        for uw in uwords:
            steps = uw["steps"]
            non_empty_clusters = {
                (st["char_start"], st["char_end"])
                for st in steps
                if len(mag.glyphs[st["glyph_idx"]].commands) > 0
            }
            for st in steps:
                if len(mag.glyphs[st["glyph_idx"]].commands) == 0:
                    if (st["char_start"], st["char_end"]) in non_empty_clusters:
                        continue
                    sl = uw["text"][st["char_start"] : st["char_end"]]
                    assert all(unicodedata.category(ch) in ("Cf", "Zs") for ch in sl), (
                        f"G1 empty glyph with non-control text in {fid}: {uw['text']!r} slice={sl!r}"
                    )

        for ar in mar["ayahs"]:
            s, a = ar["surah"], ar["ayah"]
            reconstructed = [uwords[tok[0]]["text"] for tok in ar["tokens"]]
            canonical = words_by_script_ayah[(sc, s, a)]
            assert reconstructed == canonical, f"G1 word mismatch in {fid} at {s}:{a}"
            word_total += len(reconstructed)
        results[fid] = {"script": sc, "ayahs": len(mar["ayahs"]), "expectedAyahs": expected_ayahs, "words": word_total}

    for cid in ("kfqpc_v1", "kfqpc_v4"):
        mdir = PACKS_DIR / "mushaf" / cid
        pdir = PACKS_DIR / "ayah" / cid
        if not (mdir / "page_index.json").exists():
            continue
        meta = json.loads((pdir / "meta.json").read_text())
        assert meta["textSha256"] == script_sha["uthmani"], f"G1 SHA mismatch in meta.json for {cid}"
        reconstructed_ayahs: dict[tuple[int, int], list[str]] = {}
        for _pno, pg, pg_mag in _iter_mushaf_pages(mdir, eager_reconstruct=False):
            for w in pg["words"]:
                reconstructed_ayahs.setdefault((w["surah_no"], w["ayah_no"]), []).append(w["text"])
                for gi in range(w["first_glyph_idx"], w["first_glyph_idx"] + w["glyph_count"]):
                    assert 0 <= pg["glyphs"][gi]["glyph_idx"] < len(pg_mag.glyphs)
        assert len(reconstructed_ayahs) == 6236, f"G1 ayah count != 6236 for {cid}"
        word_total = 0
        for (s, a), toks in sorted(reconstructed_ayahs.items()):
            assert toks == words_by_script_ayah[("uthmani", s, a)], f"G1 word mismatch in {cid} at {s}:{a}"
            word_total += len(toks)
        results[cid] = {"script": "uthmani", "ayahs": len(reconstructed_ayahs), "expectedAyahs": 6236, "words": word_total}
    return results


def verify_gate_g2() -> dict:
    """Gate G2: Mushaf layout integrity, valid glyph indices, RTL order, ornaments + QVO2 chrome pack."""
    orn_dir = PACKS_DIR / "ornaments"
    orn_mag = decode_mag_any((orn_dir / "glyphs.midad").read_bytes())
    orn_idx = json.loads((orn_dir / "index.json").read_text())
    assert orn_idx["bismillahGlyphIdx"] is not None
    assert orn_idx["titleFrameGlyphIdx"] is not None
    assert len(orn_idx["surahGlyphs"]) == 114, "Expected 114 surah icons in ornaments pack"
    assert len(orn_idx["juzGlyphs"]) == 30, "Expected 30 juz icons in ornaments pack"
    assert orn_mag.glyphs[orn_idx["bismillahGlyphIdx"]].commands
    if (orn_dir / "chrome.qvo2").exists():
        q2 = decode_qvo2((orn_dir / "chrome.qvo2").read_bytes())
        assert sum(1 for it in q2["items"] if it["kind"] == 1) == 114

    mushaf_results = {}
    for mdir in sorted((PACKS_DIR / "mushaf").iterdir()):
        if not mdir.is_dir():
            continue
        eid = mdir.name
        runs_file = mdir / "runs.midad"
        mushaf_mar = decode_mar_any(runs_file.read_bytes()) if runs_file.exists() else None
        meta = json.loads((mdir / "meta.json").read_text())
        is_paged = (mdir / "pages" / "p001.glyphs.midad").exists() or (mdir / "juz").exists()
        pages_seen = 0
        total_words = 0
        total_glyphs = 0
        shared_counted = False
        for pno, pg, mag in _iter_mushaf_pages(mdir, mar_data=mushaf_mar, eager_reconstruct=False):
            pages_seen += 1
            if is_paged:
                total_glyphs += len(mag.glyphs)
            elif not shared_counted:
                total_glyphs = len(mag.glyphs)
                shared_counted = True
            assert pg["pageWidth"] > 0 and pg["pageHeight"] > 0
            assert pg["lines"], f"Empty lines in {eid}/p{pno:03d}"
            for gl in pg["glyphs"]:
                assert 0 <= gl["glyph_idx"] < len(mag.glyphs), f"Invalid glyphIdx in {eid}/p{pno:03d}"
            # Verify line word slices & RTL progression for multi-word ayah lines
            covered = 0
            for ln in pg["lines"]:
                fw, wc = ln["first_word_idx"], ln["word_count"]
                assert fw == covered, f"Non-contiguous line words in {eid}/p{pno:03d}"
                covered += wc
                if ln["line_type"] == 0 and wc >= 2 and eid != "madani_1441":
                    ws = pg["words"][fw : fw + wc]
                    for i in range(len(ws) - 1):
                        assert ws[i]["x"] >= ws[i + 1]["x"] - 1e-2, (
                            f"Non-RTL order in {eid}/p{pno:03d} line {ln['line_number']}"
                        )
            assert covered == len(pg["words"]), f"Uncovered words in {eid}/p{pno:03d}"
            total_words += len(pg["words"])
        assert pages_seen == meta["pageCount"], f"G2 pageCount mismatch for {eid}: {pages_seen} != {meta['pageCount']}"
        mushaf_results[eid] = {"pages": pages_seen, "words": total_words, "glyphs": total_glyphs}
    return mushaf_results


def verify_gate_g3(samples_per_font: int = 8) -> dict:
    """Gate G3: FreeType vs MIDAD outline raster equivalence (core_err <= 0.05%)."""
    results = {}
    px_upem = 256
    for fid in ALL_AYAH_FONTS:
        spec = FONTS_BY_ID[fid]
        mag = decode_mag_any((PACKS_DIR / "ayah" / fid / "glyphs.midad").read_bytes())
        ft_face = freetype.Face(str(spec.resolved_path()))
        ft_face.set_pixel_sizes(0, px_upem)
        scale = px_upem / mag.units_per_em

        candidates = sorted(
            [g for g in mag.glyphs if g.variant_tag == 100 and 0 < g.native_gid < 900000 and len(g.commands) > 6],
            key=lambda g: len(g.commands),
            reverse=True,
        )[:samples_per_font]
        max_err = 0.0
        notdefs = [g for g in mag.glyphs if g.native_gid == 0 and len(g.commands) > 0]
        assert not notdefs, f"G3 .notdef glyph (gid=0) shaped in {fid}: {len(notdefs)}"
        for g in candidates:
            ft_face.load_glyph(
                g.native_gid,
                freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_NO_BITMAP,
            )
            bm = ft_face.glyph.bitmap
            if bm.width == 0 or bm.rows == 0:
                continue
            ft_mask = np.array(bm.buffer, dtype=np.uint8).reshape(bm.rows, bm.width) >= 128
            m_mask = rasterize_nonzero_winding(
                [g.commands],
                scale,
                bm.width,
                bm.rows,
                float(ft_face.glyph.bitmap_left),
                float(-ft_face.glyph.bitmap_top),
            )
            err = _core_pixel_diff_pct(ft_mask, m_mask)
            max_err = max(max_err, err)
            assert err <= 0.05, f"G3 raster diff {err:.4f}% > 0.05% for {fid} gid={g.native_gid}"
        results[fid] = {"checked": len(candidates), "maxCoreErrPct": round(max_err, 5)}

    # Also spot-check Class C kfqpc_v1 page 1 & page 42 glyphs
    kfq_dir = PACKS_DIR / "mushaf" / "kfqpc_v1"
    if kfq_dir.exists():
        max_k_err = 0.0
        checked_k = 0
        for pno, _pg, kmag in _iter_mushaf_pages(kfq_dir, page_nums={1, 42}, eager_reconstruct=True):
            ttf_path = FONTS_BY_ID["kfqpc_v1"].resolved_path() / f"qpc_page_{pno}.TTF"
            ft_face = freetype.Face(str(ttf_path))
            ft_face.set_pixel_sizes(0, px_upem)
            for g in kmag.glyphs:
                gpno = g.native_gid >> 16
                gid = g.native_gid & 0xFFFF
                if gpno != pno or g.variant_tag != 100 or len(g.commands) < 10:
                    continue
                ft_face.load_glyph(
                    gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_NO_BITMAP
                )
                bm = ft_face.glyph.bitmap
                if bm.width == 0 or bm.rows == 0:
                    continue
                ft_mask = np.array(bm.buffer, dtype=np.uint8).reshape(bm.rows, bm.width) >= 128
                m_mask = rasterize_nonzero_winding(
                    [g.commands],
                    px_upem / kmag.units_per_em,
                    bm.width,
                    bm.rows,
                    float(ft_face.glyph.bitmap_left),
                    float(-ft_face.glyph.bitmap_top),
                )
                err = _core_pixel_diff_pct(ft_mask, m_mask)
                max_k_err = max(max_k_err, err)
                assert err <= 0.05, f"G3 kfqpc_v1 raster diff {err:.4f}% > 0.05% p{pno} gid={gid}"
                checked_k += 1
                if checked_k >= 6:
                    break
            if checked_k >= 6:
                break
        results["kfqpc_v1"] = {"checked": checked_k, "maxCoreErrPct": round(max_k_err, 5)}

    return results


def verify_gate_g4(samples_per_font: int = 12) -> dict:
    """Gate G4: Cut-ligature union vs uncut outline raster diff <= 0.05% + tilted RTL slot ordering."""
    import math
    results = {}
    for fid in ("uthmani_hafs", "uthmani_hafs_v18", "indopak_nastaleeq", "scheherazade_clean"):
        spec = FONTS_BY_ID[fid]
        tilt = 35.0 if spec.tradition == "indopak" else 0.0
        nx, ny = math.cos(math.radians(tilt)), -math.sin(math.radians(tilt))
        mag = decode_mag_any((PACKS_DIR / "ayah" / fid / "glyphs.midad").read_bytes())
        assert mag.cut_ligatures, f"Expected cut ligatures for {fid}"
        px_upem = 220
        scale = px_upem / mag.units_per_em
        max_err = 0.0
        min_retention = 1.0
        for g_idx, pieces in mag.cut_ligatures[:samples_per_font]:
            assert len(pieces) >= 2
            projs = [nx * 0.5 * (bb[0] + bb[2]) + ny * 0.5 * (bb[1] + bb[3]) for bb, _cmds in pieces]
            for i in range(len(projs) - 1):
                assert projs[i] >= projs[i + 1] - 1e-2, (
                    f"G4 pieces not RTL-ordered in {fid} g_idx={g_idx} (tilt={tilt}): {projs}"
                )
            base_g = mag.glyphs[g_idx]
            x0, y0, x1, y1 = base_g.bbox
            w = max(8, int(np.ceil((x1 - x0) * scale)) + 4)
            h = max(8, int(np.ceil((y1 - y0) * scale)) + 4)
            ox = x0 * scale - 2.0
            oy = y0 * scale - 2.0
            ref = rasterize_nonzero_winding([base_g.commands], scale, w, h, ox, oy)
            cut_union = rasterize_nonzero_winding([cmds for _bb, cmds in pieces], scale, w, h, ox, oy)
            err = _core_pixel_diff_pct(ref, cut_union)
            ref_area = max(1, int(np.sum(ref)))
            retention = float(np.sum(cut_union & ref)) / ref_area
            max_err = max(max_err, err)
            min_retention = min(min_retention, retention)
            assert err <= 0.05, f"G4 cut-union mismatch {err:.4f}% in {fid} g_idx={g_idx}"
            assert retention >= 0.985, f"G4 cut-union ink loss retention={retention:.4f} in {fid}"
        results[fid] = {
            "totalCuts": len(mag.cut_ligatures),
            "checked": min(samples_per_font, len(mag.cut_ligatures)),
            "maxCoreErrPct": round(max_err, 5),
            "minInkRetention": round(min_retention, 4),
        }
    return results


def verify_gate_g5() -> dict:
    """Gate G5: Character-pinned Tajweed span bounds & mprea oracle checks."""
    results = {}
    for fid in ALL_AYAH_FONTS:
        spec = FONTS_BY_ID[fid]
        if not spec.supports_tajweed:
            continue
        pdir = PACKS_DIR / "ayah" / fid
        mar = decode_mar_any((pdir / "runs.midad").read_bytes())
        mas = decode_mas1((pdir / "spans.midad").read_bytes())
        groups = mas["groups"]
        if not groups and fid == "amiri_quran_colored":
            results[fid] = {"wordGroups": 0, "totalSpans": 0, "colr": True}
            continue
        assert len(groups) > 45000, f"G5 too few Tajweed groups in {fid}: {len(groups)}"

        # Build fast ayah->tokens map for bounds check
        words_text: dict[tuple[int, int, int], str] = {}
        uwords = mar["uniqueWords"]
        for ar in mar["ayahs"]:
            s, a = ar["surah"], ar["ayah"]
            for wp, tok in enumerate(ar["tokens"], start=1):
                words_text[(s, a, wp)] = uwords[tok[0]]["text"]

        span_count = 0
        for (s, a, wp), sp_list in groups.items():
            txt = words_text.get((s, a, wp))
            assert txt is not None, f"G5 Tajweed key missing in runs: {fid} {s}:{a}:{wp}"
            n = len(txt)
            for cs, ce, rid in sp_list:
                assert 0 <= cs < ce <= n, f"G5 out-of-bounds span ({cs},{ce}) len={n} in {fid} {s}:{a}:{wp}"
                assert 1 <= rid <= 10, f"G5 invalid rule_id={rid} in {fid}"
                span_count += 1

        # Spot-check canonical mprea verses: 1:1 (words 2,3,4), 2:255, 112:1..4
        assert groups.get((1, 1, 3)), f"G5 missing 1:1:3 in {fid}"
        assert any(rid == 9 for _, _, rid in groups[(1, 1, 3)]), f"G5 missing Laam Shamsiyah on 1:1:3"
        assert any(rid in (1, 2, 4, 6, 7) for k in groups if k[0] == 112 for _, _, rid in groups[k])
        results[fid] = {"wordGroups": len(groups), "totalSpans": span_count}
    return results


def verify_gate_g6() -> dict:
    """Gate G6: Verify zero overhanging Waqf/Ruku/glyph ink collisions on Class B & Class C V4 layer spans."""
    results = {}
    for eid in (
        "indopak_15_nastaleeq",
        "indopak_15_dk",
        "indopak_16_dk",
        "dk_old_madina",
        "dk_madina_v2",
        "uthmani_hafs",
        "uthmani_hafs_v18",
    ):
        mdir = PACKS_DIR / "mushaf" / eid
        if not mdir.exists():
            continue
        runs_file = mdir / "runs.midad"
        mushaf_mar = decode_mar_any(runs_file.read_bytes()) if runs_file.exists() else None
        checked_pairs = 0
        min_gap_fu = float("inf")
        for pno, pg, _mag in _iter_mushaf_pages(mdir, mar_data=mushaf_mar, page_nums={1, 2, 3, 4, 42, 604}, eager_reconstruct=False):
            for ln in pg["lines"]:
                if ln["line_type"] != 0 or ln["word_count"] < 2:
                    continue
                fw = ln["first_word_idx"]
                ws = pg["words"][fw : fw + ln["word_count"]]
                for i in range(len(ws) - 1):
                    # Right-hand word ws[i] ink left edge >= left-hand word ws[i+1] ink right edge
                    gap = ws[i]["bbox"][0] - ws[i + 1]["bbox"][2]
                    checked_pairs += 1
                    min_gap_fu = min(min_gap_fu, gap)
                    assert gap >= -2.0, (
                        f"G6 ink overlap ({gap:.1f}fu) in {eid}/p{pno:03d} line {ln['line_number']}: "
                        f"{ws[i]['text']!r} vs {ws[i+1]['text']!r}"
                    )
        results[eid] = {"checkedPairs": checked_pairs, "minInkGapFu": round(min_gap_fu, 1)}

    v4_dir = PACKS_DIR / "mushaf" / "kfqpc_v4"
    if v4_dir.exists():
        mas = decode_mas1((v4_dir / "spans.midad").read_bytes())
        total_v4 = sum(len(sp) for sp in mas["groups"].values())
        assert total_v4 > 0, "G6 kfqpc_v4 expected non-empty CPAL color spans"
        for sp_list in mas["groups"].values():
            for cs, ce, rid in sp_list:
                assert 0 <= cs < ce
                assert 1 <= rid <= 12
        results["kfqpc_v4_spans"] = {"wordGroups": len(mas["groups"]), "totalColorSpans": total_v4}
    return results


def verify_gate_g9(samples_per_font: int = 8) -> dict:
    """Gate G9: Topological Euler winding (outer/hole/I'jam dot count) + <=0.35 UPM Hausdorff + Study sidecars."""
    import uharfbuzz as hb

    results = {}
    pen = hb.DrawFuncs()
    pen.set_move_to_func(lambda x, y, c: c.append(("M", float(x), -float(y))))
    pen.set_line_to_func(lambda x, y, c: c.append(("L", float(x), -float(y))))
    pen.set_quadratic_to_func(lambda cx, cy, x, y, c: c.append(("Q", float(cx), -float(cy), float(x), -float(y))))
    pen.set_cubic_to_func(
        lambda c1x, c1y, c2x, c2y, x, y, c: c.append(
            ("C", float(c1x), -float(c1y), float(c2x), -float(c2y), float(x), -float(y))
        )
    )
    pen.set_close_path_func(lambda c: c.append(("Z",)))

    for fid in ("dk_madina_v2", "uthmani_hafs", "amiri_quran_colored", "indopak_nastaleeq", "kfgqpc_nastaleeq", "lpmq_indonesia", "kfgqpc_warsh"):
        spec = FONTS_BY_ID[fid]
        mag = decode_mag_any((PACKS_DIR / "ayah" / fid / "glyphs.midad").read_bytes())
        hbf = hb.Font(hb.Face(hb.Blob.from_file_path(str(spec.resolved_path()))))
        upem = float(hbf.face.upem)
        cands = sorted(
            [g for g in mag.glyphs if g.variant_tag == 100 and 0 < g.native_gid < 900000 and len(g.commands) > 6],
            key=lambda g: len(g.commands),
            reverse=True,
        )[:samples_per_font]
        max_h = 0.0
        for g in cands:
            orig_cmds: list[tuple] = []
            hbf.draw_glyph(g.native_gid, pen, orig_cmds)
            if not orig_cmds:
                continue
            ref_top = extract_topological_invariants(orig_cmds, upem=upem)
            tst_top = extract_topological_invariants(g.commands, upem=upem)
            assert ref_top[:3] == tst_top[:3], (
                f"G9 topological mismatch in {fid} gid={g.native_gid}: ref={ref_top[:3]} vs mag2={tst_top[:3]}"
            )
            h_dist = measure_hausdorff_upm(orig_cmds, g.commands)
            max_h = max(max_h, h_dist)
            assert h_dist <= 0.35, f"G9 Hausdorff {h_dist:.4f} > 0.35 UPM in {fid} gid={g.native_gid}"
        results[fid] = {"checked": len(cands), "maxHausdorffUpm": round(max_h, 4)}

    kfq1_dir = PACKS_DIR / "mushaf" / "kfqpc_v1"
    if kfq1_dir.exists():
        k_checked = 0
        for pno, _pg, kmag in _iter_mushaf_pages(kfq1_dir, page_nums={1, 42}, eager_reconstruct=True):
            ttf_path = FONTS_BY_ID["kfqpc_v1"].resolved_path() / f"qpc_page_{pno}.TTF"
            khb = hb.Font(hb.Face(hb.Blob.from_file_path(str(ttf_path))))
            kupem = float(khb.face.upem)
            for g in [gg for gg in kmag.glyphs if (gg.native_gid >> 16) == pno and len(gg.commands) > 10][:6]:
                orig_cmds: list[tuple] = []
                khb.draw_glyph(g.native_gid & 0xFFFF, pen, orig_cmds)
                if not orig_cmds:
                    continue
                ref_top = extract_topological_invariants(orig_cmds, upem=kupem)
                tst_top = extract_topological_invariants(g.commands, upem=kupem)
                assert ref_top[:3] == tst_top[:3], (
                    f"G9 MasterAtomPool Euler mismatch in kfqpc_v1 p{pno} gid={g.native_gid & 0xFFFF}: "
                    f"ref={ref_top[:3]} vs pool={tst_top[:3]}"
                )
                k_checked += 1
        results["kfqpc_v1_pool"] = {"checked": k_checked, "eulerOk": True}

    study_dir = PACKS_DIR / "study"
    mrm = decode_mrm1((study_dir / "study.mrm1").read_bytes())
    mat = decode_mat1((study_dir / "timings" / "al_afasy.mat1").read_bytes())
    assert len(mrm["roots"]) > 1500
    assert len(mat["verses"]) == 6236
    results["studySidecars"] = {"roots": len(mrm["roots"]), "timingsVerses": len(mat["verses"])}
    return results


def verify_gate_g10() -> dict:
    """Gate G10: 604-page 192px/em Sacred-Text XOR parity (<=0.05%) + MATX/QVL4/MWBW study verification."""
    import io
    import tarfile
    import midad_native
    import uharfbuzz as hb
    import zstandard as zstd
    from .v4_codec import decode_matx, decode_mjuz_v4, decode_mwbw, decode_qvl4, normalize_arabic_search

    _op_code = {"M": 0, "L": 1, "Q": 2, "C": 3, "Z": 4}

    def flat(cmds: list[tuple]) -> tuple[bytes, list[float]]:
        ops = bytearray()
        co: list[float] = []
        for c in cmds:
            ops.append(_op_code[c[0]])
            for v in c[1:]:
                co.append(float(v))
        return bytes(ops), co

    pen = hb.DrawFuncs()
    pen.set_move_to_func(lambda x, y, c: c.append(("M", float(x), -float(y))))
    pen.set_line_to_func(lambda x, y, c: c.append(("L", float(x), -float(y))))
    pen.set_quadratic_to_func(lambda cx, cy, x, y, c: c.append(("Q", float(cx), -float(cy), float(x), -float(y))))
    pen.set_cubic_to_func(
        lambda c1x, c1y, c2x, c2y, x, y, c: c.append(
            ("C", float(c1x), -float(c1y), float(c2x), -float(c2y), float(x), -float(y))
        )
    )
    pen.set_close_path_func(lambda c: c.append(("Z",)))

    def scale_vtag(cmds: list[tuple], vtag: int) -> list[tuple]:
        if vtag == 100 or not cmds:
            return cmds
        sx = (vtag - 1000) / 1000.0 if vtag >= 500 else vtag / 100.0
        out = []
        for c in cmds:
            op = c[0]
            if op in ("M", "L"):
                out.append((op, c[1] * sx, c[2]))
            elif op == "Q":
                out.append(("Q", c[1] * sx, c[2], c[3] * sx, c[4]))
            elif op == "C":
                out.append(("C", c[1] * sx, c[2], c[3] * sx, c[4], c[5] * sx, c[6]))
            else:
                out.append(("Z",))
        return out

    def run_stream_check(batch_iter, tag: str) -> dict:
        max_pct = 0.0
        euler_ok = 0
        checked = 0
        buf: list = []
        for item in batch_iter:
            buf.append(item)
            if len(buf) >= 3000:
                res = midad_native.verify_raster_xor_batch(buf, 192.0)
                checked += len(res)
                for hard_err, tot_px, e_ok in res:
                    pct = 100.0 * hard_err / max(1, tot_px)
                    max_pct = max(max_pct, pct)
                    assert pct <= 0.05, f"G10 {tag} pixel parity failed: {pct:.4f}% > 0.05%"
                    if e_ok:
                        euler_ok += 1
                buf.clear()
        if buf:
            res = midad_native.verify_raster_xor_batch(buf, 192.0)
            checked += len(res)
            for hard_err, tot_px, e_ok in res:
                pct = 100.0 * hard_err / max(1, tot_px)
                max_pct = max(max_pct, pct)
                assert pct <= 0.05, f"G10 {tag} pixel parity failed: {pct:.4f}% > 0.05%"
                if e_ok:
                    euler_ok += 1
            buf.clear()
        assert euler_ok == checked, f"G10 {tag} Euler mismatch: {checked - euler_ok} glyphs"
        return {"checkedGlyphs": checked, "maxCoreErrPct": round(max_pct, 5), "eulerOk": True}

    results: dict = {}

    # 1. Exhaustive 604-page kfqpc_v1 vs qpc_page_pno.TTF
    v1_dir = PACKS_DIR / "mushaf" / "kfqpc_v1"
    if v1_dir.exists():
        v1_root = FONTS_BY_ID["kfqpc_v1"].resolved_path()
        v1_pages = 0

        def _iter_v1():
            nonlocal v1_pages
            for pno, _pg, mg in _iter_mushaf_pages(v1_dir, eager_reconstruct=True):
                v1_pages += 1
                ttf_p = v1_root / f"qpc_page_{pno}.TTF"
                khb = hb.Font(hb.Face(hb.Blob.from_file_path(str(ttf_p))))
                kupem = float(khb.face.upem)
                for g in mg.glyphs:
                    if (g.native_gid >> 16) != pno or not g.commands:
                        continue
                    orig_cmds: list[tuple] = []
                    khb.draw_glyph(g.native_gid & 0xFFFF, pen, orig_cmds)
                    if not orig_cmds:
                        continue
                    orig_cmds = scale_vtag(orig_cmds, g.variant_tag)
                    yield ([flat(orig_cmds)], [flat(g.commands)], list(g.bbox), kupem)

        res_v1 = run_stream_check(_iter_v1(), "kfqpc_v1")
        results["kfqpc_v1_604p"] = {"pages": v1_pages, **res_v1}

    # 2. Exhaustive 604-page kfqpc_v4 vs qpc_v4_tajweed_by_page.tar.zst
    v4_dir = PACKS_DIR / "mushaf" / "kfqpc_v4"
    v4_tar = FONTS_BY_ID["kfqpc_v4"].resolved_path()
    if v4_dir.exists() and v4_tar.exists():
        v4_pages = 0

        def _iter_v4():
            nonlocal v4_pages
            by_page_glyphs: dict[int, list] = {}
            for pno, _pg, mg in _iter_mushaf_pages(v4_dir, eager_reconstruct=True):
                by_page_glyphs[pno] = [g for g in mg.glyphs if (g.native_gid >> 16) == pno and g.commands]
            v4_pages = len(by_page_glyphs)
            dctx = zstd.ZstdDecompressor()
            with v4_tar.open("rb") as fh, dctx.stream_reader(fh) as zr, tarfile.open(fileobj=zr, mode="r|*") as tf:
                for m in tf:
                    if not m.isfile() or not m.name.endswith(".ttf"):
                        continue
                    digits = "".join(ch for ch in Path(m.name).stem if ch.isdigit())
                    if not digits:
                        continue
                    pno = int(digits)
                    glist = by_page_glyphs.pop(pno, None)
                    if not glist:
                        continue
                    ttf_bytes = tf.extractfile(m).read()
                    khb = hb.Font(hb.Face(hb.Blob(ttf_bytes)))
                    kupem = float(khb.face.upem)
                    for g in glist:
                        orig_cmds: list[tuple] = []
                        khb.draw_glyph(g.native_gid & 0xFFFF, pen, orig_cmds)
                        if not orig_cmds:
                            continue
                        orig_cmds = scale_vtag(orig_cmds, g.variant_tag)
                        yield ([flat(orig_cmds)], [flat(g.commands)], list(g.bbox), kupem)

        res_v4 = run_stream_check(_iter_v4(), "kfqpc_v4")
        results["kfqpc_v4_604p"] = {"pages": v4_pages, **res_v4}

    # 3. Exhaustive 604-page madani_1441 QVL4 letter coverage + sampled QVP1 XOR check
    mad_dir = PACKS_DIR / "mushaf" / "madani_1441"
    if mad_dir.exists() and (mad_dir / "juz" / "juz01.mjuz").exists():
        zdict_f = mad_dir / "atoms.zdict"
        db_b = zdict_f.read_bytes() if zdict_f.exists() else None
        qvl_letters = 0
        mad_pages = 0
        for jf in sorted((mad_dir / "juz").glob("juz*.mjuz")):
            jb = jf.read_bytes()
            if jb[4:6] != b"\x04\x00":
                continue
            dec = decode_mjuz_v4(jb, dict_bytes=db_b)
            for pno, (mp_b, _mg_b, qvl_b) in dec.pages.items():
                mad_pages += 1
                assert len(qvl_b) > 0, f"G10 missing QVL4 in madani_1441/p{pno:03d}"
                mp = decode_map_any(mp_b)
                ql = decode_qvl4(qvl_b)
                qvl_letters += len(ql["letters"])
                nw = len(mp["words"])
                for lt in ql["letters"]:
                    assert 0 <= lt["wordIdx"] < nw, f"G10 QVL4 wordIdx OOB in p{pno:03d}"
                    assert lt["charLen"] >= 1
        assert mad_pages == 604, f"G10 expected 604 madani_1441 pages, got {mad_pages}"
        assert qvl_letters >= 320000, f"G10 expected >=320k QVL4 letters, got {qvl_letters}"
        results["madani_1441_qvl4"] = {"pages": mad_pages, "letters": qvl_letters}

    # 4. MATX Search Index & MWBW Word-by-Word Packs
    matx_path = PACKS_DIR / "study" / "search.matx"
    assert matx_path.exists(), "G10 missing packs/study/search.matx"
    matx = decode_matx(matx_path.read_bytes())
    assert len(matx["ayahMeta"]) == 6236
    assert len(matx["roots"]) > 1500
    queries = [
        ("الحمد لله رب العالمين", (1, 2)),
        ("الله لا اله الا هو الحي القيوم", (2, 255)),
        ("قل هو الله احد", (112, 1)),
        ("سبحان الذي اسرى بعبده ليلا", (17, 1)),
        ("إنا أنزلناه في ليلة القدر", (97, 1)),
    ]
    for q_raw, expected_sa in queries:
        qn = normalize_arabic_search(q_raw)
        hits = [matx["ayahMeta"][i][:2] for i, txt in enumerate(matx["ayahTexts"]) if qn in txt]
        assert expected_sa in hits, f"G10 MATX query {q_raw!r} missed {expected_sa}: hits={hits[:5]}"
    assert len(matx["roots"].get(normalize_arabic_search("رحم"), [])) > 150
    results["matxSearch"] = {"ayahs": len(matx["ayahMeta"]), "roots": len(matx["roots"]), "queriesOk": len(queries)}

    mwbw_path = PACKS_DIR / "study" / "wbw_en.mwbw"
    assert mwbw_path.exists(), "G10 missing packs/study/wbw_en.mwbw"
    mwbw = decode_mwbw(mwbw_path.read_bytes())
    assert len(mwbw["verses"]) == 6236
    assert mwbw["verses"][1001][0][0] == "In (the) name"
    results["mwbwEn"] = {"verses": len(mwbw["verses"]), "sample1001": mwbw["verses"][1001][0]}

    return results


def verify_all() -> dict:
    return {
        "G1": verify_gate_g1(),
        "G2": verify_gate_g2(),
        "G3": verify_gate_g3(),
        "G4": verify_gate_g4(),
        "G5": verify_gate_g5(),
        "G6": verify_gate_g6(),
        "G9": verify_gate_g9(),
        "G10": verify_gate_g10(),
    }


if __name__ == "__main__":
    out = verify_all()
    print(json.dumps(out, indent=2))
