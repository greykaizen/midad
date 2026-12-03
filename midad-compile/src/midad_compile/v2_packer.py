"""MIDAD v2 Pack Optimization Layer: AtomPool decomposition, CFF2 SCLX morph deltas, MST1/MAR2/MAP2, and Zstd dicts."""

from __future__ import annotations

import math
import sqlite3
from collections import Counter
from pathlib import Path

import numpy as np
import uharfbuzz as hb
from fontTools.cu2qu import curves_to_quadratic

from .codec_writer import (
    MagAtom,
    MagAtomRef,
    MagCutLigature,
    MagGlyph2Entry,
    MagGlyphEntry,
    MagSclxDeltas,
    compute_commands_bbox,
    encode_mag2,
    encode_mst1,
    train_zstd_dict_from_samples,
)
from .font_catalog import ASSETS_DIR, REPO_ROOT
from .ligature_cutter import cu2qu_reduce, decompose_glyph_atoms

# Arabic right+left dual-joining letters ideal for Kashida elongation weight
DUAL_JOINING_LETTERS = frozenset(
    "\u0628\u062a\u062b\u062c\u062d\u062e\u0633\u0634\u0635\u0636"
    "\u0637\u0638\u0639\u063a\u0641\u0642\u0643\u0644\u0645\u0646\u0647\u0649\u064a\u06cc\u06a9\u06be"
)
KASHIDA_FAVORED_PREFIX = frozenset("\u0633\u0634\u0635\u0636\u0643\u0644\u0628\u062a\u0641\u0642")


def compute_word_elasticity(text: str) -> int:
    """Compute 0..255 typographic Kashida/SCLX stretchability score for an Arabic word."""
    base_chars = [ch for ch in text if 0x0621 <= ord(ch) <= 0x06D5]
    if len(base_chars) < 2:
        return 0
    # Dual-joining glyphs followed by another letter (excluding trailing bare stem) can elongate
    join_slots = 0
    favored_slots = 0
    for i, ch in enumerate(base_chars[:-1]):
        if ch in DUAL_JOINING_LETTERS:
            join_slots += 1
            if ch in KASHIDA_FAVORED_PREFIX:
                favored_slots += 1
    if join_slots == 0:
        return 0
    score = min(255, 60 + join_slots * 40 + favored_slots * 35)
    return int(score)


def _atom_signature(kind: int, wmeta: int, cmds: list[tuple], quant: int) -> bytes:
    parts = [str(kind), str(wmeta), str(len(cmds))]
    for c in cmds:
        parts.append(c[0])
        for v in c[1:]:
            parts.append(str(int(round(float(v) * quant))))
    return ";".join(parts).encode("ascii")


def _extract_flat_points(cmds: list[tuple]) -> tuple[tuple[str, ...], list[tuple[float, float]]]:
    ops: list[str] = []
    pts: list[tuple[float, float]] = []
    for c in cmds:
        op = c[0]
        ops.append(op)
        if op in ("M", "L"):
            pts.append((float(c[1]), float(c[2])))
        elif op == "Q":
            pts.append((float(c[1]), float(c[2])))
            pts.append((float(c[3]), float(c[4])))
        elif op == "C":
            pts.append((float(c[1]), float(c[2])))
            pts.append((float(c[3]), float(c[4])))
            pts.append((float(c[5]), float(c[6])))
    return tuple(ops), pts


def _draw_cmds_raw(hb_font: hb.Font, pen: hb.DrawFuncs, gid: int, sclx: float) -> tuple[float, list[tuple]]:
    hb_font.set_variations({"SCLX": sclx})
    cmds: list[tuple] = []
    hb_font.draw_glyph(gid, pen, cmds)
    adv = float(hb_font.get_glyph_h_advance(gid))
    return adv, cmds


def _compatible_cu2qu_triplet(
    cmds_50: list[tuple],
    cmds_100: list[tuple],
    cmds_200: list[tuple],
    max_err: float,
) -> tuple[list[tuple], list[tuple], list[tuple]] | None:
    """Convert 50/100/200 masters together via fontTools.cu2qu.curves_to_quadratic so point counts match 1:1."""
    if len(cmds_50) != len(cmds_100) or len(cmds_200) != len(cmds_100):
        return None
    if [c[0] for c in cmds_50] != [c[0] for c in cmds_100] or [c[0] for c in cmds_200] != [c[0] for c in cmds_100]:
        return None

    out50, out100, out200 = [], [], []
    cur50 = (0.0, 0.0)
    cur100 = (0.0, 0.0)
    cur200 = (0.0, 0.0)
    st50, st100, st200 = cur50, cur100, cur200

    for c50, c100, c200 in zip(cmds_50, cmds_100, cmds_200):
        op = c100[0]
        if op == "M":
            cur50 = (float(c50[1]), float(c50[2]))
            cur100 = (float(c100[1]), float(c100[2]))
            cur200 = (float(c200[1]), float(c200[2]))
            st50, st100, st200 = cur50, cur100, cur200
            out50.append(("M", *cur50)); out100.append(("M", *cur100)); out200.append(("M", *cur200))
        elif op == "L":
            cur50 = (float(c50[1]), float(c50[2]))
            cur100 = (float(c100[1]), float(c100[2]))
            cur200 = (float(c200[1]), float(c200[2]))
            out50.append(("L", *cur50)); out100.append(("L", *cur100)); out200.append(("L", *cur200))
        elif op == "Q":
            out50.append(("Q", float(c50[1]), float(c50[2]), float(c50[3]), float(c50[4])))
            out100.append(("Q", float(c100[1]), float(c100[2]), float(c100[3]), float(c100[4])))
            out200.append(("Q", float(c200[1]), float(c200[2]), float(c200[3]), float(c200[4])))
            cur50 = (float(c50[3]), float(c50[4]))
            cur100 = (float(c100[3]), float(c100[4]))
            cur200 = (float(c200[3]), float(c200[4]))
        elif op == "C":
            seg50 = (cur50, (float(c50[1]), float(c50[2])), (float(c50[3]), float(c50[4])), (float(c50[5]), float(c50[6])))
            seg100 = (cur100, (float(c100[1]), float(c100[2])), (float(c100[3]), float(c100[4])), (float(c100[5]), float(c100[6])))
            seg200 = (cur200, (float(c200[1]), float(c200[2])), (float(c200[3]), float(c200[4])), (float(c200[5]), float(c200[6])))
            qseqs = curves_to_quadratic([seg50, seg100, seg200], [max_err, max_err, max_err])
            for dst, qpts in ((out50, qseqs[0]), (out100, qseqs[1]), (out200, qseqs[2])):
                if len(qpts) <= 2:
                    dst.append(("L", float(qpts[-1][0]), float(qpts[-1][1])))
                else:
                    offs = qpts[1:-1]
                    for idx, cp in enumerate(offs):
                        ep = (0.5 * (cp[0] + offs[idx + 1][0]), 0.5 * (cp[1] + offs[idx + 1][1])) if idx + 1 < len(offs) else qpts[-1]
                        dst.append(("Q", float(cp[0]), float(cp[1]), float(ep[0]), float(ep[1])))
            cur50, cur100, cur200 = seg50[3], seg100[3], seg200[3]
        elif op == "Z":
            out50.append(("Z",)); out100.append(("Z",)); out200.append(("Z",))
            cur50, cur100, cur200 = st50, st100, st200
    return out50, out100, out200


def convert_glyphs_to_mag2(
    entries: list[MagGlyphEntry],
    cuts: list[MagCutLigature],
    *,
    quant: int,
    upem: float,
    ascender: float,
    descender: float,
    hb_font: hb.Font | None = None,
    has_sclx_axis: bool = False,
    glyph_token_hints: dict[int, tuple[str, bool]] | None = None,
    shared_atom_sigs: dict[bytes, int] | None = None,
    compress: bool = True,
    dict_bytes: bytes | None = None,
) -> tuple[list[MagAtom], list[MagGlyph2Entry], list[MagCutLigature], bytes]:
    """Atomize MAG1 glyph list -> MAG2 bytes (with cu2qu, MTX implied midpoints, optional CFF2 SCLX deltas, Zstd)."""
    atoms: list[MagAtom] = []
    atom_idx_by_sig: dict[bytes, int] = {}
    glyphs2: list[MagGlyph2Entry] = []
    max_err = min(0.14, max(0.06, upem * 0.00014))

    pen = None
    if has_sclx_axis and hb_font is not None:
        pen = hb.DrawFuncs()
        pen.set_move_to_func(lambda x, y, c: c.append(("M", float(x), -float(y))))
        pen.set_line_to_func(lambda x, y, c: c.append(("L", float(x), -float(y))))
        pen.set_quadratic_to_func(lambda cx, cy, x, y, c: c.append(("Q", float(cx), -float(cy), float(x), -float(y))))
        pen.set_cubic_to_func(lambda c1x, c1y, c2x, c2y, x, y, c: c.append(("C", float(c1x), -float(c1y), float(c2x), -float(c2y), float(x), -float(y))))
        pen.set_close_path_func(lambda c: c.append(("Z",)))

    hints = glyph_token_hints or {}
    for gidx, g in enumerate(entries):
        ttype, is_mark = hints.get(gidx, ("word", False))
        decomposed = decompose_glyph_atoms(g.commands, upem=upem, token_type=ttype, is_mark=is_mark, quant=quant)
        refs: list[MagAtomRef] = []
        reconstructed_order_cmds: list[tuple] = []
        for dat in decomposed:
            sig = _atom_signature(dat.kind, dat.winding_meta, dat.commands, quant)
            if shared_atom_sigs is not None and sig in shared_atom_sigs:
                refs.append(MagAtomRef(shared_atom_sigs[sig], dat.offset_x, dat.offset_y, is_shared=True))
            else:
                aidx = atom_idx_by_sig.get(sig)
                if aidx is None:
                    aidx = len(atoms)
                    atom_idx_by_sig[sig] = aidx
                    atoms.append(MagAtom(dat.kind, dat.winding_meta, dat.bbox, dat.commands))
                refs.append(MagAtomRef(aidx, dat.offset_x, dat.offset_y, is_shared=False))
            for c in dat.commands:
                if c[0] in ("M", "L"):
                    reconstructed_order_cmds.append((c[0], c[1] + dat.offset_x, c[2] + dat.offset_y))
                elif c[0] == "Q":
                    reconstructed_order_cmds.append(("Q", c[1] + dat.offset_x, c[2] + dat.offset_y, c[3] + dat.offset_x, c[4] + dat.offset_y))
                else:
                    reconstructed_order_cmds.append(("Z",))

        sclx_delta: MagSclxDeltas | None = None
        if has_sclx_axis and hb_font is not None and pen is not None and g.variant_tag == 100 and g.native_gid > 0 and g.native_gid < 900000:
            hb_font.set_variations({"SCLX": 100.0})
            adv100 = float(hb_font.get_glyph_h_advance(g.native_gid))
            adv50, raw50 = _draw_cmds_raw(hb_font, pen, g.native_gid, 50.0)
            adv200, raw200 = _draw_cmds_raw(hb_font, pen, g.native_gid, 200.0)
            compat = _compatible_cu2qu_triplet(raw50, g.commands, raw200, max_err)
            if compat is not None:
                q50, q100, q200 = compat
                ops50, pts50 = _extract_flat_points(q50)
                ops100, pts100 = _extract_flat_points(q100)
                ops200, pts200 = _extract_flat_points(q200)
                if ops50 == ops100 == ops200 and pts100 and (pts50 != pts100 or pts200 != pts100 or adv50 != adv100 or adv200 != adv100):
                    d50 = [(p50[0] - p100[0], p50[1] - p100[1]) for p50, p100 in zip(pts50, pts100)]
                    d200 = [(p200[0] - p100[0], p200[1] - p100[1]) for p200, p100 in zip(pts200, pts100)]
                    sclx_delta = MagSclxDeltas(adv50, adv100, adv200, d50, d200)

        glyphs2.append(
            MagGlyph2Entry(
                native_gid=g.native_gid,
                variant_tag=g.variant_tag,
                bbox=compute_commands_bbox(g.commands),
                atom_refs=refs,
                sclx_deltas=sclx_delta,
            )
        )

    if has_sclx_axis and hb_font is not None:
        hb_font.set_variations({"SCLX": 100.0})

    cuts_v2 = [
        MagCutLigature(cl.glyph_index, [cu2qu_reduce(p, max_err_fu=max_err) for p in cl.pieces])
        for cl in cuts
    ]
    mag2_bytes = encode_mag2(
        quant,
        upem,
        ascender,
        descender,
        atoms,
        glyphs2,
        cuts_v2,
        compress=compress,
        dict_bytes=dict_bytes,
        has_external_shared_atoms=shared_atom_sigs is not None and len(shared_atom_sigs) > 0,
    )
    return atoms, glyphs2, cuts_v2, mag2_bytes


def compile_shared_script_tables() -> dict[str, dict]:
    """Export packs/scripts/<script>.mst1 shared canonical script dictionaries."""
    scripts_dir = REPO_ROOT / "packs" / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    out: dict[str, dict] = {}
    for sc, sha in db.execute("SELECT script_code, text_sha256 FROM scripts ORDER BY script_code"):
        seen: dict[str, int] = {}
        uniq: list[str] = []
        for (txt,) in db.execute(
            "SELECT DISTINCT text FROM words WHERE script_code=? ORDER BY text", (sc,)
        ):
            if txt not in seen:
                seen[txt] = len(uniq)
                uniq.append(txt)
        mst_bytes = encode_mst1(sc, sha, uniq, compress=True)
        (scripts_dir / f"{sc}.mst1").write_bytes(mst_bytes)
        out[sc] = {"count": len(uniq), "bytes": len(mst_bytes)}
    db.close()
    return out


def flatten_outline_points(cmds: list[tuple], step_n: int = 12) -> np.ndarray:
    """Sample polyline vertices along vector path commands for fast curve Hausdorff checks."""
    pts: list[tuple[float, float]] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    ts = np.linspace(0.0, 1.0, step_n + 1)[1:]
    for c in cmds:
        op = c[0]
        if op == "M":
            cur = (float(c[1]), float(c[2]))
            start = cur
            pts.append(cur)
        elif op == "L":
            end = (float(c[1]), float(c[2]))
            pts.append(end)
            cur = end
        elif op == "Q":
            p1 = (float(c[1]), float(c[2]))
            p2 = (float(c[3]), float(c[4]))
            for t in ts:
                u = 1.0 - t
                pts.append((u * u * cur[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * cur[1] + 2 * u * t * p1[1] + t * t * p2[1]))
            cur = p2
        elif op == "C":
            p1 = (float(c[1]), float(c[2]))
            p2 = (float(c[3]), float(c[4]))
            p3 = (float(c[5]), float(c[6]))
            for t in ts:
                u = 1.0 - t
                pts.append((
                    u**3 * cur[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * cur[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
                ))
            cur = p3
        elif op == "Z":
            if math.hypot(start[0] - cur[0], start[1] - cur[1]) > 1e-3:
                pts.append(start)
            cur = start
    return np.array(pts, dtype=np.float64) if pts else np.zeros((0, 2), dtype=np.float64)


def _flatten_segments(cmds: list[tuple]) -> tuple[np.ndarray, np.ndarray]:
    """Convert commands into piecewise linear segments (A, B) with matched C/Q sagitta resolution."""
    a_list: list[tuple[float, float]] = []
    b_list: list[tuple[float, float]] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    ts_q = np.linspace(0.0, 1.0, 17)[1:]
    ts_c = np.linspace(0.0, 1.0, 41)[1:]

    def push_poly(p_list: list[tuple[float, float]]) -> None:
        nonlocal cur
        for nxt in p_list:
            a_list.append(cur)
            b_list.append(nxt)
            cur = nxt

    for c in cmds:
        op = c[0]
        if op == "M":
            cur = (float(c[1]), float(c[2]))
            start = cur
        elif op == "L":
            push_poly([(float(c[1]), float(c[2]))])
        elif op == "Q":
            p1 = (float(c[1]), float(c[2]))
            p2 = (float(c[3]), float(c[4]))
            push_poly([(
                (1.0 - t) ** 2 * cur[0] + 2 * (1.0 - t) * t * p1[0] + t * t * p2[0],
                (1.0 - t) ** 2 * cur[1] + 2 * (1.0 - t) * t * p1[1] + t * t * p2[1],
            ) for t in ts_q])
        elif op == "C":
            p1 = (float(c[1]), float(c[2]))
            p2 = (float(c[3]), float(c[4]))
            p3 = (float(c[5]), float(c[6]))
            push_poly([(
                (1.0 - t) ** 3 * cur[0] + 3 * (1.0 - t) ** 2 * t * p1[0] + 3 * (1.0 - t) * t * t * p2[0] + t ** 3 * p3[0],
                (1.0 - t) ** 3 * cur[1] + 3 * (1.0 - t) ** 2 * t * p1[1] + 3 * (1.0 - t) * t * t * p2[1] + t ** 3 * p3[1],
            ) for t in ts_c])
        elif op == "Z":
            if math.hypot(start[0] - cur[0], start[1] - cur[1]) > 1e-3:
                push_poly([start])
            else:
                cur = start

    if not a_list:
        z = np.zeros((0, 2), dtype=np.float64)
        return z, z
    return np.array(a_list, dtype=np.float64), np.array(b_list, dtype=np.float64)


def _directed_pt_to_seg_max(pts: np.ndarray, seg_a: np.ndarray, seg_b: np.ndarray) -> float:
    if len(pts) == 0:
        return 0.0
    if len(seg_a) == 0:
        return 9999.0
    ab = seg_b - seg_a
    ab_len2 = np.sum(ab * ab, axis=1)
    ab_len2_safe = np.where(ab_len2 > 1e-12, ab_len2, 1.0)
    seg_min = np.minimum(seg_a, seg_b)
    seg_max = np.maximum(seg_a, seg_b)
    # Use bounding-box pruning against candidate tolerance band; expand only for outliers
    worst = 0.0
    for i in range(0, len(pts), 256):
        p = pts[i : i + 256]
        px0, py0 = np.min(p, axis=0) - 8.0
        px1, py1 = np.max(p, axis=0) + 8.0
        cand = (seg_max[:, 0] >= px0) & (seg_min[:, 0] <= px1) & (seg_max[:, 1] >= py0) & (seg_min[:, 1] <= py1)
        sa, ab_c, abl2_c = (seg_a[cand], ab[cand], ab_len2_safe[cand]) if np.any(cand) else (seg_a, ab, ab_len2_safe)
        ap = p[:, None, :] - sa[None, :, :]
        t = np.clip(np.sum(ap * ab_c[None, :, :], axis=2) / abl2_c[None, :], 0.0, 1.0)
        proj = sa[None, :, :] + t[:, :, None] * ab_c[None, :, :]
        d2 = np.sum((p[:, None, :] - proj) ** 2, axis=2)
        dmin = np.sqrt(np.min(d2, axis=1))
        chunk_max = float(np.max(dmin))
        if chunk_max > 6.0 and len(sa) < len(seg_a):
            # Re-check any apparent outlier against ALL segments without bbox prune
            ap_full = p[:, None, :] - seg_a[None, :, :]
            t_f = np.clip(np.sum(ap_full * ab[None, :, :], axis=2) / ab_len2_safe[None, :], 0.0, 1.0)
            proj_f = seg_a[None, :, :] + t_f[:, :, None] * ab[None, :, :]
            chunk_max = float(np.sqrt(np.max(np.min(np.sum((p[:, None, :] - proj_f) ** 2, axis=2), axis=1))))
        worst = max(worst, chunk_max)
    return worst


def measure_hausdorff_upm(cmds_ref: list[tuple], cmds_test: list[tuple]) -> float:
    """Compute exact symmetric polyline-to-segment Hausdorff distance (UPM) between two outlines."""
    if cmds_ref == cmds_test:
        return 0.0
    aa, ab = _flatten_segments(cmds_ref)
    ba, bb = _flatten_segments(cmds_test)
    if len(aa) == 0 and len(ba) == 0:
        return 0.0
    pa = np.vstack([aa, ab]) if len(aa) else np.zeros((0, 2), dtype=np.float64)
    pb = np.vstack([ba, bb]) if len(ba) else np.zeros((0, 2), dtype=np.float64)
    return max(_directed_pt_to_seg_max(pa, ba, bb), _directed_pt_to_seg_max(pb, aa, ab))
