"""MIDAD v4 Pack Compiler & Upgrader (Tiered Core+Juz AtomBank, Rust JBIG2-safe clustering & subword splitting, Zdict, QVL4, MATX, MWBW)."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import midad_native

from .codec_reader import DecodedAtom, decode_mag_any, decode_map_any
from .codec_writer import (
    MagAtom,
    MagGlyph2Entry,
    compute_commands_bbox,
)
from .font_catalog import ASSETS_DIR, EXTERNAL_QVP_FULL_DIR, REPO_ROOT
from .ligature_cutter import ATOM_DOT, ATOM_HARAKAT
from .qvl_reader import decode_qvl
from .qvp_reader import decode_qvp
from .v3_codec import Mag3AtomRef, decode_mjuz, encode_map3
from .v3_packer import _page_juz_index
from .v4_codec import (
    build_matx_search_pack,
    build_mwbw_pack,
    encode_mag4,
    encode_mjuz_v4,
    encode_qvl4,
)

PACKS_DIR = REPO_ROOT / "packs"
_OP_CODE = {"M": 0, "L": 1, "Q": 2, "C": 3, "Z": 4}


def _cmds_to_flat(cmds: list[tuple]) -> tuple[bytes, list[float]]:
    ops = bytearray()
    coords: list[float] = []
    for c in cmds:
        op = c[0]
        ops.append(_OP_CODE[op])
        for v in c[1:]:
            coords.append(float(v))
    return bytes(ops), coords


def _flat_to_cmds(ops_bytes: bytes | list[int], coords: list[float], quant: int) -> list[tuple]:
    inv_q = 1.0 / quant
    out: list[tuple] = []
    ci = 0
    for ov in ops_bytes:
        if ov == 0:
            out.append(("M", round(coords[ci] * quant) * inv_q, round(coords[ci + 1] * quant) * inv_q))
            ci += 2
        elif ov == 1:
            out.append(("L", round(coords[ci] * quant) * inv_q, round(coords[ci + 1] * quant) * inv_q))
            ci += 2
        elif ov == 2:
            out.append((
                "Q",
                round(coords[ci] * quant) * inv_q,
                round(coords[ci + 1] * quant) * inv_q,
                round(coords[ci + 2] * quant) * inv_q,
                round(coords[ci + 3] * quant) * inv_q,
            ))
            ci += 4
        elif ov == 3:
            out.append((
                "C",
                round(coords[ci] * quant) * inv_q,
                round(coords[ci + 1] * quant) * inv_q,
                round(coords[ci + 2] * quant) * inv_q,
                round(coords[ci + 3] * quant) * inv_q,
                round(coords[ci + 4] * quant) * inv_q,
                round(coords[ci + 5] * quant) * inv_q,
            ))
            ci += 6
        else:
            out.append(("Z",))
    return out


def _reclassify_atom_kind(atom: DecodedAtom, upem: float) -> int:
    """Fix v3 COLR/QVP1 standalone dot/mark classification so +/-35% scaling applies."""
    if atom.kind != 0:
        return atom.kind
    bb = atom.bbox
    w = max(1e-4, bb[2] - bb[0])
    h = max(1e-4, bb[3] - bb[1])
    holes = atom.winding_meta & 0x0F
    n_contours = sum(1 for c in atom.commands if c[0] == "M")
    if n_contours != 1:
        return atom.kind
    aspect = w / h
    max_dim = max(w, h)
    # Approximate polygon bbox area factor (~0.62 of w*h) for ultra-fast reclassification
    approx_area = 0.62 * w * h
    if holes == 0 and approx_area < (0.072 * upem) ** 2 and max_dim <= 0.135 * upem and 0.38 <= aspect <= 2.4:
        return ATOM_DOT
    if approx_area < (0.115 * upem) ** 2 and max_dim <= 0.23 * upem:
        return ATOM_HARAKAT
    return atom.kind


def _extract_qvl4_map_all() -> dict[int, bytes]:
    """Decode all 604 MIT QVL1 files paired with 604 QVP1 pages -> compact per-page QVL4 bytes."""
    qvl_by_page: dict[int, bytes] = {}
    if not EXTERNAL_QVP_FULL_DIR.exists():
        return qvl_by_page
    t0 = time.perf_counter()
    for pno in range(1, 605):
        qp_path = EXTERNAL_QVP_FULL_DIR / f"{pno:03d}.qvp"
        ql_path = EXTERNAL_QVP_FULL_DIR / f"{pno:03d}.qvl"
        if not (qp_path.exists() and ql_path.exists()):
            continue
        qp = decode_qvp(qp_path.read_bytes())
        ql = decode_qvl(ql_path.read_bytes(), qp, decode_pieces=True)

        spans: list[tuple[int, int, int, int, tuple[float, float, float, float]]] = []
        for lt in ql.letters:
            min_x = float("inf")
            min_y = float("inf")
            max_x = float("-inf")
            max_y = float("-inf")
            for mi in range(lt.first_member, lt.first_member + lt.member_count):
                mem = ql.members[mi]
                if not mem.is_body:
                    continue
                if mem.is_piece:
                    cmds = ql.piece_commands[mem.path_or_piece_idx]
                    bb = compute_commands_bbox(cmds) if cmds else None
                else:
                    pt = qp.paths[mem.path_or_piece_idx]
                    if pt.bbox is not None:
                        bb = pt.bbox
                    elif pt.commands:
                        bb = compute_commands_bbox(pt.commands)
                    else:
                        bb = None
                if bb is not None:
                    min_x = min(min_x, bb[0])
                    min_y = min(min_y, bb[1])
                    max_x = max(max_x, bb[2])
                    max_y = max(max_y, bb[3])
            if min_x == float("inf"):
                # Fall back to any mark member bbox if body empty
                for mi in range(lt.first_member, lt.first_member + lt.member_count):
                    mem = ql.members[mi]
                    cmds = ql.piece_commands[mem.path_or_piece_idx] if mem.is_piece else qp.paths[mem.path_or_piece_idx].commands
                    if cmds:
                        bb = compute_commands_bbox(cmds)
                        min_x = min(min_x, bb[0]); min_y = min(min_y, bb[1])
                        max_x = max(max_x, bb[2]); max_y = max(max_y, bb[3])
            if min_x == float("inf"):
                min_x = min_y = max_x = max_y = 0.0
            c_end = max([lt.at, *lt.more_at]) + 1
            spans.append((lt.word_idx, lt.at, max(1, c_end - lt.at), ord(lt.char[0]), (min_x, min_y, max_x, max_y)))
        qvl_by_page[pno] = encode_qvl4(pno, spans, quant=100)
        if pno % 150 == 0:
            print(f"    [QVL4] decoded {pno}/604 pages ({time.perf_counter()-t0:.1f}s)", flush=True)
    return qvl_by_page


def _load_lossless_page_data(
    edition_id: str,
    mdir: Path,
    upem: float,
    quant: int,
) -> tuple[
    list[tuple[int, int, dict, list, list]],  # [(jno, pno, mp, page_glyph_metas, page_glyph_atom_lists)]
    dict[tuple[int, int], list[tuple]],       # raw_oracles[(pno, gi)] -> lossless raw commands
]:
    """Load lossless vector page glyphs directly from source QVP1 or TTF archives (never lossy v3 pools)."""
    import io
    import shutil
    import tarfile
    import uharfbuzz as hb
    import zstandard as zstd
    from .compile_pack import compile_qvp_class_a_sample
    from .font_catalog import FONTS_BY_ID
    from .ligature_cutter import decompose_glyph_atoms

    pages_dir = mdir / "pages"
    juz_dir = mdir / "juz"
    raw_oracles: dict[tuple[int, int], list[tuple]] = {}

    if edition_id == "madani_1441":
        if not (pages_dir / "p001.mpage").exists() or not (mdir / "glyphs.midad").exists():
            print("  [V4] Rebuilding lossless Class A QVP1 staging from raw 001..604.qvp...", flush=True)
            compile_qvp_class_a_sample(list(range(1, 605)), out_dir=mdir)
        sh_atoms = decode_mag_any((mdir / "glyphs.midad").read_bytes(), eager_reconstruct=True)
        # Note: in Class A MAG2/MAG1 from compile_qvp_class_a_sample, reconstruct full glyph cmds & re-split cleanly
        loaded: list[tuple[int, int, dict, list, list]] = []
        raw_atom_cache: dict[int, list] = {}
        for pf in sorted(pages_dir.glob("p*.mpage")):
            pno = int(pf.stem[1:])
            mp = decode_map_any(pf.read_bytes())
            used_gis = sorted({gl["glyph_idx"] for gl in mp["glyphs"]})
            p_gmetas = []
            p_gatoms = []
            # Map old global glyph index -> local page glyph index
            g_remap: dict[int, int] = {}
            for old_gi in used_gis:
                g = sh_atoms.glyphs[old_gi]
                if old_gi not in raw_atom_cache:
                    raw_atom_cache[old_gi] = decompose_glyph_atoms(g.commands, upem=upem, quant=quant)
                g_remap[old_gi] = len(p_gmetas)
                p_gmetas.append((g.native_gid, g.variant_tag, g.bbox))
                p_gatoms.append(raw_atom_cache[old_gi])
                raw_oracles[(pno, g_remap[old_gi])] = g.commands
            for gl in mp["glyphs"]:
                gl["glyph_idx"] = g_remap[gl["glyph_idx"]]
            loaded.append((_page_juz_index(mp), pno, mp, p_gmetas, p_gatoms))
        # Clean temporary uncompressed staging after reading into memory
        if pages_dir.exists():
            shutil.rmtree(pages_dir, ignore_errors=True)
        if (mdir / "glyphs.midad").exists():
            (mdir / "glyphs.midad").unlink()
        loaded.sort(key=lambda x: x[1])
        return loaded, raw_oracles

    # kfqpc_v1 / kfqpc_v4: read layout mp + native_gid/variant_tag from juz/ or pages/,
    # and pull exact lossless HarfBuzz outlines directly from source TTF / .tar.zst!
    old_master = mdir / "master_atoms.midad"
    old_core = mdir / "core_masters.midad"
    old_zdict = (mdir / "atoms.zdict").read_bytes() if (mdir / "atoms.zdict").exists() else None
    old_shared = (
        decode_mag_any(old_master.read_bytes(), eager_reconstruct=False).atoms
        if old_master.exists()
        else (decode_mag_any(old_core.read_bytes(), dict_bytes=old_zdict, eager_reconstruct=False).atoms if old_core.exists() else None)
    )

    # First read raw MP layouts + glyph headers
    page_layouts: dict[int, tuple[int, dict, list[tuple[int, int, tuple[float, float, float, float]]], dict[int, list[tuple]]]] = {}
    if (pages_dir / "p001.mpage").exists():
        for pf in sorted(pages_dir.glob("p*.mpage")):
            pno = int(pf.stem[1:])
            mp = decode_map_any(pf.read_bytes())
            mg = decode_mag_any((pages_dir / f"{pf.stem}.glyphs.midad").read_bytes(), eager_reconstruct=True)
            metas = [(g.native_gid, g.variant_tag, g.bbox) for g in mg.glyphs]
            non_page = {gi: g.commands for gi, g in enumerate(mg.glyphs) if (g.native_gid >> 16) != pno}
            page_layouts[pno] = (_page_juz_index(mp), mp, metas, non_page)
    else:
        from .v4_codec import decode_mag4, decode_mjuz_v4
        for jf in sorted(juz_dir.glob("juz*.mjuz")):
            jb = jf.read_bytes()
            if jb[4:6] == b"\x04\x00":
                dec = decode_mjuz_v4(jb, dict_bytes=old_zdict)
                for pno, (mp_b, mg_b, _qvl) in dec.pages.items():
                    mp = decode_map_any(mp_b)
                    mg = decode_mag4(mg_b, shared_atoms=old_shared, local_bank_atoms=dec.local_atoms, dict_bytes=old_zdict, eager_reconstruct=True)
                    metas = [(g.native_gid, g.variant_tag, g.bbox) for g in mg.glyphs]
                    non_page = {gi: g.commands for gi, g in enumerate(mg.glyphs) if (g.native_gid >> 16) != pno}
                    page_layouts[pno] = (dec.juz_no, mp, metas, non_page)
            else:
                for pno, (mp_b, mg_b) in decode_mjuz(jb).items():
                    mp = decode_map_any(mp_b)
                    mg = decode_mag_any(mg_b, shared_atoms=old_shared, eager_reconstruct=True)
                    metas = [(g.native_gid, g.variant_tag, g.bbox) for g in mg.glyphs]
                    non_page = {gi: g.commands for gi, g in enumerate(mg.glyphs) if (g.native_gid >> 16) != pno}
                    page_layouts[pno] = (_page_juz_index(mp), mp, metas, non_page)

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

    def scale_cmds_x(cmds: list[tuple], sx: float) -> list[tuple]:
        if abs(sx - 1.0) < 1e-4:
            return cmds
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

    # Extract raw HarfBuzz font bytes per page cleanly
    hb_fonts: dict[int, hb.Font] = {}
    spec = FONTS_BY_ID[edition_id]
    src_path = spec.resolved_path()
    if edition_id == "kfqpc_v1":
        for pno in page_layouts:
            hb_fonts[pno] = hb.Font(hb.Face(hb.Blob.from_file_path(str(src_path / f"qpc_page_{pno}.TTF"))))
    else:
        with src_path.open("rb") as fh, zstd.ZstdDecompressor().stream_reader(fh) as zr, tarfile.open(fileobj=zr, mode="r|*") as tf:
            for m in tf:
                if not m.isfile() or not m.name.endswith(".ttf"):
                    continue
                digits = "".join(ch for ch in Path(m.name).stem if ch.isdigit())
                if not digits:
                    continue
                pno = int(digits)
                if pno in page_layouts:
                    hb_fonts[pno] = hb.Font(hb.Face(hb.Blob(tf.extractfile(m).read())))

    loaded_pages: list[tuple[int, int, dict, list, list]] = []
    for pno in sorted(page_layouts):
        jno, mp, metas, non_page = page_layouts[pno]
        khb = hb_fonts[pno]
        p_gatoms = []
        new_metas = []
        for gi, (ngid, vtag, old_bb) in enumerate(metas):
            if (ngid >> 16) == pno:
                raw_cmds: list[tuple] = []
                khb.draw_glyph(ngid & 0xFFFF, pen, raw_cmds)
                if vtag != 100:
                    sx = (vtag - 1000) / 1000.0 if vtag >= 500 else vtag / 100.0
                    raw_cmds = scale_cmds_x(raw_cmds, sx)
                atoms = decompose_glyph_atoms(raw_cmds, upem=upem, quant=quant)
                bb = compute_commands_bbox(raw_cmds) if raw_cmds else old_bb
                new_metas.append((ngid, vtag, bb))
                p_gatoms.append(atoms)
                if raw_cmds:
                    raw_oracles[(pno, gi)] = raw_cmds
            else:
                cmds = non_page.get(gi, [])
                atoms = decompose_glyph_atoms(cmds, upem=upem, quant=quant) if cmds else []
                new_metas.append((ngid, vtag, old_bb))
                p_gatoms.append(atoms)
                if cmds:
                    raw_oracles[(pno, gi)] = cmds
        loaded_pages.append((jno, pno, mp, new_metas, p_gatoms))
    return loaded_pages, raw_oracles


def upgrade_juz_mushaf_v4(
    edition_id: str,
    *,
    packs_dir: Path = PACKS_DIR,
    qvl4_by_page: dict[int, bytes] | None = None,
    force: bool = False,
) -> dict:
    """Upgrade a 604-page Juz mushaf (kfqpc_v1, kfqpc_v4, madani_1441) to MIDAD4 Core+Juz+Zdict."""
    t0 = time.perf_counter()
    mdir = packs_dir / "mushaf" / edition_id
    meta_path = mdir / "meta.json"
    meta = json.loads(meta_path.read_text())
    if meta.get("format") == "MIDAD4" and not force:
        return meta

    upem = float(meta["unitsPerEm"])
    asc = float(meta["ascender"])
    desc = float(meta["descender"])
    quant = 50 if edition_id == "madani_1441" else (2 if edition_id == "kfqpc_v4" else 1)
    juz_dir = mdir / "juz"
    old_master_file = mdir / "master_atoms.midad"

    # 1. Load LOSSLESS source glyph decompositions directly from QVP1 or raw TTFs!
    loaded_pages, raw_oracles = _load_lossless_page_data(edition_id, mdir, upem, quant)
    print(
        f"  [V4] {edition_id}: loaded {len(loaded_pages)} lossless pages, "
        f"{len(raw_oracles)} glyph oracles ({time.perf_counter()-t0:.1f}s)",
        flush=True,
    )

    # 2. Deduplicate raw untouched page atoms into dense unique list BEFORE clustering/subword split
    from .ligature_cutter import DecomposedAtom
    dense_atoms: list[DecomposedAtom] = []
    dense_by_key: dict[bytes, int] = {}
    # page_glyph_dense_refs[p_idx][gi] = [(dense_atom_idx, ox, oy), ...]
    page_glyph_dense_refs: list[list[list[tuple[int, float, float]]]] = []
    for _jno, _pno, _mp, _gmetas, p_gatoms in loaded_pages:
        pg_list: list[list[tuple[int, float, float]]] = []
        for g_atoms in p_gatoms:
            arefs: list[tuple[int, float, float]] = []
            for a in g_atoms:
                sig_ops, sig_co = _cmds_to_flat(a.commands)
                key = (
                    f"{a.kind}:{a.winding_meta}:{round(a.bbox[2]-a.bbox[0],2)}:{round(a.bbox[3]-a.bbox[1],2)}:".encode()
                    + sig_ops
                    + b":"
                    + ",".join(str(round(v * quant)) for v in sig_co).encode()
                )
                di = dense_by_key.get(key)
                if di is None:
                    di = len(dense_atoms)
                    dense_by_key[key] = di
                    dense_atoms.append(a)
                arefs.append((di, a.offset_x, a.offset_y))
            pg_list.append(arefs)
        page_glyph_dense_refs.append(pg_list)

    dense_kinds = [
        _reclassify_atom_kind(DecodedAtom(a.kind, a.winding_meta, a.bbox, a.commands), upem)
        for a in dense_atoms
    ]
    flat_pairs = [_cmds_to_flat(a.commands) for a in dense_atoms]

    # Optional 2-pass subword neck splitting for kfqpc_v1 complex BASE atoms
    subword_splits: dict[int, list[tuple[float, float, float, float, bytes, list[float]]]] = {}
    if edition_id == "kfqpc_v1":
        t_sw = time.perf_counter()
        split_cands_idx: list[int] = [
            i for i, a in enumerate(dense_atoms)
            if dense_kinds[i] == 0 and len(a.commands) >= 28 and (a.bbox[2] - a.bbox[0]) >= 0.42 * upem
        ]
        if split_cands_idx:
            cand_inputs = [(list(flat_pairs[i][0]), flat_pairs[i][1]) for i in split_cands_idx]
            raw_splits = midad_native.try_split_subwords_batch(cand_inputs, upem, float(quant))
            test_k, test_w, test_ws, test_hs, test_op, test_co = [], [], [], [], [], []
            cand_piece_slices: list[tuple[int, int, int, list]] = []
            for di, sp in zip(split_cands_idx, raw_splits):
                if sp:
                    start = len(test_k)
                    for dx, dy, pw, ph, pops, pco in sp:
                        test_k.append(0)
                        test_w.append(dense_atoms[di].winding_meta)
                        test_ws.append(pw)
                        test_hs.append(ph)
                        test_op.append(pops)
                        test_co.append(pco)
                    cand_piece_slices.append((di, start, len(sp), sp))
            if test_k:
                _, _, _, _, _, _, pass1_assign, _, _, _ = midad_native.cluster_atoms_batch(
                    test_k, test_w, test_ws, test_hs, test_op, test_co,
                    upem, float(quant), upem * 0.0020, 0.12, 0.18, 128,
                )
                freq_p1: dict[int, int] = {}
                for mid, _sx, _sy in pass1_assign:
                    freq_p1[mid] = freq_p1.get(mid, 0) + 1
                for di, st, cnt, sp in cand_piece_slices:
                    if any(freq_p1.get(pass1_assign[st + k][0], 0) >= 2 for k in range(cnt)):
                        subword_splits[di] = [
                            (dx, dy, pw, ph, bytes(pops), pco) for dx, dy, pw, ph, pops, pco in sp
                        ]
            print(
                f"    [{edition_id}] subword split: {len(subword_splits)}/{len(split_cands_idx)} "
                f"complex BASE ligatures safely cut ({time.perf_counter()-t_sw:.1f}s)",
                flush=True,
            )

    # Expand pre-cluster units
    unit_kinds: list[int] = []
    unit_winds: list[int] = []
    unit_ws: list[float] = []
    unit_hs: list[float] = []
    unit_ops: list[list[int]] = []
    unit_coords: list[list[float]] = []
    dense_to_units: list[list[tuple[int, float, float]]] = []
    for di, a in enumerate(dense_atoms):
        sp = subword_splits.get(di)
        if sp:
            ul: list[tuple[int, float, float]] = []
            for dx, dy, pw, ph, pops, pco in sp:
                ui = len(unit_kinds)
                unit_kinds.append(0)
                unit_winds.append(a.winding_meta)
                unit_ws.append(max(1e-4, pw))
                unit_hs.append(max(1e-4, ph))
                unit_ops.append(list(pops))
                unit_coords.append(pco)
                ul.append((ui, dx, dy))
            dense_to_units.append(ul)
        else:
            ui = len(unit_kinds)
            unit_kinds.append(dense_kinds[di])
            unit_winds.append(a.winding_meta)
            unit_ws.append(max(1e-4, a.bbox[2] - a.bbox[0]))
            unit_hs.append(max(1e-4, a.bbox[3] - a.bbox[1]))
            ops_b, co_l = flat_pairs[di]
            unit_ops.append(list(ops_b))
            unit_coords.append(co_l)
            dense_to_units.append([(ui, 0.0, 0.0)])

    # 3. Rust JBIG2-safe clustering (with 192 px/em pixel parity & strict area drift <= 1.8%)
    t_cl = time.perf_counter()
    tol_upm = upem * (0.0040 if edition_id == "kfqpc_v1" else (0.0034 if edition_id == "kfqpc_v4" else 0.0032))
    m_kinds, m_winds, m_ws, m_hs, m_ops, m_coords, assignments, ex_hits, ap_hits, jb_rej = (
        midad_native.cluster_atoms_batch(
            unit_kinds, unit_winds, unit_ws, unit_hs, unit_ops, unit_coords,
            upem, float(quant), tol_upm, 0.14, 0.20, 256,
        )
    )
    print(
        f"    [{edition_id}] Rust cluster: {len(unit_kinds)} -> {len(m_kinds)} masters "
        f"(exact={ex_hits}, approx={ap_hits}, jbig2_rejected={jb_rej}) in {time.perf_counter()-t_cl:.1f}s",
        flush=True,
    )

    # 4. Rust parallel corner-preserving Bezier refit (with 192 px/em parity guard)
    t_rf = time.perf_counter()
    refit_tol = max(0.015, min(0.22, upem * 0.00018))
    fitted = midad_native.fast_refit_batch(
        list(zip(m_ops, m_coords)), refit_tol, upem, float(quant)
    )
    master_atoms: list[MagAtom] = []
    for k, wnd, mw, mh, (fops, fco) in zip(m_kinds, m_winds, m_ws, m_hs, fitted):
        cmds = _flat_to_cmds(fops, fco, quant)
        bb = compute_commands_bbox(cmds) if cmds else (0.0, 0.0, mw, mh)
        master_atoms.append(MagAtom(k, wnd, bb, cmds))
    print(
        f"    [{edition_id}] Rust refit done ({len(master_atoms)} masters) in {time.perf_counter()-t_rf:.1f}s",
        flush=True,
    )

    # Build initial per-page glyph -> master ref lists: (mid, ox_tot, oy_tot, sx_pm, sy_pm)
    glyph_master_refs: list[list[list[tuple[int, float, float, int, int]]]] = []
    for pg_list in page_glyph_dense_refs:
        g_out: list[list[tuple[int, float, float, int, int]]] = []
        for arefs in pg_list:
            mrefs: list[tuple[int, float, float, int, int]] = []
            for di, ox, oy in arefs:
                for ui, dx, dy in dense_to_units[di]:
                    mid, sx_pm, sy_pm = assignments[ui]
                    mrefs.append((mid, ox + dx, oy + dy, sx_pm, sy_pm))
            g_out.append(mrefs)
        glyph_master_refs.append(g_out)

    # Clear hb_fonts via gc so TTF blobs release before XOR checking
    import gc
    gc.collect()

    # 4.5 Sacred-Text Whole-Glyph Anti-Drift Guard (chunked per 3,000 glyphs to keep RAM < 1 GB):
    # Any glyph exceeding 0.030% core pixel error or failing Euler parity is demoted to exact untouched raw atoms.
    t_gd = time.perf_counter()
    master_flat_cache: list[tuple[bytes, list[float]]] = [_cmds_to_flat(ma.commands) for ma in master_atoms]

    def _transform_flat(ops_b: bytes, coords: list[float], sx: float, sy: float, ox: float, oy: float) -> tuple[bytes, list[float]]:
        tc = [
            coords[i] * sx + ox if (i & 1) == 0 else coords[i] * sy + oy
            for i in range(len(coords))
        ]
        return ops_b, tc

    checked_cnt = 0
    demoted_glyphs = 0
    demote_exact_map: dict[int, int] = {}
    batch_items: list = []
    batch_coords: list[tuple[int, int]] = []

    def _flush_verify_batch() -> None:
        nonlocal checked_cnt, demoted_glyphs
        if not batch_items:
            return
        vres = midad_native.verify_raster_xor_batch(batch_items, 192.0)
        checked_cnt += len(vres)
        for (p_idx, gi), (hard_err, tot_px, e_ok) in zip(batch_coords, vres):
            pct = 100.0 * hard_err / max(1, tot_px)
            if pct > 0.030 or not e_ok:
                demoted_glyphs += 1
                new_mrefs: list[tuple[int, float, float, int, int]] = []
                for di, ox, oy in page_glyph_dense_refs[p_idx][gi]:
                    mid = demote_exact_map.get(di)
                    if mid is None:
                        a = dense_atoms[di]
                        mid = len(master_atoms)
                        master_atoms.append(
                            MagAtom(dense_kinds[di], a.winding_meta, a.bbox, a.commands)
                        )
                        demote_exact_map[di] = mid
                    new_mrefs.append((mid, ox, oy, 1000, 1000))
                glyph_master_refs[p_idx][gi] = new_mrefs
        batch_items.clear()
        batch_coords.clear()

    for p_idx, (_jno, pno, _mp, gmetas, _pgatoms) in enumerate(loaded_pages):
        for gi, (_ngid, _vtag, bb) in enumerate(gmetas):
            raw_cmds = raw_oracles.pop((pno, gi), None)
            if not raw_cmds:
                continue
            mrefs = glyph_master_refs[p_idx][gi]
            if not mrefs:
                continue
            test_flats = [
                _transform_flat(*master_flat_cache[mid], sx_pm * 0.001, sy_pm * 0.001, ox_t, oy_t)
                for mid, ox_t, oy_t, sx_pm, sy_pm in mrefs
            ]
            batch_items.append(([_cmds_to_flat(raw_cmds)], test_flats, list(bb), upem))
            batch_coords.append((p_idx, gi))
            if len(batch_items) >= 3000:
                _flush_verify_batch()
    _flush_verify_batch()
    master_flat_cache.clear()
    raw_oracles.clear()
    gc.collect()
    print(
        f"    [{edition_id}] Sacred Whole-Glyph XOR Guard (<=0.03% & Euler): "
        f"checked={checked_cnt}, auto_demoted_to_exact={demoted_glyphs} ({time.perf_counter()-t_gd:.1f}s)",
        flush=True,
    )

    # 5. Tiering: promote cross-Juz masters (used in >= 3 Juz, capped at 8,000 atoms) -> core_masters
    juz_sets: dict[int, set[int]] = {}
    master_occ: dict[int, int] = {}
    for p_idx, (jno, _pno, _mp, _gm, _ga) in enumerate(loaded_pages):
        for mrefs in glyph_master_refs[p_idx]:
            for mid, _ox, _oy, _sx, _sy in mrefs:
                juz_sets.setdefault(mid, set()).add(jno)
                master_occ[mid] = master_occ.get(mid, 0) + 1

    core_candidates = [mid for mid, js in juz_sets.items() if len(js) >= 3]
    core_candidates.sort(key=lambda mid: (len(juz_sets[mid]), master_occ[mid]), reverse=True)
    core_ids = core_candidates[:8000]
    core_map = {mid: ci for ci, mid in enumerate(core_ids)}
    core_atoms = [master_atoms[mid] for mid in core_ids]

    juz_local_maps: dict[int, dict[int, int]] = {j: {} for j in range(1, 31)}
    juz_local_atoms: dict[int, list[MagAtom]] = {j: [] for j in range(1, 31)}
    for p_idx, (jno, _pno, _mp, _gm, _ga) in enumerate(loaded_pages):
        lmap = juz_local_maps[jno]
        latoms = juz_local_atoms[jno]
        for mrefs in glyph_master_refs[p_idx]:
            for mid, _ox, _oy, _sx, _sy in mrefs:
                if mid not in core_map and mid not in lmap:
                    lmap[mid] = len(latoms)
                    latoms.append(master_atoms[mid])

    # 6. Serialize uncompressed per-page MAG4 + MAP3 + QVL4, train .zdict, pack MJUZ v4
    from .codec_writer import MapGlyphPlacement, MapLine2, MapMarginalia, MapWord2

    juz_page_blobs: dict[int, list[tuple[int, bytes, bytes, bytes]]] = {j: [] for j in range(1, 31)}
    dict_samples: list[bytes] = []
    for p_idx, (jno, pno, mp, gmetas, _ga) in enumerate(loaded_pages):
        lmap = juz_local_maps[jno]
        g_entries: list[MagGlyph2Entry] = []
        refs_out: list[list[Mag3AtomRef]] = []
        for gi, (ngid, vtag, bb) in enumerate(gmetas):
            g_entries.append(MagGlyph2Entry(ngid, vtag, bb, [], None))
            rlist: list[Mag3AtomRef] = []
            for mid, ox_t, oy_t, sx_pm, sy_pm in glyph_master_refs[p_idx][gi]:
                if mid in core_map:
                    rlist.append(Mag3AtomRef(core_map[mid], ox_t, oy_t, is_shared=True, sx_permille=sx_pm, sy_permille=sy_pm))
                else:
                    rlist.append(Mag3AtomRef(lmap[mid], ox_t, oy_t, is_shared=False, sx_permille=sx_pm, sy_permille=sy_pm))
            refs_out.append(rlist)

        mag4_raw = encode_mag4(
            quant, upem, asc, desc, [], g_entries, [],
            atom_refs_override=refs_out, has_external_shared_atoms=True, compress=False,
        )
        lns = [
            MapLine2(
                l["line_number"], l["line_type"], l["is_centered"], l["surah_no"], l["juz_no"], l["hizb_no"],
                l["ink_top"], l["ink_bottom"], l["content_left"], l["content_right"],
                l["first_word_idx"], l["word_count"], l["top_skyline"], l["bottom_skyline"],
            )
            for l in mp["lines"]
        ]
        wds = [
            MapWord2(
                w["surah_no"], w["ayah_no"], w["word_pos"], w["token_type"], w["waqf_code"], w["x"], w["y"],
                text=w["text"], advance=w["advance"], box=w["bbox"],
                first_glyph_idx=w["first_glyph_idx"], glyph_count=w["glyph_count"],
            )
            for w in mp["words"]
        ]
        gls = [
            MapGlyphPlacement(gl["glyph_idx"], gl["x"], gl["y"], gl["char_start"], gl["char_end"], gl["flags"], gl["cluster_letter_count"])
            for gl in mp["glyphs"]
        ]
        mgs = [MapMarginalia(m["kind"], m["unit_no"], m["sub_quarter"], m["anchor_line"], m["surah"], m["ayah"]) for m in mp["marginalia"]]
        map3_raw = encode_map3(
            quant, mp["pageNumber"], mp["pageWidth"], mp["pageHeight"], lns, wds, gls, mgs, word_ref_mode=False, compress=False,
        )
        qvl4_raw = qvl4_by_page.get(pno, b"") if qvl4_by_page is not None else b""
        juz_page_blobs[jno].append((pno, map3_raw, mag4_raw, qvl4_raw))
        if pno % 3 == 0:
            dict_samples.append(mag4_raw[:32768])
            dict_samples.append(map3_raw[:32768])

    zdict = midad_native.train_zstd_dict(dict_samples, 65536) if len(dict_samples) >= 8 else b""
    if zdict:
        (mdir / "atoms.zdict").write_bytes(zdict)

    core_no_dict = encode_mag4(quant, upem, asc, desc, core_atoms, [], [], compress=True, dict_bytes=None)
    core_with_dict = encode_mag4(quant, upem, asc, desc, core_atoms, [], [], compress=True, dict_bytes=zdict) if zdict else core_no_dict
    core_bytes = core_with_dict if len(core_with_dict) < len(core_no_dict) else core_no_dict
    (mdir / "core_masters.midad").write_bytes(core_bytes)
    if old_master_file.exists():
        old_master_file.unlink()

    juz_dir.mkdir(parents=True, exist_ok=True)
    juz_tot = 0
    for jno in range(1, 31):
        items = juz_page_blobs[jno]
        if not items:
            continue
        jb_plain = encode_mjuz_v4(jno, quant, juz_local_atoms[jno], items, dict_bytes=None)
        jb_dict = encode_mjuz_v4(jno, quant, juz_local_atoms[jno], items, dict_bytes=zdict) if zdict else jb_plain
        jb = jb_dict if len(jb_dict) < len(jb_plain) else jb_plain
        (juz_dir / f"juz{jno:02d}.mjuz").write_bytes(jb)
        juz_tot += len(jb)

    total_local = sum(len(v) for v in juz_local_atoms.values())
    meta["format"] = "MIDAD4"
    meta["chunkMode"] = "juz30_tiered"
    meta["coreAtomCount"] = len(core_atoms)
    meta["localAtomCount"] = total_local
    meta["masterAtomCount"] = len(master_atoms)
    meta["subwordSplits"] = len(subword_splits)
    meta["demotedGlyphs"] = demoted_glyphs
    meta["hasQvl4"] = bool(qvl4_by_page)
    meta["sizes"]["coreAtomsBytes"] = len(core_bytes)
    meta["sizes"]["masterAtomsBytes"] = len(core_bytes)
    meta["sizes"]["zdictBytes"] = len(zdict)
    meta["sizes"]["juzTotalBytes"] = juz_tot
    meta["sizes"]["glyphsBytes"] = len(core_bytes)
    meta["sizes"]["pagesBytes"] = juz_tot
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(
        f"  [V4 Done] {edition_id:12s}: core={len(core_bytes)//1024}KB ({len(core_atoms)} atoms), "
        f"zdict={len(zdict)//1024}KB, juz30={juz_tot//1024}KB, "
        f"total={(len(core_bytes)+len(zdict)+juz_tot)/1048576:.2f}MiB in {time.perf_counter()-t0:.1f}s",
        flush=True,
    )
    return meta


def upgrade_all_v4(packs_dir: Path = PACKS_DIR, *, force: bool = False) -> dict:
    t0 = time.perf_counter()
    print("=== MIDAD v4 Pack Upgrader ===", flush=True)

    study_dir = packs_dir / "study"
    study_dir.mkdir(parents=True, exist_ok=True)
    matx_b, matx_meta = build_matx_search_pack()
    (study_dir / "search.matx").write_bytes(matx_b)
    print(f"  [MATX] search.matx -> {len(matx_b)//1024}KB ({matx_meta['ayahs']} ayahs, {matx_meta['roots']} roots)", flush=True)

    wbw_b, wbw_meta = build_mwbw_pack()
    (study_dir / "wbw_en.mwbw").write_bytes(wbw_b)
    print(f"  [MWBW] wbw_en.mwbw -> {len(wbw_b)//1024}KB ({wbw_meta['words']} wbw rows)", flush=True)

    qvl4_map = _extract_qvl4_map_all()
    mushaf_stats = {}
    for eid in ("madani_1441", "kfqpc_v4", "kfqpc_v1"):
        mushaf_stats[eid] = upgrade_juz_mushaf_v4(
            eid,
            packs_dir=packs_dir,
            qvl4_by_page=qvl4_map if eid == "madani_1441" else None,
            force=force,
        )

    from .compile_pack import write_pack_catalog

    cat = write_pack_catalog()
    cat["format"] = "MIDAD4"
    cat["studyPacks"] = {
        "search": {"path": "study/search.matx", **matx_meta},
        "wbwEn": {"path": "study/wbw_en.mwbw", **wbw_meta},
    }
    (packs_dir / "catalog.json").write_text(json.dumps(cat, indent=2, ensure_ascii=False))

    print(f"=== MIDAD v4 Upgrade complete in {time.perf_counter()-t0:.1f}s ===", flush=True)
    return {"matx": matx_meta, "mwbw": wbw_meta, "mushafs": mushaf_stats}


if __name__ == "__main__":
    upgrade_all_v4()
