"""Feather-light universal specimen bundler (`specimens.mspec`, MSPC v1).

Compiles self-contained standalone vector specimens (`MAP3` + `MAG5` + filtered `MAS1`)
for ALL 24 Ayah calligraphy fonts (`Surah 1:5`) and ALL 15 Mushaf editions (`Page 3`, first 3 lines)
into a single Brotli-11 bundle (`<= 250 KB`) so every font/Mushaf preview renders natively via MIDAD
on mobile/web even before optional full packs are downloaded.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .codec_reader import ByteReader, decode_map_any, decode_mar_any, decode_mas1
from .codec_writer import (
    ByteWriter,
    MagAtom,
    MagCutLigature,
    MagGlyph2Entry,
    MagSclxDeltas,
    MapGlyphPlacement,
    MapLine2,
    MapMarginalia,
    MapWord2,
    encode_mas1,
)
from .font_catalog import REPO_ROOT
from .v3_codec import Mag3AtomRef, encode_map3
from .v5_codec import (
    brotli_v5_compress,
    brotli_v5_decompress,
    decode_mblk5,
    encode_mag5,
    read_mtx5_plane,
)
from .v5_packer import _parse_mag3_or_4_full

PACKS_DIR = REPO_ROOT / "packs"
MSPEC_VERSION = 1
SPECIMEN_AYAH = (1, 5)
SPECIMEN_MUSHAF_PAGE = 3
SPECIMEN_MUSHAF_MAX_LINES = 3


def _parse_mag_full_any(data: bytes, dict_bytes: bytes | None = None) -> dict:
    """Losslessly parse MAG3, MAG4, or MAG5 preserving atom refs, affine scales, sclx, and cuts."""
    if data[:4] != b"MAG5":
        return _parse_mag3_or_4_full(data, dict_bytes=dict_bytes)

    r = ByteReader(data)
    if r.magic() != "MAG5":
        raise ValueError("Expected MAG5")
    ver = r.u16()
    if ver != 5:
        raise ValueError(f"Unsupported MAG5 version {ver}")
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    has_sclx = bool(flags & 1)
    is_comp = bool(flags & 2)
    has_affine = bool(flags & 8)
    if is_comp:
        _raw_len = r.u32()
        br = ByteReader(brotli_v5_decompress(r.data[r.pos :]))
    else:
        br = r

    upem = br.f32()
    asc = br.f32()
    desc = br.f32()
    atom_cnt = br.u32()
    glyph_cnt = br.u32()
    cut_cnt = br.u32()

    atoms: list[MagAtom] = []
    if atom_cnt > 0:
        kinds = [br.u8() for _ in range(atom_cnt)]
        winds = [br.u8() for _ in range(atom_cnt)]
        bbs_t = [[br.zigzag() * inv_q for _ in range(atom_cnt)] for _ in range(4)]
        acmds = read_mtx5_plane(br, atom_cnt, quant)
        for i in range(atom_cnt):
            atoms.append(
                MagAtom(
                    kind=kinds[i],
                    winding_meta=winds[i],
                    bbox=(bbs_t[0][i], bbs_t[1][i], bbs_t[2][i], bbs_t[3][i]),
                    commands=acmds[i],
                )
            )

    glyphs: list[MagGlyph2Entry] = []
    glyph_refs: list[list[Mag3AtomRef]] = []
    if glyph_cnt > 0:
        gids: list[int] = []
        cg = 0
        for _ in range(glyph_cnt):
            cg += br.zigzag()
            gids.append(cg)
        vtags = [br.u16() for _ in range(glyph_cnt)]
        g_bbs = [[br.zigzag() * inv_q for _ in range(glyph_cnt)] for _ in range(4)]
        ref_counts = [br.varint() for _ in range(glyph_cnt)]
        tot_refs = sum(ref_counts)
        raw_ids = [br.varint() for _ in range(tot_refs)]
        raw_ox = [br.zigzag() * inv_q for _ in range(tot_refs)]
        raw_oy = [br.zigzag() * inv_q for _ in range(tot_refs)]
        raw_sx = [1000 + br.zigzag() for _ in range(tot_refs)] if has_affine else [1000] * tot_refs
        raw_sy = [1000 + br.zigzag() for _ in range(tot_refs)] if has_affine else [1000] * tot_refs

        sclx_list: list[MagSclxDeltas | None] = [None] * glyph_cnt
        if has_sclx:
            sflags = [br.u8() for _ in range(glyph_cnt)]
            for i, sf in enumerate(sflags):
                if sf:
                    a50 = br.zigzag() * inv_q
                    a100 = br.zigzag() * inv_q
                    a200 = br.zigzag() * inv_q
                    npts = br.varint()
                    d50 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
                    d200 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
                    sclx_list[i] = MagSclxDeltas(a50, a100, a200, d50, d200)

        rp = 0
        for i in range(glyph_cnt):
            rc = ref_counts[i]
            rlist: list[Mag3AtomRef] = []
            for _ in range(rc):
                rv = raw_ids[rp]
                rlist.append(
                    Mag3AtomRef(
                        atom_idx=rv >> 1,
                        offset_x=raw_ox[rp],
                        offset_y=raw_oy[rp],
                        is_shared=bool(rv & 1),
                        sx_permille=raw_sx[rp],
                        sy_permille=raw_sy[rp],
                    )
                )
                rp += 1
            glyph_refs.append(rlist)
            glyphs.append(
                MagGlyph2Entry(
                    native_gid=gids[i],
                    variant_tag=vtags[i],
                    bbox=(g_bbs[0][i], g_bbs[1][i], g_bbs[2][i], g_bbs[3][i]),
                    atom_refs=[],
                    sclx_deltas=sclx_list[i],
                )
            )

    cuts: dict[int, MagCutLigature] = {}
    if cut_cnt > 0:
        cg_idxs = [br.varint() for _ in range(cut_cnt)]
        pcnts = [br.u8() for _ in range(cut_cnt)]
        tot_p = sum(pcnts)
        for _ in range(4 * tot_p):
            br.zigzag()
        p_cmds = read_mtx5_plane(br, tot_p, quant)
        p_cur = 0
        for ci in range(cut_cnt):
            pc = pcnts[ci]
            cuts[cg_idxs[ci]] = MagCutLigature(glyph_index=cg_idxs[ci], pieces=p_cmds[p_cur : p_cur + pc])
            p_cur += pc

    return {
        "ver": ver,
        "quant": quant,
        "upem": upem,
        "asc": asc,
        "desc": desc,
        "atoms": atoms,
        "glyphs": glyphs,
        "glyph_refs": glyph_refs,
        "cuts": cuts,
    }


def _decode_mar_slice(data: bytes) -> list[dict]:
    """Decode MBLK5 Class B uncompressed MAR slice matching `MidadPackCodec.decodeMarSliceUncompressed`."""
    c = ByteReader(data)
    quant = c.u16()
    inv_q = 1.0 / quant
    n = c.u32()
    texts = [c.read_str() for _ in range(n)]
    bbs = [[c.zigzag() * inv_q for _ in range(n)] for _ in range(4)]
    advs = [c.zigzag() * inv_q for _ in range(n)]
    elasts = [c.u8() for _ in range(n)]
    scnts = [c.varint() for _ in range(n)]
    tot_steps = sum(scnts)
    masks = [c.u8() for _ in range(tot_steps)]
    gidxs = []
    cg = 0
    for _ in range(tot_steps):
        cg += c.zigzag()
        gidxs.append(cg)
    x_advs = [c.zigzag() * inv_q if (m & 1) else 0.0 for m in masks]
    x_offs = [c.zigzag() * inv_q if (m & 2) else 0.0 for m in masks]
    y_offs = [c.zigzag() * inv_q if (m & 4) else 0.0 for m in masks]
    cstarts = [c.u8() for _ in range(tot_steps)]
    clens = [c.u8() for _ in range(tot_steps)]
    clusters = [c.u8() for _ in range(tot_steps)]

    out: list[dict] = []
    sp = 0
    for i in range(n):
        steps = []
        for _ in range(scnts[i]):
            cs = cstarts[sp]
            steps.append(
                {
                    "glyph_idx": gidxs[sp],
                    "x_advance": x_advs[sp],
                    "x_offset": x_offs[sp],
                    "y_offset": y_offs[sp],
                    "char_start": cs,
                    "char_end": cs + clens[sp],
                    "flags": (masks[sp] >> 3) & 0x1F,
                    "cluster_letter_count": clusters[sp],
                }
            )
            sp += 1
        out.append(
            {
                "text": texts[i],
                "bbox": (bbs[0][i], bbs[1][i], bbs[2][i], bbs[3][i]),
                "advance": advs[i],
                "elasticity": elasts[i],
                "steps": steps,
            }
        )
    return out


def _slice_standalone_mag5(
    parsed_mag: dict,
    used_glyph_indices: list[int],
    shared_atoms: list[MagAtom] | None = None,
    local_atoms_override: list[MagAtom] | None = None,
) -> tuple[bytes, dict[int, int]]:
    """Slice ONLY `used_glyph_indices` + their referenced atoms into a self-contained uncompressed `MAG5`."""
    quant = parsed_mag["quant"]
    upem = parsed_mag["upem"]
    asc = parsed_mag["asc"]
    desc = parsed_mag["desc"]
    src_local_atoms: list[MagAtom] = parsed_mag["atoms"] if parsed_mag["atoms"] else (local_atoms_override or [])
    src_shared_atoms: list[MagAtom] = shared_atoms or []
    src_glyphs: list[MagGlyph2Entry] = parsed_mag["glyphs"]
    src_grefs: list[list[Mag3AtomRef]] = parsed_mag["glyph_refs"]
    src_cuts: dict[int, MagCutLigature] = parsed_mag["cuts"]

    g_remap: dict[int, int] = {}
    ordered_old_g: list[int] = []
    for og in used_glyph_indices:
        if og not in g_remap:
            g_remap[og] = len(ordered_old_g)
            ordered_old_g.append(og)

    a_remap: dict[tuple[bool, int], int] = {}
    out_atoms: list[MagAtom] = []
    out_glyphs: list[MagGlyph2Entry] = []
    out_grefs: list[list[Mag3AtomRef]] = []
    out_cuts: list[MagCutLigature] = []

    for new_gi, old_gi in enumerate(ordered_old_g):
        out_glyphs.append(src_glyphs[old_gi])
        rlist: list[Mag3AtomRef] = []
        for ref in src_grefs[old_gi]:
            key = (ref.is_shared, ref.atom_idx)
            na = a_remap.get(key)
            if na is None:
                na = len(out_atoms)
                a_remap[key] = na
                pool = src_shared_atoms if ref.is_shared else src_local_atoms
                out_atoms.append(pool[ref.atom_idx])
            rlist.append(
                Mag3AtomRef(na, ref.offset_x, ref.offset_y, False, ref.sx_permille, ref.sy_permille)
            )
        out_grefs.append(rlist)
        if old_gi in src_cuts:
            c_src = src_cuts[old_gi]
            out_cuts.append(MagCutLigature(glyph_index=new_gi, pieces=c_src.pieces))

    mag5_bytes = encode_mag5(
        quant,
        upem,
        asc,
        desc,
        out_atoms,
        out_glyphs,
        out_cuts,
        atom_refs_override=out_grefs,
        has_external_shared_atoms=False,
        compress=False,
    )
    return mag5_bytes, g_remap


def _crop_mushaf_page_specimen(
    words_in: list[dict],
    lines_in: list[dict],
    placed_in: list[dict],
    parsed_mag: dict,
    quant: int,
    page_no: int,
    max_lines: int = SPECIMEN_MUSHAF_MAX_LINES,
    shared_atoms: list[MagAtom] | None = None,
    local_atoms_override: list[MagAtom] | None = None,
) -> tuple[bytes, bytes, set[tuple[int, int, int]]]:
    """Keep the top `max_lines` lines (preserving full lines) and pack self-contained `MAP3` + `MAG5`."""
    kept_lines: list[dict] = []
    non_empty_seen = 0
    for ln in lines_in:
        if ln["word_count"] > 0 or ln["line_type"] != 0:
            non_empty_seen += 1
        kept_lines.append(ln)
        if non_empty_seen >= max_lines:
            break

    kept_words: list[MapWord2] = []
    kept_glyphs_tmp: list[MapGlyphPlacement] = []
    used_old_g: list[int] = []
    span_keys: set[tuple[int, int, int]] = set()
    out_lines: list[MapLine2] = []

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    for ln_idx, ln in enumerate(kept_lines):
        fw_out = len(kept_words)
        fw_in = ln["first_word_idx"]
        wc_in = ln["word_count"]
        for wi in range(fw_in, fw_in + wc_in):
            w = words_in[wi]
            span_keys.add((w["surah_no"], w["ayah_no"], w["word_pos"]))
            fg_out = len(kept_glyphs_tmp)
            fg_in = w["first_glyph_idx"]
            gc_in = w["glyph_count"]
            for gi in range(fg_in, fg_in + gc_in):
                gp = placed_in[gi]
                used_old_g.append(gp["glyph_idx"])
                kept_glyphs_tmp.append(
                    MapGlyphPlacement(
                        glyph_idx=gp["glyph_idx"],
                        x=gp["x"],
                        y=gp["y"],
                        char_start=gp["char_start"],
                        char_end=gp["char_end"],
                        flags=gp.get("flags", 0),
                        cluster_letter_count=gp.get("cluster_letter_count", 1),
                    )
                )
            bb = w["bbox"]
            kept_words.append(
                MapWord2(
                    surah_no=w["surah_no"],
                    ayah_no=w["ayah_no"],
                    word_pos=w["word_pos"],
                    token_type=w["token_type"],
                    waqf_code=w["waqf_code"],
                    x=w["x"],
                    y=w["y"],
                    text=w.get("text", ""),
                    advance=w.get("advance", 0.0),
                    box=bb,
                    first_glyph_idx=fg_out,
                    glyph_count=gc_in,
                    word_variant_idx=0,
                    scale_x_permille=1000,
                )
            )
        min_x = min(min_x, ln["content_left"])
        max_x = max(max_x, ln["content_right"])
        min_y = min(min_y, ln["ink_top"])
        max_y = max(max_y, ln["ink_bottom"])
        out_lines.append(
            MapLine2(
                line_number=ln_idx + 1,
                line_type=ln["line_type"],
                is_centered=ln["is_centered"],
                surah_no=ln["surah_no"],
                juz_no=ln["juz_no"],
                hizb_no=ln["hizb_no"],
                ink_top=ln["ink_top"],
                ink_bottom=ln["ink_bottom"],
                content_left=ln["content_left"],
                content_right=ln["content_right"],
                first_word_idx=fw_out,
                word_count=wc_in,
                top_skyline=ln["top_skyline"],
                bottom_skyline=ln["bottom_skyline"],
            )
        )

    mag5_bytes, g_remap = _slice_standalone_mag5(
        parsed_mag, used_old_g, shared_atoms=shared_atoms, local_atoms_override=local_atoms_override
    )
    remapped_glyphs = [
        MapGlyphPlacement(
            glyph_idx=g_remap[gp.glyph_idx],
            x=gp.x,
            y=gp.y,
            char_start=gp.char_start,
            char_end=gp.char_end,
            flags=gp.flags,
            cluster_letter_count=gp.cluster_letter_count,
        )
        for gp in kept_glyphs_tmp
    ]

    pw = max(10.0, max_x - min_x + 40.0) if max_x > min_x else 1000.0
    ph = max(10.0, max_y + 20.0) if max_y > min_y else 360.0
    map3_bytes = encode_map3(
        quant,
        page_no,
        pw,
        ph,
        out_lines,
        kept_words,
        remapped_glyphs,
        [],
        word_ref_mode=False,
        compress=False,
    )
    return map3_bytes, mag5_bytes, span_keys


def _extract_mushaf_page_raw(mushaf_dir: Path, page_no: int) -> tuple[list[dict], list[dict], list[dict], dict, list[MagAtom] | None, list[MagAtom] | None, list[tuple]]:
    """Decode `page_no` + glyph table + spans from a Mushaf edition's MBLK5 micro-block."""
    meta = json.loads((mushaf_dir / "meta.json").read_text("utf-8"))
    block_size = int(meta.get("blockSize", 4))
    b_idx = ((page_no - 1) // block_size) + 1
    blk = decode_mblk5((mushaf_dir / "blocks" / f"b{b_idx:03d}.mblk").read_bytes())
    mp_raw, mg_raw, _qvl = blk.pages[page_no]

    if blk.edition_class == 0:
        core_path = mushaf_dir / meta.get("coreMastersV5File", "core_masters_v5.midad")
        core_parsed = _parse_mag_full_any(core_path.read_bytes())
        parsed_mag = _parse_mag_full_any(mg_raw)
        shared_atoms = core_parsed["atoms"]
        local_atoms = [
            MagAtom(a.kind, a.winding_meta, a.bbox, a.commands) for a in blk.local_atoms
        ]
        mp = decode_map_any(mp_raw)
        placed = mp["glyphs"]
        words = mp["words"]
        lines = mp["lines"]
        quant = mp["quant"]
    else:
        parsed_mag = _parse_mag_full_any(blk.local_glyph_mag_bytes)
        shared_atoms = None
        local_atoms = None
        uwords = _decode_mar_slice(blk.local_mar_bytes)
        # Decode MAP3 raw word indices directly via v3_codec
        mp = _decode_map3_with_uwords(mp_raw, uwords)
        placed = mp["glyphs"]
        words = mp["words"]
        lines = mp["lines"]
        quant = mp["quant"]

    mas_tuples: list[tuple[int, int, int, int, int, int]] = []
    if blk.local_spans_bytes:
        sc = ByteReader(blk.local_spans_bytes)
        n_sp = sc.u32()
        for _ in range(n_sp):
            mas_tuples.append((sc.u16(), sc.u16(), sc.u8(), sc.u8(), sc.u8(), sc.u8()))
    return words, lines, placed, parsed_mag, shared_atoms, local_atoms, mas_tuples


def _decode_map3_with_uwords(mp_raw: bytes, uwords: list[dict]) -> dict:
    """Decode `MAP3` using a decoded MBLK5 Class B local MAR slice list."""
    from .v3_codec import decode_map3

    return decode_map3(mp_raw, mar_data={"uniqueWords": uwords})


def _build_ayah_specimen(font_dir: Path, packs_dir: Path) -> tuple[str, bytes, bytes, set[tuple[int, int, int]]]:
    """Extract Surah 1:5 (`SPECIMEN_AYAH`) as standalone self-contained `MAP3` + `MAG5`."""
    meta = json.loads((font_dir / "meta.json").read_text("utf-8"))
    script_code = str(meta.get("scriptCode", "uthmani"))
    shared_mushaf = meta.get("sharedGlyphsMushaf")
    target_s, target_a = SPECIMEN_AYAH

    if shared_mushaf:
        mushaf_dir = packs_dir / "mushaf" / shared_mushaf
        words, _lines, placed, parsed_mag, shared_atoms, local_atoms, _mas = _extract_mushaf_page_raw(mushaf_dir, 1)
        filtered_words = [w for w in words if w["surah_no"] == target_s and w["ayah_no"] == target_a]
        # Build a single synthetic RTL line matching those exact Mushaf words
        kept_words: list[MapWord2] = []
        kept_placed: list[MapGlyphPlacement] = []
        used_g: list[int] = []
        span_keys: set[tuple[int, int, int]] = set()
        min_x, min_y = float("inf"), float("inf")
        max_x, max_y = float("-inf"), float("-inf")
        for wi, w in enumerate(filtered_words):
            span_keys.add((w["surah_no"], w["ayah_no"], w["word_pos"]))
            fg_out = len(kept_placed)
            fg_in = w["first_glyph_idx"]
            gc_in = w["glyph_count"]
            for gi in range(fg_in, fg_in + gc_in):
                gp = placed[gi]
                used_g.append(gp["glyph_idx"])
                kept_placed.append(
                    MapGlyphPlacement(
                        gp["glyph_idx"], gp["x"], gp["y"],
                        gp["char_start"], gp["char_end"], gp.get("flags", 0), gp.get("cluster_letter_count", 1),
                    )
                )
            bb = w["bbox"]
            min_x = min(min_x, bb[0], w["x"])
            max_x = max(max_x, bb[2], w["x"] + w.get("advance", 0.0))
            min_y = min(min_y, bb[1])
            max_y = max(max_y, bb[3])
            kept_words.append(
                MapWord2(
                    surah_no=w["surah_no"],
                    ayah_no=w["ayah_no"],
                    word_pos=w["word_pos"],
                    token_type=w["token_type"],
                    waqf_code=w["waqf_code"],
                    x=w["x"],
                    y=w["y"],
                    word_variant_idx=0,
                    scale_x_permille=1000,
                    text=w.get("text", ""),
                    advance=w.get("advance", 0.0),
                    box=bb,
                    first_glyph_idx=fg_out,
                    glyph_count=gc_in,
                )
            )
        mag5_bytes, g_remap = _slice_standalone_mag5(
            parsed_mag, used_g, shared_atoms=shared_atoms, local_atoms_override=local_atoms
        )
        remapped_placed = [
            MapGlyphPlacement(
                g_remap[gp.glyph_idx], gp.x, gp.y, gp.char_start, gp.char_end, gp.flags, gp.cluster_letter_count
            )
            for gp in kept_placed
        ]
        line = MapLine2(
            1, 0, True, target_s, 1, 1, min_y, max_y, min_x, max_x,
            0, len(kept_words), [min_y] * 16, [max_y] * 16,
        )
        map3_bytes = encode_map3(
            parsed_mag["quant"], 1, max(10.0, max_x - min_x + 40.0), max(10.0, max_y - min_y + 20.0),
            [line], kept_words, remapped_placed, [], word_ref_mode=False, compress=False,
        )
        return script_code, map3_bytes, mag5_bytes, span_keys

    # Standard Ayah pack (`MAG3` + `MAR3`)
    mar = decode_mar_any((font_dir / "runs.midad").read_bytes())
    parsed_mag = _parse_mag_full_any((font_dir / "glyphs.midad").read_bytes())
    upem = parsed_mag["upem"]
    asc = parsed_mag["asc"]
    desc = parsed_mag["desc"]
    quant = parsed_mag["quant"]
    uwords = mar["uniqueWords"]

    target_run = next((ar for ar in mar["ayahs"] if ar["surah"] == target_s and ar["ayah"] == target_a), None)
    if target_run is None:
        raise ValueError(f"Missing ayah {SPECIMEN_AYAH} in {font_dir.name}")

    word_gap = upem * 0.28
    # First measure total RTL run width in font units so coordinates stay positive & compact
    tokens = target_run["tokens"]
    resolved_u = [(uwords[ui], ttype, waqf) for (ui, ttype, waqf) in tokens]
    cur_right = 0.0
    placed_words: list[MapWord2] = []
    placed_glyphs_tmp: list[MapGlyphPlacement] = []
    used_g: list[int] = []
    span_keys: set[tuple[int, int, int]] = set()
    min_x, min_y = float("inf"), float("inf")
    max_x, max_y = float("-inf"), float("-inf")
    baseline_y = asc

    # Compute full width starting at x_right = total_w so everything sits cleanly in [0, total_w]
    def tok_right_ov(u: dict) -> float:
        return max(0.0, u["bbox"][2] - u["advance"])

    def tok_left_ov(u: dict) -> float:
        return max(0.0, -u["bbox"][0])

    row_w = tok_right_ov(resolved_u[0][0]) + tok_left_ov(resolved_u[-1][0])
    for idx, (uw, _tt, _wf) in enumerate(resolved_u):
        adv = max(4.0, uw["advance"])
        row_w += adv
        if idx > 0:
            prev_u = resolved_u[idx - 1][0]
            gap = max(word_gap, tok_left_ov(prev_u) + tok_right_ov(uw) + word_gap * 0.45)
            row_w += gap

    cur_right = row_w - tok_right_ov(resolved_u[0][0])
    for idx, (uw, ttype, waqf) in enumerate(resolved_u):
        if idx > 0:
            prev_u = resolved_u[idx - 1][0]
            gap = max(word_gap, tok_left_ov(prev_u) + tok_right_ov(uw) + word_gap * 0.45)
            cur_right -= gap
        adv = max(4.0, uw["advance"])
        wx = cur_right - adv
        wy = baseline_y
        cur_right -= adv

        wpos = idx + 1
        if ttype == 0:
            span_keys.add((target_s, target_a, wpos))
        fg_out = len(placed_glyphs_tmp)
        pen_x = wx
        for st in uw["steps"]:
            used_g.append(st["glyph_idx"])
            placed_glyphs_tmp.append(
                MapGlyphPlacement(
                    glyph_idx=st["glyph_idx"],
                    x=pen_x + st["x_offset"],
                    y=wy - st["y_offset"],
                    char_start=st["char_start"],
                    char_end=st["char_end"],
                    flags=st.get("flags", 0),
                    cluster_letter_count=st.get("cluster_letter_count", 1),
                )
            )
            pen_x += st["x_advance"]

        ubb = uw["bbox"]
        wbox = (wx + ubb[0], wy + ubb[1], wx + ubb[2], wy + ubb[3])
        min_x = min(min_x, wbox[0], wx)
        max_x = max(max_x, wbox[2], wx + adv)
        min_y = min(min_y, wbox[1], 0.0)
        max_y = max(max_y, wbox[3], asc - desc)
        placed_words.append(
            MapWord2(
                surah_no=target_s,
                ayah_no=target_a,
                word_pos=wpos,
                token_type=ttype,
                waqf_code=waqf,
                x=wx,
                y=wy,
                text=uw["text"],
                advance=adv,
                box=wbox,
                first_glyph_idx=fg_out,
                glyph_count=len(uw["steps"]),
                word_variant_idx=0,
                scale_x_permille=1000,
            )
        )

    mag5_bytes, g_remap = _slice_standalone_mag5(parsed_mag, used_g)
    remapped_placed = [
        MapGlyphPlacement(
            g_remap[gp.glyph_idx], gp.x, gp.y, gp.char_start, gp.char_end, gp.flags, gp.cluster_letter_count
        )
        for gp in placed_glyphs_tmp
    ]
    line = MapLine2(
        1, 0, True, target_s, 1, 1, min_y, max_y, min_x, max_x,
        0, len(placed_words), [min_y] * 16, [max_y] * 16,
    )
    map_quant = max(1, min(quant, 10))
    map3_bytes = encode_map3(
        map_quant, 1, max(10.0, max_x - min_x + 40.0), max(10.0, max_y - min_y + 20.0),
        [line], placed_words, remapped_placed, [], word_ref_mode=False, compress=False,
    )
    return script_code, map3_bytes, mag5_bytes, span_keys


def _collect_filtered_tajweed(
    source_dirs: list[Path],
    wanted_keys: set[tuple[int, int, int]],
    fallback_tuples: list[tuple[int, int, int, int, int, int]],
) -> dict[tuple[int, int, int], list[tuple[int, int, int]]]:
    """Collect deduplicated `(char_start, char_end, rule_id)` Tajweed spans for `wanted_keys`."""
    out: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for d in source_dirs:
        sp_path = d / "spans.midad"
        if not sp_path.exists():
            continue
        mas = decode_mas1(sp_path.read_bytes())
        groups = mas["groups"]
        for k in wanted_keys:
            if k not in out and k in groups:
                out[k] = list(groups[k])
    for (s, a, wp, cs, ce, rid) in fallback_tuples:
        k = (s, a, wp)
        if k in wanted_keys:
            out.setdefault(k, [])
            tup = (cs, ce, rid)
            if tup not in out[k]:
                out[k].append(tup)
    return out


def build_specimens_pack(
    packs_dir: Path = PACKS_DIR,
    out_path: Path | None = None,
) -> tuple[bytes, dict]:
    """Compile all 24 Ayah fonts + 15 Mushaf editions into `ornaments/specimens.mspec` (`MSPC` v1)."""
    t0 = time.perf_counter()
    if out_path is None:
        out_path = packs_dir / "ornaments" / "specimens.mspec"

    entries: list[tuple[int, str, str, bytes, bytes]] = []  # (kind, id, scriptCode, map3, mag5)
    script_keys: dict[str, set[tuple[int, int, int]]] = {}
    script_sources: dict[str, list[Path]] = {}
    script_fallback_tuples: dict[str, list[tuple[int, int, int, int, int, int]]] = {}

    for font_dir in sorted((packs_dir / "ayah").iterdir()):
        if not font_dir.is_dir():
            continue
        script_code, map3_b, mag5_b, span_keys = _build_ayah_specimen(font_dir, packs_dir)
        entries.append((0, font_dir.name, script_code, map3_b, mag5_b))
        script_keys.setdefault(script_code, set()).update(span_keys)
        script_sources.setdefault(script_code, []).append(font_dir)

    for mushaf_dir in sorted((packs_dir / "mushaf").iterdir()):
        if not mushaf_dir.is_dir():
            continue
        meta = json.loads((mushaf_dir / "meta.json").read_text("utf-8"))
        script_code = str(meta.get("scriptCode", "uthmani"))
        words, lines, placed, parsed_mag, shared_atoms, local_atoms, mas_tuples = _extract_mushaf_page_raw(
            mushaf_dir, SPECIMEN_MUSHAF_PAGE
        )
        map3_b, mag5_b, span_keys = _crop_mushaf_page_specimen(
            words, lines, placed, parsed_mag, parsed_mag["quant"], SPECIMEN_MUSHAF_PAGE,
            max_lines=SPECIMEN_MUSHAF_MAX_LINES, shared_atoms=shared_atoms, local_atoms_override=local_atoms,
        )
        entries.append((1, mushaf_dir.name, script_code, map3_b, mag5_b))
        script_keys.setdefault(script_code, set()).update(span_keys)
        script_sources.setdefault(script_code, []).append(mushaf_dir)
        if mas_tuples:
            script_fallback_tuples.setdefault(script_code, []).extend(mas_tuples)

    taj_entries: list[tuple[str, bytes]] = []
    for sc in sorted(script_keys.keys()):
        merged = _collect_filtered_tajweed(
            script_sources.get(sc, []),
            script_keys[sc],
            script_fallback_tuples.get(sc, []),
        )
        if merged:
            groups = [(k[0], k[1], k[2], merged[k]) for k in sorted(merged.keys())]
            taj_entries.append((sc, encode_mas1(sc, "", groups)))

    body = ByteWriter()
    body.u16(len(entries))
    for kind, eid, sc, map_b, mag_b in entries:
        body.u8(kind)
        body.write_str(eid)
        body.write_str(sc)
        body.u32(len(map_b))
        body.buf.extend(map_b)
        body.u32(len(mag_b))
        body.buf.extend(mag_b)

    body.u16(len(taj_entries))
    for sc, mas_b in taj_entries:
        body.write_str(sc)
        body.u32(len(mas_b))
        body.buf.extend(mas_b)

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MSPC")
    hdr.u16(MSPEC_VERSION)
    hdr.u8(1)  # flags bit 0 = Brotli-11
    hdr.u32(len(raw))
    hdr.buf.extend(brotli_v5_compress(raw))
    blob = hdr.finish()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    summary = {
        "entries": len(entries),
        "ayahCount": sum(1 for e in entries if e[0] == 0),
        "mushafCount": sum(1 for e in entries if e[0] == 1),
        "tajweedScripts": len(taj_entries),
        "rawBytes": len(raw),
        "compressedBytes": len(blob),
        "elapsedSec": round(time.perf_counter() - t0, 3),
        "outPath": str(out_path),
    }
    return blob, summary


@dataclass
class DecodedSpecimen:
    kind: int
    specimen_id: str
    script_code: str
    map_bytes: bytes
    mag_bytes: bytes


def decode_specimens_pack(data: bytes) -> dict:
    """Decode `MSPC` v1 universal specimens bundle for verification and tooling."""
    r = ByteReader(data)
    if r.magic() != "MSPC":
        raise ValueError("Not an MSPC pack")
    ver = r.u16()
    if ver != MSPEC_VERSION:
        raise ValueError(f"Unsupported MSPC version {ver}")
    flags = r.u8()
    raw_len = r.u32()
    raw = brotli_v5_decompress(r.data[r.pos :]) if (flags & 1) else r.data[r.pos :]
    assert len(raw) == raw_len

    c = ByteReader(raw)
    cnt = c.u16()
    specimens: list[DecodedSpecimen] = []
    for _ in range(cnt):
        kind = c.u8()
        eid = c.read_str()
        sc = c.read_str()
        ml = c.u32()
        mp_b = c.data[c.pos : c.pos + ml]
        c.pos += ml
        gl = c.u32()
        mg_b = c.data[c.pos : c.pos + gl]
        c.pos += gl
        specimens.append(DecodedSpecimen(kind, eid, sc, mp_b, mg_b))

    t_cnt = c.u16()
    tajweed: dict[str, bytes] = {}
    for _ in range(t_cnt):
        sc = c.read_str()
        tl = c.u32()
        mas_b = c.data[c.pos : c.pos + tl]
        c.pos += tl
        tajweed[sc] = mas_b

    return {"version": ver, "specimens": specimens, "tajweed": tajweed}


if __name__ == "__main__":
    _blob, info = build_specimens_pack()
    print(json.dumps(info, indent=2))
