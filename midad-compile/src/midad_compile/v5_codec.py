"""MIDAD v5 Split-Stream, Implied-Midpoint, 4-Page Micro-Block & Rich Study Codecs.

Formats:
- MTX5 / MAG5: WOFF2-style separated coordinate streams (ops, signs+implied, dx_mag, dy_mag)
  with 1st/2nd-order auto-selection, WOFF2 u255 magnitude coding, and Brotli-11 compression.
- MBLK5: Universal 4-page micro-blocks for BOTH Class A/C and Class B Mushafs (self-contained
  block-local runs/glyphs/atoms/spans/QVL4/pages so Page 1 cold open fetches ~40-120 KB total).
- MMOR: Offline Quran morphology & I'rab dictionary pack compressed with Brotli-11.
- MTRF: Offline Surah-indexed Tafsir pack compressed with Brotli-11.
"""

from __future__ import annotations

import sqlite3
import struct
from dataclasses import dataclass
from pathlib import Path

import brotli

from .atom_clusterer import scale_commands
from .codec_reader import (
    ByteReader,
    DecodedAtom,
    DecodedGlyph,
    DecodedMag2,
    _translate_cmds_local,
)
from .codec_writer import (
    MTX_OP_CLOSE,
    MTX_OP_LINE,
    MTX_OP_QUAD,
    MTX_OP_QUAD_IMPLIED,
    ByteWriter,
    MagAtom,
    MagCutLigature,
    MagGlyph2Entry,
    MarUniqueWord2,
    compute_commands_bbox,
)
from .v3_codec import Mag3AtomRef, _split_clean_contours, decode_mag3


def brotli_v5_compress(raw: bytes, quality: int = 11) -> bytes:
    """Compress payload cleanly with Brotli quality 11 (native HTTP `br` & portable WASM/JNI)."""
    return brotli.compress(raw, quality=quality)


def brotli_v5_decompress(data: bytes) -> bytes:
    """Decompress Brotli v5 payload cleanly."""
    return brotli.decompress(data)


def _write_u255(buf: bytearray, v: int) -> None:
    if v < 0:
        raise ValueError(f"u255 requires non-negative value, got {v}")
    if v < 253:
        buf.append(v)
    elif v < 253 + 256:
        buf.append(253)
        buf.append(v - 253)
    elif v < 509 + 256:
        buf.append(254)
        buf.append(v - 509)
    else:
        buf.append(255)
        x = v
        while x >= 0x80:
            buf.append((x & 0x7F) | 0x80)
            x >>= 7
        buf.append(x)


def _read_u255(data: bytes, pos: int) -> tuple[int, int]:
    b0 = data[pos]
    pos += 1
    if b0 < 253:
        return b0, pos
    if b0 == 253:
        return 253 + data[pos], pos + 1
    if b0 == 254:
        return 509 + data[pos], pos + 1
    val = 0
    shift = 0
    while True:
        b = data[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            return val, pos
        shift += 7


def _encode_mtx5_mode(cmd_lists: list[list[tuple]], quant: int, second_order: bool) -> bytes:
    contour_counts: list[int] = []
    op_counts: list[int] = []
    ops_all: list[int] = []
    signs: list[int] = []
    adx: list[int] = []
    ady: list[int] = []

    for cmds in cmd_lists:
        contours = _split_clean_contours(cmds)
        contour_counts.append(len(contours))
        px_prev, py_prev = 0, 0
        for contour in contours:
            sx = int(round(float(contour[0][1]) * quant))
            sy = int(round(float(contour[0][2]) * quant))
            dx0 = sx - px_prev
            dy0 = sy - py_prev
            signs.append((1 if dx0 < 0 else 0) | (2 if dy0 < 0 else 0))
            adx.append(abs(dx0))
            ady.append(abs(dy0))

            body = contour[1:]
            if not body or body[-1][0] != "Z":
                body = [*body, ("Z",)]
            op_counts.append(len(body))
            px, py = sx, sy
            vx, vy = 0, 0
            n = len(body)
            for i, cmd in enumerate(body):
                op = cmd[0]
                if op == "L":
                    ex = int(round(float(cmd[1]) * quant))
                    ey = int(round(float(cmd[2]) * quant))
                    predx, predy = (px + vx, py + vy) if second_order else (px, py)
                    dx, dy = ex - predx, ey - predy
                    ops_all.append(MTX_OP_LINE)
                    signs.append((1 if dx < 0 else 0) | (2 if dy < 0 else 0))
                    adx.append(abs(dx))
                    ady.append(abs(dy))
                    vx, vy = ex - px, ey - py
                    px, py = ex, ey
                elif op == "Q":
                    cx = int(round(float(cmd[1]) * quant))
                    cy = int(round(float(cmd[2]) * quant))
                    ex = int(round(float(cmd[3]) * quant))
                    ey = int(round(float(cmd[4]) * quant))
                    implied = False
                    if i + 1 < n and body[i + 1][0] == "Q":
                        ncx = int(round(float(body[i + 1][1]) * quant))
                        ncy = int(round(float(body[i + 1][2]) * quant))
                        if quant < 2:
                            implied = (2 * ex == cx + ncx) and (2 * ey == cy + ncy)
                        else:
                            implied = (
                                abs(float(cmd[3]) * quant - 0.5 * (cx + ncx)) <= 0.5001
                                and abs(float(cmd[4]) * quant - 0.5 * (cy + ncy)) <= 0.5001
                            )
                    predx, predy = (px + vx, py + vy) if second_order else (px, py)
                    dx, dy = cx - predx, cy - predy
                    signs.append((1 if dx < 0 else 0) | (2 if dy < 0 else 0))
                    adx.append(abs(dx))
                    ady.append(abs(dy))
                    vx, vy = cx - px, cy - py
                    px, py = cx, cy
                    if implied:
                        ops_all.append(MTX_OP_QUAD_IMPLIED)
                    else:
                        ops_all.append(MTX_OP_QUAD)
                        predx, predy = (px + vx, py + vy) if second_order else (px, py)
                        dx2, dy2 = ex - predx, ey - predy
                        signs.append((1 if dx2 < 0 else 0) | (2 if dy2 < 0 else 0))
                        adx.append(abs(dx2))
                        ady.append(abs(dy2))
                        vx, vy = ex - px, ey - py
                        px, py = ex, ey
                elif op == "C":
                    cx = int(round(0.5 * (float(cmd[1]) + float(cmd[3])) * quant))
                    cy = int(round(0.5 * (float(cmd[2]) + float(cmd[4])) * quant))
                    ex = int(round(float(cmd[5]) * quant))
                    ey = int(round(float(cmd[6]) * quant))
                    ops_all.append(MTX_OP_QUAD)
                    for tx, ty in ((cx, cy), (ex, ey)):
                        predx, predy = (px + vx, py + vy) if second_order else (px, py)
                        dx, dy = tx - predx, ty - predy
                        signs.append((1 if dx < 0 else 0) | (2 if dy < 0 else 0))
                        adx.append(abs(dx))
                        ady.append(abs(dy))
                        vx, vy = tx - px, ty - py
                        px, py = tx, ty
                elif op == "Z":
                    ops_all.append(MTX_OP_CLOSE)
            px_prev, py_prev = px, py

    op_bytes = bytearray((len(ops_all) + 3) // 4)
    for k, ov in enumerate(ops_all):
        op_bytes[k >> 2] |= (ov & 3) << ((k & 3) * 2)

    sign_bytes = bytearray((len(signs) + 3) // 4)
    for k, sv in enumerate(signs):
        sign_bytes[k >> 2] |= (sv & 3) << ((k & 3) * 2)

    dx_buf = bytearray()
    for v in adx:
        _write_u255(dx_buf, v)
    dy_buf = bytearray()
    for v in ady:
        _write_u255(dy_buf, v)

    w = ByteWriter()
    w.u8(1 if second_order else 0)
    for cc in contour_counts:
        w.varint(cc)
    for oc in op_counts:
        w.varint(oc)
    w.varint(len(ops_all))
    w.buf.extend(op_bytes)
    w.varint(len(signs))
    w.buf.extend(sign_bytes)
    w.varint(len(dx_buf))
    w.buf.extend(dx_buf)
    w.varint(len(dy_buf))
    w.buf.extend(dy_buf)
    return w.finish()


def write_mtx5_plane(w: ByteWriter, cmd_lists: list[list[tuple]], quant: int, auto_pick: bool = True) -> None:
    """Encode N outlines via WOFF2 split-streams (ops + signs + abs_dx + abs_dy), picking smaller predictor."""
    p1 = _encode_mtx5_mode(cmd_lists, quant, second_order=False)
    if auto_pick and cmd_lists:
        p2 = _encode_mtx5_mode(cmd_lists, quant, second_order=True)
        # Pick whichever compresses smaller under fast Brotli-5 heuristic (identical exact reconstruction!)
        if len(brotli.compress(p2, quality=5)) < len(brotli.compress(p1, quality=5)):
            w.buf.extend(p2)
            return
    w.buf.extend(p1)


def read_mtx5_plane(r: ByteReader, count: int, quant: int) -> list[list[tuple]]:
    """Decode N outlines from MTX5 split-stream plane cleanly."""
    if count <= 0:
        return []
    inv_q = 1.0 / quant
    second_order = (r.u8() & 1) != 0
    contour_counts = [r.varint() for _ in range(count)]
    tot_contours = sum(contour_counts)
    op_counts = [r.varint() for _ in range(tot_contours)]

    n_ops = r.varint()
    n_op_bytes = (n_ops + 3) // 4
    op_bytes = r.data[r.pos : r.pos + n_op_bytes]
    r.pos += n_op_bytes

    n_pts = r.varint()
    n_sign_bytes = (n_pts + 3) // 4
    sign_bytes = r.data[r.pos : r.pos + n_sign_bytes]
    r.pos += n_sign_bytes

    dx_len = r.varint()
    dx_end = r.pos + dx_len
    dx_vals: list[int] = []
    pos = r.pos
    for i in range(n_pts):
        mag, pos = _read_u255(r.data, pos)
        sv = (sign_bytes[i >> 2] >> ((i & 3) * 2)) & 3
        dx_vals.append(-mag if (sv & 1) else mag)
    r.pos = dx_end

    dy_len = r.varint()
    dy_end = r.pos + dy_len
    dy_vals: list[int] = []
    pos = r.pos
    for i in range(n_pts):
        mag, pos = _read_u255(r.data, pos)
        sv = (sign_bytes[i >> 2] >> ((i & 3) * 2)) & 3
        dy_vals.append(-mag if (sv & 2) else mag)
    r.pos = dy_end

    out: list[list[tuple]] = []
    c_idx = 0
    op_cursor = 0
    pt_cursor = 0

    for cc in contour_counts:
        cmds: list[tuple] = []
        px_prev, py_prev = 0, 0
        for _ in range(cc):
            oc = op_counts[c_idx]
            c_idx += 1
            sx = px_prev + dx_vals[pt_cursor]
            sy = py_prev + dy_vals[pt_cursor]
            pt_cursor += 1
            cmds.append(("M", sx * inv_q, sy * inv_q))

            px, py = sx, sy
            vx, vy = 0, 0
            seg_ops: list[int] = []
            seg_ctrls: list[tuple[int, int]] = []
            seg_ends: list[tuple[int, int] | None] = []

            for _ in range(oc):
                ov = (op_bytes[op_cursor >> 2] >> ((op_cursor & 3) * 2)) & 3
                op_cursor += 1
                seg_ops.append(ov)
                if ov == MTX_OP_LINE:
                    dx = dx_vals[pt_cursor]
                    dy = dy_vals[pt_cursor]
                    pt_cursor += 1
                    nx = (px + vx if second_order else px) + dx
                    ny = (py + vy if second_order else py) + dy
                    vx, vy = nx - px, ny - py
                    px, py = nx, ny
                    seg_ctrls.append((px, py))
                    seg_ends.append(None)
                elif ov == MTX_OP_QUAD_IMPLIED:
                    dx = dx_vals[pt_cursor]
                    dy = dy_vals[pt_cursor]
                    pt_cursor += 1
                    nx = (px + vx if second_order else px) + dx
                    ny = (py + vy if second_order else py) + dy
                    vx, vy = nx - px, ny - py
                    px, py = nx, ny
                    seg_ctrls.append((px, py))
                    seg_ends.append(None)
                elif ov == MTX_OP_QUAD:
                    dx1 = dx_vals[pt_cursor]
                    dy1 = dy_vals[pt_cursor]
                    pt_cursor += 1
                    cx = (px + vx if second_order else px) + dx1
                    cy = (py + vy if second_order else py) + dy1
                    vx, vy = cx - px, cy - py
                    px, py = cx, cy
                    dx2 = dx_vals[pt_cursor]
                    dy2 = dy_vals[pt_cursor]
                    pt_cursor += 1
                    ex = (px + vx if second_order else px) + dx2
                    ey = (py + vy if second_order else py) + dy2
                    vx, vy = ex - px, ey - py
                    px, py = ex, ey
                    seg_ctrls.append((cx, cy))
                    seg_ends.append((ex, ey))
                else:
                    seg_ctrls.append((0, 0))
                    seg_ends.append(None)

            for k, ov in enumerate(seg_ops):
                if ov == MTX_OP_LINE:
                    ex, ey = seg_ctrls[k]
                    cmds.append(("L", ex * inv_q, ey * inv_q))
                elif ov == MTX_OP_QUAD_IMPLIED:
                    cx, cy = seg_ctrls[k]
                    ncx, ncy = seg_ctrls[k + 1]
                    ex = 0.5 * (cx + ncx) * inv_q
                    ey = 0.5 * (cy + ncy) * inv_q
                    cmds.append(("Q", cx * inv_q, cy * inv_q, ex, ey))
                elif ov == MTX_OP_QUAD:
                    cx, cy = seg_ctrls[k]
                    ex, ey = seg_ends[k]  # type: ignore[misc]
                    cmds.append(("Q", cx * inv_q, cy * inv_q, ex * inv_q, ey * inv_q))
                else:
                    cmds.append(("Z",))
            px_prev, py_prev = px, py
        out.append(cmds)
    return out


def encode_mag5(
    quant: int,
    units_per_em: float,
    ascender: float,
    descender: float,
    atoms: list[MagAtom],
    glyphs: list[MagGlyph2Entry],
    cut_ligatures: list[MagCutLigature],
    *,
    atom_refs_override: list[list[Mag3AtomRef]] | None = None,
    has_external_shared_atoms: bool = False,
    compress: bool = True,
) -> bytes:
    """Encode MAG5 split-stream glyph & atom bank with Brotli-11 compression."""
    body = ByteWriter()
    body.f32(units_per_em)
    body.f32(ascender)
    body.f32(descender)
    body.u32(len(atoms))
    body.u32(len(glyphs))
    body.u32(len(cut_ligatures))

    has_sclx = any(g.sclx_deltas is not None for g in glyphs)
    refs_per_glyph: list[list[Mag3AtomRef]] = (
        atom_refs_override
        if atom_refs_override is not None
        else [
            [Mag3AtomRef(ar.atom_idx, ar.offset_x, ar.offset_y, ar.is_shared, 1000, 1000) for ar in g.atom_refs]
            for g in glyphs
        ]
    )
    has_affine = any(ar.sx_permille != 1000 or ar.sy_permille != 1000 for rlist in refs_per_glyph for ar in rlist)

    if atoms:
        for a in atoms:
            body.u8(a.kind)
        for a in atoms:
            body.u8(a.winding_meta)
        for bi in range(4):
            for a in atoms:
                body.zigzag(int(round(a.bbox[bi] * quant)))
        write_mtx5_plane(body, [a.commands for a in atoms], quant)

    if glyphs:
        prev_gid = 0
        for g in glyphs:
            body.zigzag(g.native_gid - prev_gid)
            prev_gid = g.native_gid
        for g in glyphs:
            body.u16(g.variant_tag)
        for bi in range(4):
            for g in glyphs:
                body.zigzag(int(round(g.bbox[bi] * quant)))
        for rlist in refs_per_glyph:
            body.varint(len(rlist))
        flat_refs = [ar for rlist in refs_per_glyph for ar in rlist]
        for ar in flat_refs:
            body.varint((ar.atom_idx << 1) | (1 if ar.is_shared else 0))
        for ar in flat_refs:
            body.zigzag(int(round(ar.offset_x * quant)))
        for ar in flat_refs:
            body.zigzag(int(round(ar.offset_y * quant)))
        if has_affine:
            for ar in flat_refs:
                body.zigzag(ar.sx_permille - 1000)
            for ar in flat_refs:
                body.zigzag(ar.sy_permille - 1000)

        if has_sclx:
            for g in glyphs:
                body.u8(1 if g.sclx_deltas is not None else 0)
            for g in glyphs:
                if g.sclx_deltas is None:
                    continue
                sd = g.sclx_deltas
                body.zigzag(int(round(sd.adv50 * quant)))
                body.zigzag(int(round(sd.adv100 * quant)))
                body.zigzag(int(round(sd.adv200 * quant)))
                body.varint(len(sd.points50_delta))
                for dx, dy in sd.points50_delta:
                    body.zigzag(int(round(dx * quant)))
                    body.zigzag(int(round(dy * quant)))
                for dx, dy in sd.points200_delta:
                    body.zigzag(int(round(dx * quant)))
                    body.zigzag(int(round(dy * quant)))

    if cut_ligatures:
        for cl in cut_ligatures:
            body.varint(cl.glyph_index)
        for cl in cut_ligatures:
            body.u8(len(cl.pieces))
        flat_pieces = [p for cl in cut_ligatures for p in cl.pieces]
        flat_bbs = [compute_commands_bbox(p) for p in flat_pieces]
        for bi in range(4):
            for bb in flat_bbs:
                body.zigzag(int(round(bb[bi] * quant)))
        write_mtx5_plane(body, flat_pieces, quant)

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MAG5")
    hdr.u16(5)
    flags = (
        (1 if has_sclx else 0)
        | (2 if compress else 0)
        | (4 if has_external_shared_atoms else 0)
        | (8 if has_affine else 0)
    )
    hdr.u16(flags)
    hdr.u16(quant)
    if compress:
        hdr.u32(len(raw))
        hdr.buf.extend(brotli_v5_compress(raw))
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_mag5(
    data: bytes,
    *,
    shared_atoms: list[DecodedAtom] | None = None,
    local_atoms_override: list[DecodedAtom] | None = None,
) -> DecodedMag2:
    r = ByteReader(data)
    if r.magic() != "MAG5":
        raise ValueError("Not a MAG5 table")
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
        raw_len = r.u32()
        raw = brotli_v5_decompress(r.data[r.pos :])
        assert len(raw) == raw_len
        c = ByteReader(raw)
    else:
        c = r

    upem = c.f32()
    asc = c.f32()
    desc = c.f32()
    atom_cnt = c.u32()
    glyph_cnt = c.u32()
    cut_cnt = c.u32()

    atoms: list[DecodedAtom] = []
    if atom_cnt > 0:
        kinds = [c.u8() for _ in range(atom_cnt)]
        winds = [c.u8() for _ in range(atom_cnt)]
        bbs_t = [[c.zigzag() * inv_q for _ in range(atom_cnt)] for _ in range(4)]
        cmd_lists = read_mtx5_plane(c, atom_cnt, quant)
        for i in range(atom_cnt):
            atoms.append(DecodedAtom(kinds[i], winds[i], (bbs_t[0][i], bbs_t[1][i], bbs_t[2][i], bbs_t[3][i]), cmd_lists[i]))

    active_local = atoms if atoms else (local_atoms_override or [])
    active_shared = shared_atoms or []

    glyphs: list[DecodedGlyph] = []
    if glyph_cnt > 0:
        gids: list[int] = []
        cg = 0
        for _ in range(glyph_cnt):
            cg += c.zigzag()
            gids.append(cg)
        vtags = [c.u16() for _ in range(glyph_cnt)]
        g_bbs = [[c.zigzag() * inv_q for _ in range(glyph_cnt)] for _ in range(4)]
        ref_counts = [c.varint() for _ in range(glyph_cnt)]
        tot_refs = sum(ref_counts)
        raw_ids = [c.varint() for _ in range(tot_refs)]
        raw_ox = [c.zigzag() * inv_q for _ in range(tot_refs)]
        raw_oy = [c.zigzag() * inv_q for _ in range(tot_refs)]
        raw_sx = [(1000 + c.zigzag()) * 0.001 for _ in range(tot_refs)] if has_affine else [1.0] * tot_refs
        raw_sy = [(1000 + c.zigzag()) * 0.001 for _ in range(tot_refs)] if has_affine else [1.0] * tot_refs

        sclx_deltas: list[dict | None] = [None] * glyph_cnt
        if has_sclx:
            sclx_flags = [c.u8() for _ in range(glyph_cnt)]
            for i in range(glyph_cnt):
                if sclx_flags[i]:
                    a50 = c.zigzag() * inv_q
                    a100 = c.zigzag() * inv_q
                    a200 = c.zigzag() * inv_q
                    n_pts = c.varint()
                    d50 = [(c.zigzag() * inv_q, c.zigzag() * inv_q) for _ in range(n_pts)]
                    d200 = [(c.zigzag() * inv_q, c.zigzag() * inv_q) for _ in range(n_pts)]
                    sclx_deltas[i] = {"adv50": a50, "adv100": a100, "adv200": a200, "d50": d50, "d200": d200}

        glyph_atom_refs: list[list[tuple[int, float, float, bool]]] = []
        ref_cur = 0
        for i in range(glyph_cnt):
            rc = ref_counts[i]
            merged: list[tuple] = []
            refs: list[tuple[int, float, float, bool]] = []
            for _ in range(rc):
                rv = raw_ids[ref_cur]
                aidx = rv >> 1
                is_sh = bool(rv & 1)
                ox, oy = raw_ox[ref_cur], raw_oy[ref_cur]
                sx, sy = raw_sx[ref_cur], raw_sy[ref_cur]
                ref_cur += 1
                refs.append((aidx, ox, oy, is_sh))
                pool = active_shared if is_sh else active_local
                if 0 <= aidx < len(pool):
                    src_cmds = pool[aidx].commands
                    if sx != 1.0 or sy != 1.0:
                        src_cmds = scale_commands(src_cmds, sx, sy)
                    merged.extend(_translate_cmds_local(src_cmds, ox, oy))
            glyph_atom_refs.append(refs)
            glyphs.append(
                DecodedGlyph(
                    native_gid=gids[i],
                    variant_tag=vtags[i],
                    bbox=(g_bbs[0][i], g_bbs[1][i], g_bbs[2][i], g_bbs[3][i]),
                    commands=merged,
                )
            )
    else:
        sclx_deltas = []
        glyph_atom_refs = []

    cuts: list[tuple[int, list[tuple[tuple[float, float, float, float], list[tuple]]]]] = []
    if cut_cnt > 0:
        cg_idxs = [c.varint() for _ in range(cut_cnt)]
        pcnts = [c.u8() for _ in range(cut_cnt)]
        tot_p = sum(pcnts)
        p_bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(tot_p)]
        for bi in range(4):
            for pi in range(tot_p):
                p_bbs[pi][bi] = c.zigzag() * inv_q
        all_pieces = read_mtx5_plane(c, tot_p, quant)
        p_cur = 0
        for ci in range(cut_cnt):
            pc = pcnts[ci]
            pieces = [(tuple(p_bbs[p_cur + k]), all_pieces[p_cur + k]) for k in range(pc)]  # type: ignore[misc]
            cuts.append((cg_idxs[ci], pieces))
            p_cur += pc

    return DecodedMag2(
        quant=quant,
        units_per_em=upem,
        ascender=asc,
        descender=desc,
        glyphs=glyphs,
        cut_ligatures=cuts,
        flags=flags,
        atoms=atoms,
        glyph_atom_refs=glyph_atom_refs,
        sclx_deltas=sclx_deltas,
    )


def _encode_mar_slice_uncompressed(words: list[MarUniqueWord2], quant: int) -> bytes:
    """Encode a compact local MAR3 word-run dictionary (uncompressed inside MBLK5)."""
    w = ByteWriter()
    w.u16(quant)
    w.u32(len(words))
    inv_q = 1.0  # values already float font units
    _ = inv_q
    for uw in words:
        w.write_str(uw.text)
    for bi, getter in enumerate(
        (lambda x: x.tight_box[0], lambda x: x.tight_box[1], lambda x: x.tight_box[2], lambda x: x.tight_box[3])
    ):
        for uw in words:
            w.zigzag(int(round(getter(uw) * quant)))
    for uw in words:
        w.zigzag(int(round(uw.advance * quant)))
    for uw in words:
        w.u8(uw.elasticity)
    for uw in words:
        w.varint(len(uw.steps))
    flat_steps = [st for uw in words for st in uw.steps]
    for st in flat_steps:
        mask = (
            (1 if abs(st.x_advance * quant) >= 0.5 else 0)
            | (2 if abs(st.x_offset * quant) >= 0.5 else 0)
            | (4 if abs(st.y_offset * quant) >= 0.5 else 0)
            | ((st.flags & 0x1F) << 3)
        )
        w.u8(mask)
    prev_gid = 0
    for st in flat_steps:
        w.zigzag(st.glyph_idx - prev_gid)
        prev_gid = st.glyph_idx
    for st in flat_steps:
        if abs(st.x_advance * quant) >= 0.5:
            w.zigzag(int(round(st.x_advance * quant)))
    for st in flat_steps:
        if abs(st.x_offset * quant) >= 0.5:
            w.zigzag(int(round(st.x_offset * quant)))
    for st in flat_steps:
        if abs(st.y_offset * quant) >= 0.5:
            w.zigzag(int(round(st.y_offset * quant)))
    for st in flat_steps:
        w.u8(st.char_start)
    for st in flat_steps:
        w.u8(max(0, st.char_end - st.char_start))
    for st in flat_steps:
        w.u8(st.cluster_letter_count)
    return w.finish()


def _encode_mas_slice_uncompressed(spans: list[tuple[int, int, int, int, int, int]]) -> bytes:
    """Encode local (surah, ayah, word_pos, start_char, end_char, rule_id) Tajweed tuples."""
    w = ByteWriter()
    w.u32(len(spans))
    for s, a, wp, cs, ce, rid in spans:
        w.u16(s)
        w.u16(a)
        w.u8(wp)
        w.u8(cs)
        w.u8(ce)
        w.u8(rid)
    return w.finish()


@dataclass
class DecodedMblk5:
    block_idx: int
    edition_class: int  # 0=AC (page-local MAG5 refs), 1=B (self-contained local glyph/run/span slice)
    atom_quant: int
    local_atoms: list[DecodedAtom]
    local_glyph_mag_bytes: bytes
    local_mar_bytes: bytes
    local_spans_bytes: bytes
    pages: dict[int, tuple[bytes, bytes, bytes]]  # pno -> (map_raw, mag_or_empty, qvl4_raw)


def encode_mblk5(
    block_idx: int,
    edition_class: int,
    atom_quant: int,
    local_atoms: list[MagAtom],
    page_entries: list[tuple[int, bytes, bytes, bytes]],
    *,
    class_b_glyph_mag_bytes: bytes = b"",
    class_b_words: list[MarUniqueWord2] | None = None,
    class_b_words_quant: int = 10,
    class_b_spans: list[tuple[int, int, int, int, int, int]] | None = None,
    compress: bool = True,
) -> bytes:
    """Pack a 4-page micro-block compressed with Brotli-11 for Class A, B, or C Mushafs."""
    body = ByteWriter()
    body.u16(block_idx)
    body.u8(edition_class)
    body.u16(atom_quant)

    # 1) Block-local atom bank via MTX5 split-stream (Class A/C)
    body.u32(len(local_atoms))
    if local_atoms:
        for a in local_atoms:
            body.u8(a.kind)
        for a in local_atoms:
            body.u8(a.winding_meta)
        for bi in range(4):
            for a in local_atoms:
                body.zigzag(int(round(a.bbox[bi] * atom_quant)))
        write_mtx5_plane(body, [a.commands for a in local_atoms], atom_quant)

    # 2) Optional self-contained Class B slice (local MAG5 glyph table + local MAR slice + local MAS slice)
    body.u32(len(class_b_glyph_mag_bytes))
    if class_b_glyph_mag_bytes:
        body.buf.extend(class_b_glyph_mag_bytes)

    mar_raw = _encode_mar_slice_uncompressed(class_b_words, class_b_words_quant) if class_b_words is not None else b""
    body.u32(len(mar_raw))
    if mar_raw:
        body.buf.extend(mar_raw)

    span_raw = _encode_mas_slice_uncompressed(class_b_spans) if class_b_spans is not None else b""
    body.u32(len(span_raw))
    if span_raw:
        body.buf.extend(span_raw)

    # 3) Per-page layouts + optional page-local MAG5 + optional QVL4
    body.u16(len(page_entries))
    for pno, _, _, _ in page_entries:
        body.u16(pno)
    for _, mp_b, mg_b, qvl_b in page_entries:
        body.u32(len(mp_b))
        body.u32(len(mg_b))
        body.u32(len(qvl_b))
    for _, mp_b, mg_b, qvl_b in page_entries:
        body.buf.extend(mp_b)
        body.buf.extend(mg_b)
        if qvl_b:
            body.buf.extend(qvl_b)

    raw = body.finish()
    if not compress:
        return raw
    hdr = ByteWriter()
    hdr.buf.extend(b"MBLK")
    hdr.u16(5)
    hdr.u8(1)  # flags bit 0 = Brotli-11
    hdr.u32(len(raw))
    hdr.buf.extend(brotli_v5_compress(raw))
    return hdr.finish()


def wrap_mblk5_raw(raw: bytes, quality: int = 11) -> bytes:
    """Wrap uncompressed MBLK5 body bytes with Brotli header (parallelizable across CPU cores)."""
    hdr = ByteWriter()
    hdr.buf.extend(b"MBLK")
    hdr.u16(5)
    hdr.u8(1)
    hdr.u32(len(raw))
    hdr.buf.extend(brotli.compress(raw, quality=quality))
    return hdr.finish()


def decode_mblk5(data: bytes) -> DecodedMblk5:
    r = ByteReader(data)
    if r.magic() != "MBLK":
        raise ValueError("Not an MBLK payload")
    ver = r.u16()
    if ver != 5:
        raise ValueError(f"Unsupported MBLK version {ver}")
    flags = r.u8()
    raw_len = r.u32()
    raw = brotli_v5_decompress(r.data[r.pos :]) if (flags & 1) else r.data[r.pos :]
    assert len(raw) == raw_len

    c = ByteReader(raw)
    block_idx = c.u16()
    edition_class = c.u8()
    atom_quant = c.u16()
    inv_q = 1.0 / atom_quant
    local_cnt = c.u32()
    local_atoms: list[DecodedAtom] = []
    if local_cnt > 0:
        kinds = [c.u8() for _ in range(local_cnt)]
        winds = [c.u8() for _ in range(local_cnt)]
        bbs_t = [[c.zigzag() * inv_q for _ in range(local_cnt)] for _ in range(4)]
        cmds_all = read_mtx5_plane(c, local_cnt, atom_quant)
        for i in range(local_cnt):
            local_atoms.append(
                DecodedAtom(kinds[i], winds[i], (bbs_t[0][i], bbs_t[1][i], bbs_t[2][i], bbs_t[3][i]), cmds_all[i])
            )

    gm_len = c.u32()
    gm_bytes = c.data[c.pos : c.pos + gm_len]
    c.pos += gm_len
    mar_len = c.u32()
    mar_bytes = c.data[c.pos : c.pos + mar_len]
    c.pos += mar_len
    sp_len = c.u32()
    sp_bytes = c.data[c.pos : c.pos + sp_len]
    c.pos += sp_len

    p_cnt = c.u16()
    pnos = [c.u16() for _ in range(p_cnt)]
    lens = [(c.u32(), c.u32(), c.u32()) for _ in range(p_cnt)]
    pages: dict[int, tuple[bytes, bytes, bytes]] = {}
    for i, pno in enumerate(pnos):
        ml, gl, ql = lens[i]
        mp_b = c.data[c.pos : c.pos + ml]
        c.pos += ml
        mg_b = c.data[c.pos : c.pos + gl]
        c.pos += gl
        qv_b = c.data[c.pos : c.pos + ql]
        c.pos += ql
        pages[pno] = (mp_b, mg_b, qv_b)

    return DecodedMblk5(block_idx, edition_class, atom_quant, local_atoms, gm_bytes, mar_bytes, sp_bytes, pages)


# ---------------------------------------------------------------------------
# Offline Morphology (MMOR) & Offline Chunked Tafsir (MTRF)
# ---------------------------------------------------------------------------


def build_mmor_pack(morph_txt_path: Path) -> tuple[bytes, dict]:
    """Compile Quran morphology (POS, root, lemma, features) per (surah, ayah, word) into Brotli-11 MMOR."""
    word_entries: dict[tuple[int, int, int], tuple[str, str, str, str]] = {}
    for line in morph_txt_path.read_text("utf-8", errors="replace").splitlines():
        if not line or line.startswith("#") or ":" not in line:
            continue
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        loc = parts[0].strip("()").split(":")
        if len(loc) < 3:
            continue
        s, a, wp = int(loc[0]), int(loc[1]), int(loc[2])
        form = parts[1]
        tag = parts[2]
        feats = parts[3]
        root = ""
        lemma = ""
        for seg in feats.split("|"):
            if seg.startswith("ROOT:"):
                root = seg[5:]
            elif seg.startswith("LEM:"):
                lemma = seg[4:]
        key = (s, a, wp)
        if key not in word_entries:
            word_entries[key] = (tag, root, lemma, f"{form} · {feats}")
        else:
            ot, oroot, olem, ofeat = word_entries[key]
            word_entries[key] = (
                ot if tag in ot.split("+") else f"{ot}+{tag}",
                oroot or root,
                olem or lemma,
                f"{ofeat}; {form} · {feats}" if len(ofeat) < 120 else ofeat,
            )

    sorted_keys = sorted(word_entries.keys())
    str_pool: list[str] = [""]
    str_map: dict[str, int] = {"": 0}

    def intern(s: str) -> int:
        idx = str_map.get(s)
        if idx is None:
            idx = len(str_pool)
            str_pool.append(s)
            str_map[s] = idx
        return idx

    tags_i = [intern(word_entries[k][0]) for k in sorted_keys]
    roots_i = [intern(word_entries[k][1]) for k in sorted_keys]
    lems_i = [intern(word_entries[k][2]) for k in sorted_keys]
    feats_i = [intern(word_entries[k][3]) for k in sorted_keys]

    body = ByteWriter()
    body.u32(len(str_pool))
    for st in str_pool:
        body.write_str(st)
    body.u32(len(sorted_keys))
    prev_k = 0
    for s, a, wp in sorted_keys:
        packed = (s << 16) | (a << 7) | min(127, wp)
        body.varint(packed - prev_k)
        prev_k = packed
    for arr in (tags_i, roots_i, lems_i, feats_i):
        for v in arr:
            body.varint(v)

    raw = body.finish()
    comp = brotli_v5_compress(raw)
    out = ByteWriter()
    out.buf.extend(b"MMOR")
    out.u16(1)
    out.u32(len(raw))
    out.buf.extend(comp)
    blob = out.finish()
    return blob, {
        "rows": len(sorted_keys),
        "uniqueStrings": len(str_pool),
        "rawBytes": len(raw),
        "compressedBytes": len(blob),
    }


def decode_mmor(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MMOR":
        raise ValueError("Not an MMOR payload")
    ver = r.u16()
    if ver != 1:
        raise ValueError(f"Unsupported MMOR version {ver}")
    _ = r.u32()
    c = ByteReader(brotli_v5_decompress(r.data[r.pos :]))
    ns = c.u32()
    pool = [c.read_str() for _ in range(ns)]
    nr = c.u32()
    keys: list[tuple[int, int, int]] = []
    pk = 0
    for _ in range(nr):
        pk += c.varint()
        keys.append((pk >> 16, (pk >> 7) & 0x1FF, pk & 0x7F))
    tags = [c.varint() for _ in range(nr)]
    roots = [c.varint() for _ in range(nr)]
    lems = [c.varint() for _ in range(nr)]
    feats = [c.varint() for _ in range(nr)]
    entries = {
        keys[i]: {
            "pos": pool[tags[i]],
            "root": pool[roots[i]],
            "lemma": pool[lems[i]],
            "features": pool[feats[i]],
        }
        for i in range(nr)
    }
    return {"version": ver, "rows": nr, "entries": entries}


def build_mtrf_pack(tafsir_db_path: Path, slug: str) -> tuple[bytes, dict]:
    """Compile SQLite tafsir DB cleanly into compact Brotli-11 MTRF offline archive."""
    import re
    conn = sqlite3.connect(str(tafsir_db_path))
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {r[0] for r in cur.fetchall()}
    raw_entries: list[tuple[int, int, int, str]] = []
    if "tafsir_entries" in tables:
        for s, f_v, t_v, txt in cur.execute(
            "SELECT surah_no, from_verse, to_verse, text FROM tafsir_entries ORDER BY surah_no, from_verse"
        ):
            raw_entries.append((int(s), int(f_v), int(t_v), str(txt or "")))
    else:
        for tbl in tables:
            cur.execute(f"PRAGMA table_info({tbl})")
            cols = [r[1].lower() for r in cur.fetchall()]
            if "text" in cols and ("ayah" in cols or "verse_key" in cols or "sura" in cols or "surah" in cols):
                if "verse_key" in cols:
                    for vk, txt in cur.execute(f"SELECT verse_key, text FROM {tbl} ORDER BY rowid"):
                        if isinstance(vk, str) and ":" in vk:
                            s_s, a_s = vk.split(":", 1)
                            a_i = int(a_s)
                            raw_entries.append((int(s_s), a_i, a_i, str(txt or "")))
                else:
                    s_col = "surah" if "surah" in cols else "sura"
                    a_col = "ayah" if "ayah" in cols else "aya"
                    for s, a, txt in cur.execute(f"SELECT {s_col}, {a_col}, text FROM {tbl} ORDER BY {s_col}, {a_col}"):
                        a_i = int(a)
                        raw_entries.append((int(s), a_i, a_i, str(txt or "")))
                if raw_entries:
                    break
    conn.close()

    tag_re = re.compile(r"<[^>]+>")
    ws_re = re.compile(r"\s+")
    texts: list[str] = []
    ayah_refs: list[tuple[int, int, int]] = []
    for s, f_v, t_v, txt in raw_entries:
        t = ws_re.sub(" ", tag_re.sub(" ", txt)).strip()
        if not t:
            continue
        t_idx = len(texts)
        texts.append(t)
        for a in range(f_v, max(f_v, t_v) + 1):
            ayah_refs.append((s, a, t_idx))

    body = ByteWriter()
    body.write_str(slug)
    body.u32(len(texts))
    for t in texts:
        body.write_str(t)
    body.u32(len(ayah_refs))
    for s, a, ti in ayah_refs:
        body.u16(s)
        body.u16(a)
        body.varint(ti)

    raw = body.finish()
    comp = brotli_v5_compress(raw)
    out = ByteWriter()
    out.buf.extend(b"MTRF")
    out.u16(1)
    out.u32(len(raw))
    out.buf.extend(comp)
    blob = out.finish()
    return blob, {
        "slug": slug,
        "texts": len(texts),
        "rows": len(ayah_refs),
        "rawBytes": len(raw),
        "compressedBytes": len(blob),
    }


def decode_mtrf(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MTRF":
        raise ValueError("Not an MTRF payload")
    ver = r.u16()
    if ver != 1:
        raise ValueError(f"Unsupported MTRF version {ver}")
    _ = r.u32()
    c = ByteReader(brotli_v5_decompress(r.data[r.pos :]))
    slug = c.read_str()
    nt = c.u32()
    texts = [c.read_str() for _ in range(nt)]
    nr = c.u32()
    entries = {}
    for _ in range(nr):
        s = c.u16()
        a = c.u16()
        ti = c.varint()
        entries[(s, a)] = texts[ti]
    return {"version": ver, "slug": slug, "entries": entries}
