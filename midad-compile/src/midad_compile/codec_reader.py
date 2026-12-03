"""Binary decoders for MIDAD1 pack files (MAG1, MAR1, MAP1, MAS1)."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import zstandard as zstd


class ByteReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def magic(self) -> str:
        s = self.data[self.pos : self.pos + 4].decode("ascii")
        self.pos += 4
        return s

    def u8(self) -> int:
        b = self.data[self.pos]
        self.pos += 1
        return b

    def u16(self) -> int:
        v = struct.unpack_from("<H", self.data, self.pos)[0]
        self.pos += 2
        return v

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return v

    def f32(self) -> float:
        v = struct.unpack_from("<f", self.data, self.pos)[0]
        self.pos += 4
        return v

    def varint(self) -> int:
        res = 0
        shift = 0
        while True:
            b = self.data[self.pos]
            self.pos += 1
            res |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                return res
            shift += 7

    def zigzag(self) -> int:
        v = self.varint()
        return (v >> 1) ^ -(v & 1)

    def read_str(self) -> str:
        n = self.varint()
        s = self.data[self.pos : self.pos + n].decode("utf-8")
        self.pos += n
        return s

    def read_commands(self, quant: int) -> list[tuple]:
        cnt = self.varint()
        inv_q = 1.0 / quant
        cx = 0
        cy = 0
        cmds: list[tuple] = []

        def npt() -> tuple[float, float]:
            nonlocal cx, cy
            cx += self.zigzag()
            cy += self.zigzag()
            return cx * inv_q, cy * inv_q

        for _ in range(cnt):
            op = self.u8()
            if op == 0:
                cmds.append(("M", *npt()))
            elif op == 1:
                cmds.append(("L", *npt()))
            elif op == 2:
                cmds.append(("Q", *npt(), *npt()))
            elif op == 3:
                cmds.append(("C", *npt(), *npt(), *npt()))
            else:
                cmds.append(("Z",))
        return cmds


@dataclass
class DecodedGlyph:
    native_gid: int
    variant_tag: int
    bbox: tuple[float, float, float, float]
    commands: list[tuple]


@dataclass
class DecodedMag1:
    quant: int
    units_per_em: float
    ascender: float
    descender: float
    glyphs: list[DecodedGlyph]
    cut_ligatures: list[tuple[int, list[tuple[tuple[float, float, float, float], list[tuple]]]]]


def decode_mag1(data: bytes) -> DecodedMag1:
    r = ByteReader(data)
    if r.magic() != "MAG1":
        raise ValueError("Not a MAG1 pack")
    ver = r.u16()
    if ver != 1:
        raise ValueError(f"Unsupported MAG1 version {ver}")
    quant = r.u16()
    inv_q = 1.0 / quant
    upem = r.f32()
    asc = r.f32()
    desc = r.f32()
    glyph_cnt = r.u32()
    cut_cnt = r.u32()

    glyphs: list[DecodedGlyph] = []
    for _ in range(glyph_cnt):
        gid = r.u32()
        vtag = r.u16()
        bb = (r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q)
        cmds = r.read_commands(quant)
        glyphs.append(DecodedGlyph(gid, vtag, bb, cmds))

    cuts = []
    for _ in range(cut_cnt):
        g_idx = r.varint()
        pcnt = r.u8()
        pieces = []
        for _ in range(pcnt):
            bb = (r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q)
            cmds = r.read_commands(quant)
            pieces.append((bb, cmds))
        cuts.append((g_idx, pieces))

    return DecodedMag1(quant, upem, asc, desc, glyphs, cuts)


def decode_mar1(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAR1":
        raise ValueError("Not a MAR1 pack")
    if r.u16() != 1:
        raise ValueError("Unsupported MAR1 version")
    quant = r.u16()
    inv_q = 1.0 / quant
    font_id = r.read_str()
    script_code = r.read_str()
    text_sha256 = r.read_str()
    uniq_cnt = r.u32()
    ayah_cnt = r.u32()

    unique_words = []
    for _ in range(uniq_cnt):
        text = r.read_str()
        adv = r.zigzag() * inv_q
        bb = (r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q)
        scnt = r.varint()
        steps = []
        for _ in range(scnt):
            steps.append(
                {
                    "glyph_idx": r.varint(),
                    "x_advance": r.zigzag() * inv_q,
                    "x_offset": r.zigzag() * inv_q,
                    "y_offset": r.zigzag() * inv_q,
                    "char_start": r.varint(),
                    "char_end": r.varint(),
                    "flags": r.u8(),
                    "cluster_letter_count": r.u8(),
                }
            )
        unique_words.append({"text": text, "advance": adv, "bbox": bb, "steps": steps})

    ayahs = []
    for _ in range(ayah_cnt):
        s = r.u16()
        a = r.u16()
        tcnt = r.varint()
        toks = [(r.varint(), r.u8()) for _ in range(tcnt)]
        ayahs.append({"surah": s, "ayah": a, "tokens": toks})

    return {
        "quant": quant,
        "fontId": font_id,
        "scriptCode": script_code,
        "textSha256": text_sha256,
        "uniqueWords": unique_words,
        "ayahs": ayahs,
    }


def decode_map1(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAP1":
        raise ValueError("Not a MAP1 pack")
    if r.u16() != 1:
        raise ValueError("Unsupported MAP1 version")
    quant = r.u16()
    inv_q = 1.0 / quant
    page_no = r.u16()
    pw = r.f32()
    ph = r.f32()
    lcnt = r.u16()
    wcnt = r.u16()
    gcnt = r.u32()

    lines = []
    for _ in range(lcnt):
        lines.append(
            {
                "line_number": r.u8(),
                "line_type": r.u8(),
                "is_centered": r.u8() != 0,
                "surah_no": r.u16(),
                "juz_no": r.u8(),
                "hizb_no": r.u8(),
                "ink_top": r.zigzag() * inv_q,
                "ink_bottom": r.zigzag() * inv_q,
                "content_left": r.zigzag() * inv_q,
                "content_right": r.zigzag() * inv_q,
                "first_word_idx": r.varint(),
                "word_count": r.varint(),
            }
        )

    words = []
    for _ in range(wcnt):
        words.append(
            {
                "surah_no": r.u16(),
                "ayah_no": r.u16(),
                "word_pos": r.u16(),
                "token_type": r.u8(),
                "text": r.read_str(),
                "x": r.zigzag() * inv_q,
                "y": r.zigzag() * inv_q,
                "advance": r.zigzag() * inv_q,
                "bbox": (r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q, r.zigzag() * inv_q),
                "first_glyph_idx": r.varint(),
                "glyph_count": r.varint(),
            }
        )

    glyphs = []
    for _ in range(gcnt):
        glyphs.append(
            {
                "glyph_idx": r.varint(),
                "x": r.zigzag() * inv_q,
                "y": r.zigzag() * inv_q,
                "char_start": r.varint(),
                "char_end": r.varint(),
                "flags": r.u8(),
                "cluster_letter_count": r.u8(),
            }
        )

    return {
        "quant": quant,
        "pageNumber": page_no,
        "pageWidth": pw,
        "pageHeight": ph,
        "lines": lines,
        "words": words,
        "glyphs": glyphs,
    }


def decode_mas1(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAS1":
        raise ValueError("Not a MAS1 pack")
    if r.u16() != 1:
        raise ValueError("Unsupported MAS1 version")
    script_code = r.read_str()
    text_sha256 = r.read_str()
    cnt = r.u32()
    groups: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for _ in range(cnt):
        s = r.u16()
        a = r.u16()
        wp = r.u16()
        sc = r.u8()
        groups[(s, a, wp)] = [(r.varint(), r.varint(), r.u8()) for _ in range(sc)]
    return {"scriptCode": script_code, "textSha256": text_sha256, "groups": groups}


# ---------------------------------------------------------------------------
# MIDAD v2 Decoders: MAG2, MST1, MAR2, MAP2 (+ universal MAG/MAR/MAP helpers)
# ---------------------------------------------------------------------------


def zstd_decompress_payload(comp: bytes, dict_bytes: bytes | None = None) -> bytes:
    if dict_bytes:
        ddict = zstd.ZstdCompressionDict(dict_bytes)
        return zstd.ZstdDecompressor(dict_data=ddict).decompress(comp)
    return zstd.ZstdDecompressor().decompress(comp)


def read_mtx_contours(r: ByteReader, quant: int) -> list[tuple]:
    contour_cnt = r.varint()
    inv_q = 1.0 / quant
    cmds: list[tuple] = []

    for _ in range(contour_cnt):
        op_cnt = r.varint()
        n_op_bytes = (op_cnt + 3) // 4
        op_bytes = r.data[r.pos : r.pos + n_op_bytes]
        r.pos += n_op_bytes
        ops = [(op_bytes[i >> 2] >> ((i & 3) * 2)) & 3 for i in range(op_cnt)]

        n_pts = 1  # start M
        for ov in ops:
            if ov == 0 or ov == 2:
                n_pts += 1
            elif ov == 1:
                n_pts += 2

        dxs = [r.zigzag() for _ in range(n_pts)]
        dys = [r.zigzag() for _ in range(n_pts)]
        pts_q: list[tuple[int, int]] = []
        cx, cy = 0, 0
        for dx, dy in zip(dxs, dys):
            cx += dx
            cy += dy
            pts_q.append((cx, cy))

        sx_q, sy_q = pts_q[0]
        cmds.append(("M", sx_q * inv_q, sy_q * inv_q))
        pidx = 1
        # Collect per-op point indices first so implied midpoints peek ctrl_{i+1} cleanly
        op_pt_indices: list[tuple[int, int]] = []
        for ov in ops:
            op_pt_indices.append((ov, pidx))
            if ov == 0 or ov == 2:
                pidx += 1
            elif ov == 1:
                pidx += 2

        for oi, (ov, pi) in enumerate(op_pt_indices):
            if ov == 0:
                px, py = pts_q[pi]
                cmds.append(("L", px * inv_q, py * inv_q))
            elif ov == 1:
                cx_q, cy_q = pts_q[pi]
                ex_q, ey_q = pts_q[pi + 1]
                cmds.append(("Q", cx_q * inv_q, cy_q * inv_q, ex_q * inv_q, ey_q * inv_q))
            elif ov == 2:
                cx_q, cy_q = pts_q[pi]
                if oi + 1 < len(op_pt_indices):
                    _, npi = op_pt_indices[oi + 1]
                    ncx_q, ncy_q = pts_q[npi]
                    ex_f = 0.5 * (cx_q + ncx_q) * inv_q
                    ey_f = 0.5 * (cy_q + ncy_q) * inv_q
                else:
                    ex_f, ey_f = sx_q * inv_q, sy_q * inv_q
                cmds.append(("Q", cx_q * inv_q, cy_q * inv_q, ex_f, ey_f))
            else:
                cmds.append(("Z",))
    return cmds


def _translate_cmds_local(cmds: list[tuple], dx: float, dy: float) -> list[tuple]:
    out: list[tuple] = []
    for c in cmds:
        op = c[0]
        if op in ("M", "L"):
            out.append((op, c[1] + dx, c[2] + dy))
        elif op == "Q":
            out.append(("Q", c[1] + dx, c[2] + dy, c[3] + dx, c[4] + dy))
        elif op == "C":
            out.append(("C", c[1] + dx, c[2] + dy, c[3] + dx, c[4] + dy, c[5] + dx, c[6] + dy))
        else:
            out.append(("Z",))
    return out


@dataclass
class DecodedAtom:
    kind: int
    winding_meta: int
    bbox: tuple[float, float, float, float]
    commands: list[tuple]


@dataclass
class DecodedMag2(DecodedMag1):
    flags: int = 0
    atoms: list[DecodedAtom] = field(default_factory=list)
    glyph_atom_refs: list[list[tuple[int, float, float, bool]]] = field(default_factory=list)
    sclx_deltas: list[dict | None] = field(default_factory=list)


def decode_mag2(
    data: bytes,
    dict_bytes: bytes | None = None,
    shared_atoms: list[DecodedAtom] | None = None,
) -> DecodedMag2:
    r = ByteReader(data)
    if r.magic() != "MAG2":
        raise ValueError("Not a MAG2 pack")
    ver = r.u16()
    if ver != 2:
        raise ValueError(f"Unsupported MAG2 version {ver}")
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    if flags & 2:
        _dict_id = r.u32()
        body_bytes = zstd_decompress_payload(data[r.pos :], dict_bytes=dict_bytes)
        br = ByteReader(body_bytes)
    else:
        br = r

    upem = br.f32()
    asc = br.f32()
    desc = br.f32()
    atom_cnt = br.u32()
    glyph_cnt = br.u32()
    cut_cnt = br.u32()

    atoms: list[DecodedAtom] = []
    for _ in range(atom_cnt):
        kind = br.u8()
        wmeta = br.u8()
        bb = (br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q)
        cmds = read_mtx_contours(br, quant)
        atoms.append(DecodedAtom(kind, wmeta, bb, cmds))

    s_atoms = shared_atoms or []
    glyphs: list[DecodedGlyph] = []
    glyph_atom_refs: list[list[tuple[int, float, float, bool]]] = []
    sclx_deltas: list[dict | None] = []

    for _ in range(glyph_cnt):
        gid = br.u32()
        vtag = br.u16()
        bb = (br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q)
        ref_cnt = br.varint()
        refs: list[tuple[int, float, float, bool]] = []
        reconstructed: list[tuple] = []
        for _ in range(ref_cnt):
            rv = br.varint()
            is_shared = (rv & 1) != 0
            aidx = rv >> 1
            ox = br.zigzag() * inv_q
            oy = br.zigzag() * inv_q
            refs.append((aidx, ox, oy, is_shared))
            src_atom = s_atoms[aidx] if is_shared else atoms[aidx]
            reconstructed.extend(_translate_cmds_local(src_atom.commands, ox, oy))
        sflag = br.u8()
        if sflag == 1:
            adv50 = br.zigzag() * inv_q
            adv100 = br.zigzag() * inv_q
            adv200 = br.zigzag() * inv_q
            npts = br.varint()
            d50 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
            d200 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
            sclx_deltas.append(
                {"adv50": adv50, "adv100": adv100, "adv200": adv200, "d50": d50, "d200": d200}
            )
        else:
            sclx_deltas.append(None)
        glyphs.append(DecodedGlyph(gid, vtag, bb, reconstructed))
        glyph_atom_refs.append(refs)

    cuts = []
    for _ in range(cut_cnt):
        g_idx = br.varint()
        pcnt = br.u8()
        pieces = []
        for _ in range(pcnt):
            bb = (br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q)
            cmds = read_mtx_contours(br, quant)
            pieces.append((bb, cmds))
        cuts.append((g_idx, pieces))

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


def decode_mag_any(
    data: bytes,
    dict_bytes: bytes | None = None,
    shared_atoms: list[DecodedAtom] | None = None,
    *,
    eager_reconstruct: bool = True,
) -> DecodedMag1:
    if data[:4] == b"MAG4":
        from .v4_codec import decode_mag4

        return decode_mag4(
            data,
            shared_atoms=shared_atoms,
            dict_bytes=dict_bytes,
            eager_reconstruct=eager_reconstruct,
        )
    if data[:4] == b"MAG3":
        from .v3_codec import decode_mag3

        return decode_mag3(data, shared_atoms=shared_atoms, eager_reconstruct=eager_reconstruct)
    if data[:4] == b"MAG2":
        return decode_mag2(data, dict_bytes=dict_bytes, shared_atoms=shared_atoms)
    return decode_mag1(data)


def decode_mst1(data: bytes) -> dict:
    if data[:4] == b"MST2":
        from .v3_codec import decode_mst2

        return decode_mst2(data)
    r = ByteReader(data)
    if r.magic() != "MST1":
        raise ValueError("Not an MST1 pack")
    _ver = r.u16()
    flags = r.u16()
    br = ByteReader(zstd_decompress_payload(data[r.pos :])) if (flags & 2) else r
    sc = br.read_str()
    sha = br.read_str()
    cnt = br.u32()
    strings = [br.read_str() for _ in range(cnt)]
    return {"scriptCode": sc, "textSha256": sha, "strings": strings}


def decode_mar2(
    data: bytes,
    shared_strings: list[str] | None = None,
    dict_bytes: bytes | None = None,
) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAR2":
        raise ValueError("Not a MAR2 pack")
    if r.u16() != 2:
        raise ValueError("Unsupported MAR2 version")
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    if flags & 2:
        _did = r.u32()
        br = ByteReader(zstd_decompress_payload(data[r.pos :], dict_bytes=dict_bytes))
    else:
        br = r

    use_shared = (flags & 1) != 0
    has_elast = (flags & 4) != 0
    font_id = br.read_str()
    script_code = br.read_str()
    text_sha256 = br.read_str()
    uniq_cnt = br.u32()
    ayah_cnt = br.u32()

    unique_words = []
    for _ in range(uniq_cnt):
        if use_shared:
            s_idx = br.varint()
            text = shared_strings[s_idx] if shared_strings is not None else ""
        else:
            s_idx = -1
            text = br.read_str()
        adv = br.zigzag() * inv_q
        bb = (br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q)
        elast = br.u8() if has_elast else 0
        ss01 = br.varint() if has_elast else 0
        scnt = br.varint()
        steps = []
        for _ in range(scnt):
            steps.append(
                {
                    "glyph_idx": br.varint(),
                    "x_advance": br.zigzag() * inv_q,
                    "x_offset": br.zigzag() * inv_q,
                    "y_offset": br.zigzag() * inv_q,
                    "char_start": br.varint(),
                    "char_end": br.varint(),
                    "flags": br.u8(),
                    "cluster_letter_count": br.u8(),
                }
            )
        unique_words.append(
            {
                "text": text,
                "string_idx": s_idx,
                "advance": adv,
                "bbox": bb,
                "elasticity": elast,
                "ss01_alt_idx": ss01,
                "steps": steps,
            }
        )

    ayahs = []
    for _ in range(ayah_cnt):
        s = br.u16()
        a = br.u16()
        tcnt = br.varint()
        toks = []
        for _ in range(tcnt):
            ui = br.varint()
            tm = br.u8()
            toks.append((ui, tm & 7, (tm >> 3) & 0x1F))
        ayahs.append({"surah": s, "ayah": a, "tokens": toks})

    return {
        "quant": quant,
        "flags": flags,
        "fontId": font_id,
        "scriptCode": script_code,
        "textSha256": text_sha256,
        "uniqueWords": unique_words,
        "ayahs": ayahs,
    }


def decode_mar_any(
    data: bytes,
    shared_strings: list[str] | None = None,
    dict_bytes: bytes | None = None,
    mst2_data: dict | None = None,
) -> dict:
    if data[:4] == b"MAR3":
        from .v3_codec import decode_mar3

        return decode_mar3(data, shared_strings=shared_strings, mst2_data=mst2_data)
    if data[:4] == b"MAR2":
        return decode_mar2(data, shared_strings=shared_strings, dict_bytes=dict_bytes)
    return decode_mar1(data)


def decode_map2(
    data: bytes,
    mar_data: dict | None = None,
    dict_bytes: bytes | None = None,
) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAP2":
        raise ValueError("Not a MAP2 pack")
    if r.u16() != 2:
        raise ValueError("Unsupported MAP2 version")
    quant = r.u16()
    inv_q = 1.0 / quant
    page_no = r.u16()
    flags = r.u16()
    word_ref_mode = (flags & 1) != 0
    has_marg = (flags & 2) != 0
    if flags & 4:
        _did = r.u32()
        br = ByteReader(zstd_decompress_payload(data[r.pos :], dict_bytes=dict_bytes))
    else:
        br = r

    pw = br.f32()
    ph = br.f32()
    lcnt = br.u16()
    wcnt = br.u32()
    gcnt = br.u32()
    mcnt = br.u16()

    lines = []
    for _ in range(lcnt):
        ln_no = br.u8()
        lt = br.u8()
        ic = br.u8() != 0
        sno = br.u16()
        juz = br.u8()
        hzb = br.u8()
        it = br.zigzag() * inv_q
        ib = br.zigzag() * inv_q
        cl = br.zigzag() * inv_q
        cr = br.zigzag() * inv_q
        fw = br.varint()
        wc = br.varint()
        top_sky = [it + br.zigzag() * inv_q for _ in range(16)]
        bot_sky = [ib + br.zigzag() * inv_q for _ in range(16)]
        lines.append(
            {
                "line_number": ln_no,
                "line_type": lt,
                "is_centered": ic,
                "surah_no": sno,
                "juz_no": juz,
                "hizb_no": hzb,
                "ink_top": it,
                "ink_bottom": ib,
                "content_left": cl,
                "content_right": cr,
                "first_word_idx": fw,
                "word_count": wc,
                "top_skyline": top_sky,
                "bottom_skyline": bot_sky,
            }
        )

    words = []
    reconstructed_glyphs: list[dict] = []
    uwords = mar_data["uniqueWords"] if (word_ref_mode and mar_data is not None) else None

    for _ in range(wcnt):
        sno = br.u16()
        ano = br.u16()
        wpos = br.u16()
        tmeta = br.u8()
        ttype = tmeta & 7
        waqf = (tmeta >> 3) & 0x1F
        wx = br.zigzag() * inv_q
        wy = br.zigzag() * inv_q
        if word_ref_mode:
            vidx = br.varint()
            sx_pm = br.u16()
            sx = sx_pm / 1000.0
            if uwords is not None:
                uw = uwords[vidx]
                fg = len(reconstructed_glyphs)
                pen_x = wx
                for st in uw["steps"]:
                    reconstructed_glyphs.append(
                        {
                            "glyph_idx": st["glyph_idx"],
                            "x": pen_x + st["x_offset"] * sx,
                            "y": wy - st["y_offset"],
                            "char_start": st["char_start"],
                            "char_end": st["char_end"],
                            "flags": st["flags"],
                            "cluster_letter_count": st["cluster_letter_count"],
                        }
                    )
                    pen_x += st["x_advance"] * sx
                bb = uw["bbox"]
                w_adv = uw["advance"] * sx
                words.append(
                    {
                        "surah_no": sno,
                        "ayah_no": ano,
                        "word_pos": wpos,
                        "token_type": ttype,
                        "waqf_code": waqf,
                        "word_variant_idx": vidx,
                        "scale_x": sx,
                        "text": uw["text"],
                        "x": wx,
                        "y": wy,
                        "advance": w_adv,
                        "bbox": (
                            wx + bb[0] * sx,
                            wy + bb[1],
                            wx + bb[2] * sx,
                            wy + bb[3],
                        ),
                        "first_glyph_idx": fg,
                        "glyph_count": len(reconstructed_glyphs) - fg,
                    }
                )
            else:
                words.append(
                    {
                        "surah_no": sno,
                        "ayah_no": ano,
                        "word_pos": wpos,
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
                    }
                )
        else:
            txt = br.read_str()
            adv = br.zigzag() * inv_q
            bb = (br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q)
            fg = br.varint()
            gc = br.varint()
            words.append(
                {
                    "surah_no": sno,
                    "ayah_no": ano,
                    "word_pos": wpos,
                    "token_type": ttype,
                    "waqf_code": waqf,
                    "text": txt,
                    "x": wx,
                    "y": wy,
                    "advance": adv,
                    "bbox": bb,
                    "first_glyph_idx": fg,
                    "glyph_count": gc,
                }
            )

    glyphs = reconstructed_glyphs if word_ref_mode else [
        {
            "glyph_idx": br.varint(),
            "x": br.zigzag() * inv_q,
            "y": br.zigzag() * inv_q,
            "char_start": br.varint(),
            "char_end": br.varint(),
            "flags": br.u8(),
            "cluster_letter_count": br.u8(),
        }
        for _ in range(gcnt)
    ]

    marginalia = [
        {
            "kind": br.u8(),
            "unit_no": br.u16(),
            "sub_quarter": br.u8(),
            "anchor_line": br.u8(),
            "surah": br.u16(),
            "ayah": br.u16(),
        }
        for _ in range(mcnt)
    ] if has_marg or mcnt > 0 else []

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


def decode_map_any(
    data: bytes,
    mar_data: dict | None = None,
    dict_bytes: bytes | None = None,
) -> dict:
    if data[:4] == b"MAP3":
        from .v3_codec import decode_map3

        return decode_map3(data, mar_data=mar_data)
    if data[:4] == b"MAP2":
        return decode_map2(data, mar_data=mar_data, dict_bytes=dict_bytes)
    return decode_map1(data)


def decode_qvo2(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "QVO2":
        raise ValueError("Not a QVO2 pack")
    _ver = r.u16()
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    br = ByteReader(zstd_decompress_payload(data[r.pos :])) if (flags & 2) else r
    cnt = br.u32()
    items = []
    for _ in range(cnt):
        key = br.read_str()
        kind = br.u8()
        bb = (br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q, br.zigzag() * inv_q)
        cmds = read_mtx_contours(br, quant)
        items.append({"key": key, "kind": kind, "bbox": bb, "commands": cmds})
    return {"quant": quant, "items": items}


def decode_mat1(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MAT1":
        raise ValueError("Not a MAT1 pack")
    _ver = r.u16()
    reciter = r.read_str()
    n_verses = r.u32()
    verses = []
    for _ in range(n_verses):
        s = r.u16()
        a = r.u16()
        v_start = r.varint()
        v_end = v_start + r.varint()
        n_segs = r.varint()
        segs = []
        prev = v_start
        for _ in range(n_segs):
            wp = r.varint()
            ss = prev + r.zigzag()
            ee = ss + r.varint()
            segs.append((wp, ss, ee))
            prev = ee
        verses.append((s, a, v_start, v_end, segs))
    return {"reciter": reciter, "verses": verses}


def decode_mrm1(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MRM1":
        raise ValueError("Not a MRM1 pack")
    _ver = r.u16()
    n_roots = r.u32()
    roots = [r.read_str() for _ in range(n_roots)]
    n_wr = r.u32()
    word_roots = []
    prev_aid = 0
    for _ in range(n_wr):
        aid = prev_aid + r.zigzag()
        prev_aid = aid
        wp = r.u16()
        ridx = r.varint()
        word_roots.append((aid // 1000, aid % 1000, wp, ridx))
    n_mut = r.u32()
    mut = []
    for _ in range(n_mut):
        pid = r.varint()
        ans = r.u16()
        ana = r.u16()
        noccs = r.varint()
        occs = [(r.u16(), r.u16(), r.u16(), r.u16()) for _ in range(noccs)]
        mut.append((pid, ans, ana, occs))
    n_riw = r.u16()
    diffs = {}
    for _ in range(n_riw):
        rc = r.read_str()
        nd = r.u32()
        diffs[rc] = [(r.u16(), r.u16(), r.u16(), r.u8()) for _ in range(nd)]
    return {"roots": roots, "wordRoots": word_roots, "mutashabihat": mut, "riwayahDiffs": diffs}
