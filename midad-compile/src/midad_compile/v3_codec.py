"""MIDAD v3 Columnar SoA & Predictive Codecs (MAG3, MAR3, MAP3, MST2, MJUZ).

Upgrades v2 with:
1. MTX3 columnar contour encoding + 2nd-order velocity prediction on Bezier coordinates.
2. MAG3 SoA glyph table supporting Vector-JBIG2 MasterAtom instances (affine sx/sy permille)
   and conditional SCLX streams (zero byte cost when sclx deltas are absent).
3. MST2 + MAR3 SoA step streams with sparse zero-mask bitsets and external token skeletons.
4. MAP3 SoA page layout + MJUZ solid Zstd-22 30-Juz streamable chunks.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import zstandard as zstd

from .atom_clusterer import scale_commands
from .codec_reader import (
    ByteReader,
    DecodedAtom,
    DecodedGlyph,
    DecodedMag2,
    _translate_cmds_local,
    zstd_decompress_payload,
)
from .codec_writer import (
    MTX_OP_CLOSE,
    MTX_OP_LINE,
    MTX_OP_QUAD,
    MTX_OP_QUAD_IMPLIED,
    ByteWriter,
    MagAtom,
    MagAtomRef,
    MagCutLigature,
    MagGlyph2Entry,
    MapGlyphPlacement,
    MapLine2,
    MapMarginalia,
    MapWord2,
    MarAyahEntry2,
    MarUniqueWord2,
    compute_commands_bbox,
)


_ZSTD_CCTX_CACHE: dict[int, zstd.ZstdCompressor] = {}


def zstd_v3_compress(raw: bytes, level: int = 22) -> bytes:
    """Dict-free high-ratio Zstd-22 payload compression (compatible with fzstd + zstd-jni)."""
    cctx = _ZSTD_CCTX_CACHE.get(level)
    if cctx is None:
        cctx = zstd.ZstdCompressor(level=level, write_checksum=False)
        _ZSTD_CCTX_CACHE[level] = cctx
    return cctx.compress(raw)


def _split_clean_contours(cmds: list[tuple]) -> list[list[tuple]]:
    contours: list[list[tuple]] = []
    cur: list[tuple] = []
    for c in cmds:
        op = c[0]
        if op == "M":
            if cur:
                contours.append(cur)
            cur = [c]
        else:
            cur.append(c)
            if op == "Z":
                contours.append(cur)
                cur = []
    if cur:
        contours.append(cur)
    return [c for c in contours if len(c) >= 2 and c[0][0] == "M"]


def write_mtx3_plane(w: ByteWriter, cmd_lists: list[list[tuple]], quant: int) -> None:
    """Encode N M/L/Q/Z command lists in columnar SoA planes with 2nd-order velocity prediction."""
    contour_counts: list[int] = []
    op_counts: list[int] = []
    op_bytes_all = bytearray()
    sx_all: list[int] = []
    sy_all: list[int] = []
    dx_res_all: list[int] = []
    dy_res_all: list[int] = []

    for cmds in cmd_lists:
        contours = _split_clean_contours(cmds)
        contour_counts.append(len(contours))
        for contour in contours:
            m_cmd = contour[0]
            sx = int(round(float(m_cmd[1]) * quant))
            sy = int(round(float(m_cmd[2]) * quant))
            sx_all.append(sx)
            sy_all.append(sy)
            body = contour[1:]
            if not body or body[-1][0] != "Z":
                body = [*body, ("Z",)]

            ops: list[int] = []
            pts: list[tuple[int, int]] = []
            i = 0
            n = len(body)
            while i < n:
                cmd = body[i]
                op = cmd[0]
                if op == "L":
                    ops.append(MTX_OP_LINE)
                    pts.append((int(round(float(cmd[1]) * quant)), int(round(float(cmd[2]) * quant))))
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
                    if implied:
                        ops.append(MTX_OP_QUAD_IMPLIED)
                        pts.append((cx, cy))
                    else:
                        ops.append(MTX_OP_QUAD)
                        pts.append((cx, cy))
                        pts.append((ex, ey))
                elif op == "C":
                    cx = int(round(0.5 * (float(cmd[1]) + float(cmd[3])) * quant))
                    cy = int(round(0.5 * (float(cmd[2]) + float(cmd[4])) * quant))
                    ex = int(round(float(cmd[5]) * quant))
                    ey = int(round(float(cmd[6]) * quant))
                    ops.append(MTX_OP_QUAD)
                    pts.append((cx, cy))
                    pts.append((ex, ey))
                elif op == "Z":
                    ops.append(MTX_OP_CLOSE)
                i += 1

            op_counts.append(len(ops))
            n_op_b = (len(ops) + 3) // 4
            ob = bytearray(n_op_b)
            for oi, ov in enumerate(ops):
                ob[oi >> 2] |= (ov & 3) << ((oi & 3) * 2)
            op_bytes_all.extend(ob)

            px, py = sx, sy
            vx, vy = 0, 0
            for pt_x, pt_y in pts:
                pred_x = px + vx
                pred_y = py + vy
                dx_res_all.append(pt_x - pred_x)
                dy_res_all.append(pt_y - pred_y)
                vx = pt_x - px
                vy = pt_y - py
                px, py = pt_x, pt_y

    for cc in contour_counts:
        w.varint(cc)
    for oc in op_counts:
        w.varint(oc)
    w.varint(len(op_bytes_all))
    w.buf.extend(op_bytes_all)
    prev_sx, prev_sy = 0, 0
    for sx in sx_all:
        w.zigzag(sx - prev_sx)
        prev_sx = sx
    for sy in sy_all:
        w.zigzag(sy - prev_sy)
        prev_sy = sy
    w.varint(len(dx_res_all))
    for rx in dx_res_all:
        w.zigzag(rx)
    for ry in dy_res_all:
        w.zigzag(ry)


def read_mtx3_plane(r: ByteReader, count: int, quant: int) -> list[list[tuple]]:
    """Decode N M/L/Q/Z command lists from MTX3 columnar SoA planes."""
    inv_q = 1.0 / quant
    contour_counts = [r.varint() for _ in range(count)]
    tot_contours = sum(contour_counts)
    op_counts = [r.varint() for _ in range(tot_contours)]
    n_op_bytes = r.varint()
    op_bytes_all = r.data[r.pos : r.pos + n_op_bytes]
    r.pos += n_op_bytes

    sx_all: list[int] = []
    sy_all: list[int] = []
    cur_x, cur_y = 0, 0
    for _ in range(tot_contours):
        cur_x += r.zigzag()
        sx_all.append(cur_x)
    for _ in range(tot_contours):
        cur_y += r.zigzag()
        sy_all.append(cur_y)

    n_pts = r.varint()
    rx_all = [r.zigzag() for _ in range(n_pts)]
    ry_all = [r.zigzag() for _ in range(n_pts)]

    out: list[list[tuple]] = []
    c_idx = 0
    op_byte_cursor = 0
    pt_cursor = 0
    for cc in contour_counts:
        cmds: list[tuple] = []
        for _ in range(cc):
            oc = op_counts[c_idx]
            n_ob = (oc + 3) // 4
            c_ob = op_bytes_all[op_byte_cursor : op_byte_cursor + n_ob]
            op_byte_cursor += n_ob
            sx = sx_all[c_idx]
            sy = sy_all[c_idx]
            c_idx += 1

            ops = [(c_ob[oi >> 2] >> ((oi & 3) * 2)) & 3 for oi in range(oc)]
            n_pairs = sum(
                2 if ov == MTX_OP_QUAD else (1 if ov in (MTX_OP_LINE, MTX_OP_QUAD_IMPLIED) else 0)
                for ov in ops
            )
            pts: list[tuple[int, int]] = []
            px, py = sx, sy
            vx, vy = 0, 0
            for k in range(n_pairs):
                pt_x = px + vx + rx_all[pt_cursor + k]
                pt_y = py + vy + ry_all[pt_cursor + k]
                pts.append((pt_x, pt_y))
                vx = pt_x - px
                vy = pt_y - py
                px, py = pt_x, pt_y
            pt_cursor += n_pairs

            cmds.append(("M", sx * inv_q, sy * inv_q))
            p_i = 0
            for oi, ov in enumerate(ops):
                if ov == MTX_OP_LINE:
                    x, y = pts[p_i]
                    p_i += 1
                    cmds.append(("L", x * inv_q, y * inv_q))
                elif ov == MTX_OP_QUAD:
                    c_pt = pts[p_i]
                    e_pt = pts[p_i + 1]
                    p_i += 2
                    cmds.append(("Q", c_pt[0] * inv_q, c_pt[1] * inv_q, e_pt[0] * inv_q, e_pt[1] * inv_q))
                elif ov == MTX_OP_QUAD_IMPLIED:
                    c_pt = pts[p_i]
                    p_i += 1
                    if oi + 1 < oc and ops[oi + 1] in (MTX_OP_QUAD, MTX_OP_QUAD_IMPLIED):
                        nc = pts[p_i]
                        ex = 0.5 * (c_pt[0] + nc[0]) * inv_q
                        ey = 0.5 * (c_pt[1] + nc[1]) * inv_q
                    else:
                        ex = sx * inv_q
                        ey = sy * inv_q
                    cmds.append(("Q", c_pt[0] * inv_q, c_pt[1] * inv_q, ex, ey))
                elif ov == MTX_OP_CLOSE:
                    cmds.append(("Z",))
        out.append(cmds)
    return out


@dataclass
class Mag3AtomRef:
    atom_idx: int
    offset_x: float
    offset_y: float
    is_shared: bool = False
    sx_permille: int = 1000
    sy_permille: int = 1000


def encode_mag3(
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
    """Encode MAG3 Columnar SoA glyph & atom table with optional affine MasterAtom references."""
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

    # Atoms SoA
    for a in atoms:
        body.u8(a.kind)
    for a in atoms:
        body.u8(a.winding_meta)
    for bi in range(4):
        for a in atoms:
            body.zigzag(int(round(a.bbox[bi] * quant)))
    write_mtx3_plane(body, [a.commands for a in atoms], quant)

    # Glyphs SoA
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
        write_mtx3_plane(body, flat_pieces, quant)

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MAG3")
    hdr.u16(3)
    flags = (1 if has_sclx else 0) | (2 if compress else 0) | (4 if has_external_shared_atoms else 0) | (8 if has_affine else 0)
    hdr.u16(flags)
    hdr.u16(quant)
    if compress:
        hdr.u32(0)
        hdr.buf.extend(zstd_v3_compress(raw))
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_mag3(
    data: bytes,
    shared_atoms: list[DecodedAtom] | None = None,
    *,
    eager_reconstruct: bool = True,
) -> DecodedMag2:
    """Decode MAG3 into DecodedMag2-compatible container (optional lazy reconstruct)."""
    r = ByteReader(data)
    if r.magic() != "MAG3":
        raise ValueError("Not a MAG3 pack")
    if r.u16() != 3:
        raise ValueError("Unsupported MAG3 version")
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    has_sclx = (flags & 1) != 0
    is_comp = (flags & 2) != 0
    has_affine = (flags & 8) != 0
    if is_comp:
        _ = r.u32()
        br = ByteReader(zstd_decompress_payload(data[r.pos :]))
    else:
        br = r

    upem = br.f32()
    asc = br.f32()
    desc = br.f32()
    atom_cnt = br.u32()
    glyph_cnt = br.u32()
    cut_cnt = br.u32()

    a_kinds = [br.u8() for _ in range(atom_cnt)]
    a_winds = [br.u8() for _ in range(atom_cnt)]
    a_bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(atom_cnt)]
    for bi in range(4):
        for i in range(atom_cnt):
            a_bbs[i][bi] = br.zigzag() * inv_q
    a_cmds = read_mtx3_plane(br, atom_cnt, quant)
    atoms = [
        DecodedAtom(a_kinds[i], a_winds[i], tuple(a_bbs[i]), a_cmds[i])  # type: ignore[arg-type]
        for i in range(atom_cnt)
    ]

    gids: list[int] = []
    cur_gid = 0
    for _ in range(glyph_cnt):
        cur_gid += br.zigzag()
        gids.append(cur_gid)
    vtags = [br.u16() for _ in range(glyph_cnt)]
    g_bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(glyph_cnt)]
    for bi in range(4):
        for i in range(glyph_cnt):
            g_bbs[i][bi] = br.zigzag() * inv_q

    ref_counts = [br.varint() for _ in range(glyph_cnt)]
    tot_refs = sum(ref_counts)
    raw_ids = [br.varint() for _ in range(tot_refs)]
    raw_ox = [br.zigzag() * inv_q for _ in range(tot_refs)]
    raw_oy = [br.zigzag() * inv_q for _ in range(tot_refs)]
    raw_sx = [1000 + br.zigzag() for _ in range(tot_refs)] if has_affine else [1000] * tot_refs
    raw_sy = [1000 + br.zigzag() for _ in range(tot_refs)] if has_affine else [1000] * tot_refs

    sclx_deltas: list[dict | None] = [None] * glyph_cnt
    if has_sclx:
        sflags = [br.u8() for _ in range(glyph_cnt)]
        for i, sf in enumerate(sflags):
            if sf:
                adv50 = br.zigzag() * inv_q
                adv100 = br.zigzag() * inv_q
                adv200 = br.zigzag() * inv_q
                npts = br.varint()
                d50 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
                d200 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
                sclx_deltas[i] = {"adv50": adv50, "adv100": adv100, "adv200": adv200, "d50": d50, "d200": d200}

    s_atoms = shared_atoms or []
    glyphs: list[DecodedGlyph] = []
    glyph_atom_refs: list[list[tuple[int, float, float, bool]]] = []
    r_pos = 0
    for i in range(glyph_cnt):
        rc = ref_counts[i]
        refs: list[tuple[int, float, float, bool]] = []
        cmds: list[tuple] = []
        for _ in range(rc):
            rv = raw_ids[r_pos]
            is_sh = (rv & 1) != 0
            aidx = rv >> 1
            ox = raw_ox[r_pos]
            oy = raw_oy[r_pos]
            sx_pm = raw_sx[r_pos]
            sy_pm = raw_sy[r_pos]
            r_pos += 1
            refs.append((aidx, ox, oy, is_sh))
            if eager_reconstruct:
                src = s_atoms[aidx] if is_sh else atoms[aidx]
                ac = scale_commands(src.commands, sx_pm / 1000.0, sy_pm / 1000.0) if (sx_pm != 1000 or sy_pm != 1000) else src.commands
                cmds.extend(_translate_cmds_local(ac, ox, oy))
        glyphs.append(DecodedGlyph(gids[i], vtags[i], tuple(g_bbs[i]), cmds))  # type: ignore[arg-type]
        glyph_atom_refs.append(refs)

    cuts = []
    if cut_cnt > 0:
        cg_idxs = [br.varint() for _ in range(cut_cnt)]
        pcnts = [br.u8() for _ in range(cut_cnt)]
        tot_p = sum(pcnts)
        p_bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(tot_p)]
        for bi in range(4):
            for pi in range(tot_p):
                p_bbs[pi][bi] = br.zigzag() * inv_q
        p_cmds = read_mtx3_plane(br, tot_p, quant)
        p_cur = 0
        for ci in range(cut_cnt):
            pc = pcnts[ci]
            pieces = [(tuple(p_bbs[p_cur + k]), p_cmds[p_cur + k]) for k in range(pc)]
            p_cur += pc
            cuts.append((cg_idxs[ci], pieces))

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


def encode_mst2(
    script_code: str,
    text_sha256: str,
    strings: list[str],
    ayah_skeleton: list[tuple[int, int, list[tuple[int, int, int]]]] | None = None,
    *,
    compress: bool = True,
) -> bytes:
    """Encode MST2 shared script strings + optional canonical Ayah token sequence."""
    body = ByteWriter()
    body.write_str(script_code)
    body.write_str(text_sha256)
    body.u32(len(strings))
    for s in strings:
        body.write_str(s)
    has_skel = ayah_skeleton is not None
    if has_skel and ayah_skeleton is not None:
        body.u32(len(ayah_skeleton))
        for s_no, a_no, _ in ayah_skeleton:
            body.u16(s_no)
            body.u16(a_no)
        for _, _, toks in ayah_skeleton:
            body.varint(len(toks))
        for _, _, toks in ayah_skeleton:
            for str_idx, ttype, waqf in toks:
                body.varint(str_idx)
                body.u8(((waqf & 0x1F) << 3) | (ttype & 0x07))
    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MST2")
    hdr.u16(2)
    hdr.u16((2 if compress else 0) | (1 if has_skel else 0))
    if compress:
        hdr.buf.extend(zstd_v3_compress(raw))
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_mst2(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MST2":
        raise ValueError("Not an MST2 pack")
    _ver = r.u16()
    flags = r.u16()
    has_skel = (flags & 1) != 0
    br = ByteReader(zstd_decompress_payload(data[r.pos :])) if (flags & 2) else r
    sc = br.read_str()
    sha = br.read_str()
    cnt = br.u32()
    strings = [br.read_str() for _ in range(cnt)]
    skel = None
    if has_skel:
        acnt = br.u32()
        sa = [(br.u16(), br.u16()) for _ in range(acnt)]
        tcnts = [br.varint() for _ in range(acnt)]
        skel = []
        for (s_no, a_no), tc in zip(sa, tcnts):
            toks = [(br.varint(), br.u8()) for _ in range(tc)]
            skel.append((s_no, a_no, [(si, tm & 7, (tm >> 3) & 0x1F) for si, tm in toks]))
    return {"scriptCode": sc, "textSha256": sha, "strings": strings, "skeleton": skel}


def encode_mar3(
    quant: int,
    font_id: str,
    script_code: str,
    text_sha256: str,
    unique_words: list[MarUniqueWord2],
    ayahs: list[MarAyahEntry2],
    *,
    use_shared_strings: bool = False,
    has_elasticity: bool = True,
    omit_ayah_tokens: bool = False,
    compress: bool = True,
) -> bytes:
    """Encode MAR3 Columnar SoA word runs with zero-mask sparse steps and optional MST2 skeleton."""
    body = ByteWriter()
    body.write_str(font_id)
    body.write_str(script_code)
    body.write_str(text_sha256)
    body.u32(len(unique_words))
    body.u32(0 if omit_ayah_tokens else len(ayahs))

    if use_shared_strings:
        for uw in unique_words:
            body.varint(max(0, uw.string_idx))
    else:
        for uw in unique_words:
            body.write_str(uw.text)
    for uw in unique_words:
        body.zigzag(int(round(uw.advance * quant)))
    for bi in range(4):
        for uw in unique_words:
            body.zigzag(int(round(uw.tight_box[bi] * quant)))
    if has_elasticity:
        for uw in unique_words:
            body.u8(uw.elasticity & 0xFF)
        for uw in unique_words:
            body.varint(max(0, uw.ss01_alt_idx))

    for uw in unique_words:
        body.varint(len(uw.steps))
        for st in uw.steps:
            # Tuple-local step encoding preserves (glyph_idx <-> xAdv/xOff/yOff) LZ77 correlation for Zstd!
            body.varint(st.glyph_idx)
            xa = int(round(st.x_advance * quant))
            xo = int(round(st.x_offset * quant))
            yo = int(round(st.y_offset * quant))
            m = ((st.flags & 0x1F) << 3) | (1 if xa != 0 else 0) | (2 if xo != 0 else 0) | (4 if yo != 0 else 0)
            body.u8(m)
            if xa != 0:
                body.zigzag(xa)
            if xo != 0:
                body.zigzag(xo)
            if yo != 0:
                body.zigzag(yo)
            body.varint(st.char_start)
            body.varint(max(0, st.char_end - st.char_start))
            body.u8(st.cluster_letter_count)

    if not omit_ayah_tokens:
        for ae in ayahs:
            body.u16(ae.surah)
            body.u16(ae.ayah)
            body.varint(len(ae.tokens))
            for u_idx, ttype, waqf in ae.tokens:
                body.varint(u_idx)
                body.u8(((waqf & 0x1F) << 3) | (ttype & 0x07))

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MAR3")
    hdr.u16(3)
    flags = (1 if use_shared_strings else 0) | (2 if compress else 0) | (4 if has_elasticity else 0) | (8 if omit_ayah_tokens else 0)
    hdr.u16(flags)
    hdr.u16(quant)
    if compress:
        hdr.u32(0)
        hdr.buf.extend(zstd_v3_compress(raw))
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_mar3(
    data: bytes,
    shared_strings: list[str] | None = None,
    mst2_data: dict | None = None,
) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAR3":
        raise ValueError("Not a MAR3 pack")
    if r.u16() != 3:
        raise ValueError("Unsupported MAR3 version")
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    if flags & 2:
        _ = r.u32()
        br = ByteReader(zstd_decompress_payload(data[r.pos :]))
    else:
        br = r
    use_shared = (flags & 1) != 0
    has_elast = (flags & 4) != 0
    omit_toks = (flags & 8) != 0

    font_id = br.read_str()
    script_code = br.read_str()
    text_sha256 = br.read_str()
    uniq_cnt = br.u32()
    ayah_cnt = br.u32()

    if use_shared:
        s_idxs = [br.varint() for _ in range(uniq_cnt)]
        if shared_strings is None and mst2_data is None:
            from .font_catalog import REPO_ROOT

            p_mst2 = REPO_ROOT / "packs" / "scripts" / f"{script_code}.mst2"
            if p_mst2.exists():
                mst2_data = decode_mst2(p_mst2.read_bytes())
        strs = shared_strings if shared_strings is not None else (mst2_data["strings"] if mst2_data else None)
        texts = [strs[si] if strs is not None else "" for si in s_idxs]
    else:
        s_idxs = [-1] * uniq_cnt
        texts = [br.read_str() for _ in range(uniq_cnt)]
    if omit_toks and mst2_data is None:
        from .font_catalog import REPO_ROOT

        p_mst2 = REPO_ROOT / "packs" / "scripts" / f"{script_code}.mst2"
        if p_mst2.exists():
            mst2_data = decode_mst2(p_mst2.read_bytes())
    advs = [br.zigzag() * inv_q for _ in range(uniq_cnt)]
    bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(uniq_cnt)]
    for bi in range(4):
        for i in range(uniq_cnt):
            bbs[i][bi] = br.zigzag() * inv_q
    elasts = [br.u8() for _ in range(uniq_cnt)] if has_elast else [0] * uniq_cnt
    ss01s = [br.varint() for _ in range(uniq_cnt)] if has_elast else [0] * uniq_cnt

    unique_words = []
    idx_by_str: dict[int, int] = {}
    for i in range(uniq_cnt):
        sc = br.varint()
        steps = []
        for _ in range(sc):
            gid = br.varint()
            m = br.u8()
            xa = br.zigzag() * inv_q if (m & 1) else 0.0
            xo = br.zigzag() * inv_q if (m & 2) else 0.0
            yo = br.zigzag() * inv_q if (m & 4) else 0.0
            cs = br.varint()
            clen = br.varint()
            clc = br.u8()
            steps.append({
                "glyph_idx": gid,
                "x_advance": xa,
                "x_offset": xo,
                "y_offset": yo,
                "char_start": cs,
                "char_end": cs + clen,
                "flags": (m >> 3) & 0x1F,
                "cluster_letter_count": clc,
            })
        if s_idxs[i] >= 0 and s_idxs[i] not in idx_by_str:
            idx_by_str[s_idxs[i]] = i
        unique_words.append({
            "text": texts[i],
            "string_idx": s_idxs[i],
            "advance": advs[i],
            "bbox": tuple(bbs[i]),
            "elasticity": elasts[i],
            "ss01_alt_idx": ss01s[i],
            "steps": steps,
        })

    ayahs = []
    if not omit_toks:
        for _ in range(ayah_cnt):
            s_no = br.u16()
            a_no = br.u16()
            tc = br.varint()
            toks = []
            for _ in range(tc):
                ui = br.varint()
                tm = br.u8()
                toks.append((ui, tm & 7, (tm >> 3) & 0x1F))
            ayahs.append({"surah": s_no, "ayah": a_no, "tokens": toks})
    elif mst2_data is not None and mst2_data.get("skeleton"):
        for s_no, a_no, stoks in mst2_data["skeleton"]:
            ayahs.append({
                "surah": s_no,
                "ayah": a_no,
                "tokens": [(idx_by_str.get(si, 0), tt, wf) for si, tt, wf in stoks],
            })

    return {
        "quant": quant,
        "flags": flags,
        "fontId": font_id,
        "scriptCode": script_code,
        "textSha256": text_sha256,
        "uniqueWords": unique_words,
        "ayahs": ayahs,
    }


def encode_map3(
    quant: int,
    page_number: int,
    page_width: float,
    page_height: float,
    lines: list[MapLine2],
    words: list[MapWord2],
    glyphs: list[MapGlyphPlacement],
    marginalia: list[MapMarginalia] | None = None,
    *,
    word_ref_mode: bool = False,
    compress: bool = True,
) -> bytes:
    """Encode MAP3 Columnar SoA Mushaf page layout."""
    marg = marginalia or []
    body = ByteWriter()
    body.f32(page_width)
    body.f32(page_height)
    body.u16(len(lines))
    body.u32(len(words))
    inline_glyphs = [] if word_ref_mode else glyphs
    body.u32(len(inline_glyphs))
    body.u16(len(marg))

    # Lines SoA
    for ln in lines:
        body.u8(ln.line_number)
    for ln in lines:
        body.u8(ln.line_type)
    for ln in lines:
        body.u8(1 if ln.is_centered else 0)
    for ln in lines:
        body.u16(ln.surah_no)
    for ln in lines:
        body.u8(ln.juz_no)
    for ln in lines:
        body.u8(ln.hizb_no)
    for ln in lines:
        body.zigzag(int(round(ln.ink_top * quant)))
    for ln in lines:
        body.zigzag(int(round(ln.ink_bottom * quant)))
    for ln in lines:
        body.zigzag(int(round(ln.content_left * quant)))
    for ln in lines:
        body.zigzag(int(round(ln.content_right * quant)))
    for ln in lines:
        body.varint(ln.word_count)  # first_word_idx is implicit cumulative sum!
    for ln in lines:
        ts = (ln.top_skyline + [ln.ink_top] * 16)[:16]
        for sv in ts:
            body.zigzag(int(round((sv - ln.ink_top) * quant)))
    for ln in lines:
        bs = (ln.bottom_skyline + [ln.ink_bottom] * 16)[:16]
        for sv in bs:
            body.zigzag(int(round((sv - ln.ink_bottom) * quant)))

    # Words SoA
    prev_aid = 0
    for wd in words:
        aid = wd.surah_no * 1000 + wd.ayah_no
        body.zigzag(aid - prev_aid)
        prev_aid = aid
    for wd in words:
        body.u16(wd.word_pos)
    for wd in words:
        body.u8(((wd.waqf_code & 0x1F) << 3) | (wd.token_type & 0x07))
    prev_wx, prev_wy = 0, 0
    for wd in words:
        qx = int(round(wd.x * quant))
        body.zigzag(qx - prev_wx)
        prev_wx = qx
    for wd in words:
        qy = int(round(wd.y * quant))
        body.zigzag(qy - prev_wy)
        prev_wy = qy
    if word_ref_mode:
        for wd in words:
            body.varint(wd.word_variant_idx)
        for wd in words:
            body.zigzag(wd.scale_x_permille - 1000)
    else:
        for wd in words:
            body.write_str(wd.text)
        for wd in words:
            body.zigzag(int(round(wd.advance * quant)))
        for bi in range(4):
            for wd in words:
                body.zigzag(int(round(wd.box[bi] * quant)))
        for wd in words:
            body.varint(wd.glyph_count)

    if not word_ref_mode and inline_glyphs:
        for gl in inline_glyphs:
            body.varint(gl.glyph_idx)
        prev_gx, prev_gy = 0, 0
        for gl in inline_glyphs:
            qx = int(round(gl.x * quant))
            body.zigzag(qx - prev_gx)
            prev_gx = qx
        for gl in inline_glyphs:
            qy = int(round(gl.y * quant))
            body.zigzag(qy - prev_gy)
            prev_gy = qy
        for gl in inline_glyphs:
            body.varint(gl.char_start)
        for gl in inline_glyphs:
            body.varint(max(0, gl.char_end - gl.char_start))
        for gl in inline_glyphs:
            body.u8(gl.flags)
        for gl in inline_glyphs:
            body.u8(gl.cluster_letter_count)

    for mg in marg:
        body.u8(mg.kind)
        body.u16(mg.unit_no)
        body.u8(mg.sub_quarter)
        body.u8(mg.anchor_line)
        body.u16(mg.surah)
        body.u16(mg.ayah)

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MAP3")
    hdr.u16(3)
    hdr.u16(quant)
    hdr.u16(page_number)
    flags = (1 if word_ref_mode else 0) | (2 if len(marg) > 0 else 0) | (4 if compress else 0)
    hdr.u16(flags)
    if compress:
        hdr.u32(0)
        hdr.buf.extend(zstd_v3_compress(raw))
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_map3(data: bytes, mar_data: dict | None = None) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAP3":
        raise ValueError("Not a MAP3 pack")
    if r.u16() != 3:
        raise ValueError("Unsupported MAP3 version")
    quant = r.u16()
    inv_q = 1.0 / quant
    page_no = r.u16()
    flags = r.u16()
    word_ref_mode = (flags & 1) != 0
    has_marg = (flags & 2) != 0
    if flags & 4:
        _ = r.u32()
        br = ByteReader(zstd_decompress_payload(data[r.pos :]))
    else:
        br = r

    pw = br.f32()
    ph = br.f32()
    lcnt = br.u16()
    wcnt = br.u32()
    gcnt = br.u32()
    mcnt = br.u16()

    l_nos = [br.u8() for _ in range(lcnt)]
    l_types = [br.u8() for _ in range(lcnt)]
    l_cents = [br.u8() != 0 for _ in range(lcnt)]
    l_snos = [br.u16() for _ in range(lcnt)]
    l_juz = [br.u8() for _ in range(lcnt)]
    l_hzb = [br.u8() for _ in range(lcnt)]
    l_its = [br.zigzag() * inv_q for _ in range(lcnt)]
    l_ibs = [br.zigzag() * inv_q for _ in range(lcnt)]
    l_cls = [br.zigzag() * inv_q for _ in range(lcnt)]
    l_crs = [br.zigzag() * inv_q for _ in range(lcnt)]
    l_wcs = [br.varint() for _ in range(lcnt)]
    l_tops = [[l_its[i] + br.zigzag() * inv_q for _ in range(16)] for i in range(lcnt)]
    l_bots = [[l_ibs[i] + br.zigzag() * inv_q for _ in range(16)] for i in range(lcnt)]
    lines = []
    fw_cur = 0
    for i in range(lcnt):
        lines.append({
            "line_number": l_nos[i],
            "line_type": l_types[i],
            "is_centered": l_cents[i],
            "surah_no": l_snos[i],
            "juz_no": l_juz[i],
            "hizb_no": l_hzb[i],
            "ink_top": l_its[i],
            "ink_bottom": l_ibs[i],
            "content_left": l_cls[i],
            "content_right": l_crs[i],
            "first_word_idx": fw_cur,
            "word_count": l_wcs[i],
            "top_skyline": l_tops[i],
            "bottom_skyline": l_bots[i],
        })
        fw_cur += l_wcs[i]

    aids: list[int] = []
    cur_aid = 0
    for _ in range(wcnt):
        cur_aid += br.zigzag()
        aids.append(cur_aid)
    w_pos = [br.u16() for _ in range(wcnt)]
    w_meta = [br.u8() for _ in range(wcnt)]
    w_xs: list[float] = []
    w_ys: list[float] = []
    cur_q = 0
    for _ in range(wcnt):
        cur_q += br.zigzag()
        w_xs.append(cur_q * inv_q)
    cur_q = 0
    for _ in range(wcnt):
        cur_q += br.zigzag()
        w_ys.append(cur_q * inv_q)

    uwords = mar_data["uniqueWords"] if (word_ref_mode and mar_data is not None) else None
    words = []
    reconstructed_glyphs: list[dict] = []
    if word_ref_mode:
        vidxs = [br.varint() for _ in range(wcnt)]
        sxs = [(1000 + br.zigzag()) / 1000.0 for _ in range(wcnt)]
        for i in range(wcnt):
            aid, wp, tm, wx, wy = aids[i], w_pos[i], w_meta[i], w_xs[i], w_ys[i]
            ttype, waqf = tm & 7, (tm >> 3) & 0x1F
            vidx, sx = vidxs[i], sxs[i]
            if uwords is not None:
                uw = uwords[vidx]
                fg = len(reconstructed_glyphs)
                pen_x = wx
                for st in uw["steps"]:
                    reconstructed_glyphs.append({
                        "glyph_idx": st["glyph_idx"],
                        "x": pen_x + st["x_offset"] * sx,
                        "y": wy - st["y_offset"],
                        "char_start": st["char_start"],
                        "char_end": st["char_end"],
                        "flags": st["flags"],
                        "cluster_letter_count": st["cluster_letter_count"],
                    })
                    pen_x += st["x_advance"] * sx
                bb = uw["bbox"]
                words.append({
                    "surah_no": aid // 1000,
                    "ayah_no": aid % 1000,
                    "word_pos": wp,
                    "token_type": ttype,
                    "waqf_code": waqf,
                    "word_variant_idx": vidx,
                    "scale_x": sx,
                    "text": uw["text"],
                    "x": wx,
                    "y": wy,
                    "advance": uw["advance"] * sx,
                    "bbox": (wx + bb[0] * sx, wy + bb[1], wx + bb[2] * sx, wy + bb[3]),
                    "first_glyph_idx": fg,
                    "glyph_count": len(reconstructed_glyphs) - fg,
                })
            else:
                words.append({
                    "surah_no": aid // 1000,
                    "ayah_no": aid % 1000,
                    "word_pos": wp,
                    "token_type": ttype,
                    "waqf_code": waqf,
                    "word_variant_idx": vidx,
                    "scale_x": sx,
                    "text": "",
                    "x": wx,
                    "y": wy,
                    "advance": 0.0,
                    "bbox": (wx, wy, wx, wy),
                    "first_glyph_idx": 0,
                    "glyph_count": 0,
                })
        glyphs = reconstructed_glyphs
    else:
        texts = [br.read_str() for _ in range(wcnt)]
        advs = [br.zigzag() * inv_q for _ in range(wcnt)]
        wbbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(wcnt)]
        for bi in range(4):
            for i in range(wcnt):
                wbbs[i][bi] = br.zigzag() * inv_q
        gcs = [br.varint() for _ in range(wcnt)]
        fg_c = 0
        for i in range(wcnt):
            aid, wp, tm, wx, wy = aids[i], w_pos[i], w_meta[i], w_xs[i], w_ys[i]
            words.append({
                "surah_no": aid // 1000,
                "ayah_no": aid % 1000,
                "word_pos": wp,
                "token_type": tm & 7,
                "waqf_code": (tm >> 3) & 0x1F,
                "text": texts[i],
                "x": wx,
                "y": wy,
                "advance": advs[i],
                "bbox": tuple(wbbs[i]),
                "first_glyph_idx": fg_c,
                "glyph_count": gcs[i],
            })
            fg_c += gcs[i]
        ggids = [br.varint() for _ in range(gcnt)]
        gxs: list[float] = []
        gys: list[float] = []
        cq = 0
        for _ in range(gcnt):
            cq += br.zigzag()
            gxs.append(cq * inv_q)
        cq = 0
        for _ in range(gcnt):
            cq += br.zigzag()
            gys.append(cq * inv_q)
        gcss = [br.varint() for _ in range(gcnt)]
        gclens = [br.varint() for _ in range(gcnt)]
        gflags = [br.u8() for _ in range(gcnt)]
        gclcs = [br.u8() for _ in range(gcnt)]
        glyphs = [
            {
                "glyph_idx": ggids[k],
                "x": gxs[k],
                "y": gys[k],
                "char_start": gcss[k],
                "char_end": gcss[k] + gclens[k],
                "flags": gflags[k],
                "cluster_letter_count": gclcs[k],
            }
            for k in range(gcnt)
        ]

    marginalia = [
        {"kind": br.u8(), "unit_no": br.u16(), "sub_quarter": br.u8(), "anchor_line": br.u8(), "surah": br.u16(), "ayah": br.u16()}
        for _ in range(mcnt)
    ] if (has_marg or mcnt > 0) else []

    return {
        "quant": quant,
        "pageNumber": page_no,
        "pageWidth": pw,
        "pageHeight": ph,
        "flags": flags,
        "lines": lines,
        "words": words,
        "glyphs": glyphs,
        "marginalia": marginalia,
    }


def encode_mjuz(juz_no: int, page_entries: list[tuple[int, bytes, bytes]]) -> bytes:
    """Pack contiguous Juz pages [(page_no, map_uncompressed_or_comp, mag_uncompressed_or_comp)] into solid Zstd-22."""
    body = ByteWriter()
    body.u16(juz_no)
    body.u16(len(page_entries))
    for pno, _, _ in page_entries:
        body.u16(pno)
    for _, mp_b, mg_b in page_entries:
        body.u32(len(mp_b))
        body.u32(len(mg_b))
    for _, mp_b, mg_b in page_entries:
        body.buf.extend(mp_b)
        body.buf.extend(mg_b)
    hdr = ByteWriter()
    hdr.buf.extend(b"MJUZ")
    hdr.u16(3)
    hdr.buf.extend(zstd_v3_compress(body.finish()))
    return hdr.finish()


def decode_mjuz(data: bytes) -> dict[int, tuple[bytes, bytes]]:
    """Decode solid MJUZ archive into {page_no: (map_bytes, mag_bytes)}."""
    r = ByteReader(data)
    if r.magic() != "MJUZ":
        raise ValueError("Not an MJUZ archive")
    _ver = r.u16()
    br = ByteReader(zstd_decompress_payload(data[r.pos :]))
    _juz = br.u16()
    cnt = br.u16()
    pnos = [br.u16() for _ in range(cnt)]
    lens = [(br.u32(), br.u32()) for _ in range(cnt)]
    out: dict[int, tuple[bytes, bytes]] = {}
    for pno, (ml, gl) in zip(pnos, lens):
        mp = bytes(br.data[br.pos : br.pos + ml])
        br.pos += ml
        mg = bytes(br.data[br.pos : br.pos + gl])
        br.pos += gl
        out[pno] = (mp, mg)
    return out
