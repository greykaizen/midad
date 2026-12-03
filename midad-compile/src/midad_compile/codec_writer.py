"""Binary encoders/decoders for the MIDAD1 pack format (MAG1, MAR1, MAP1, MAS1)."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

import zstandard as zstd

# Opcode tags matching MIDAD1 spec
OP_M = 0
OP_L = 1
OP_Q = 2
OP_C = 3
OP_Z = 4
OP_MAP = {"M": OP_M, "L": OP_L, "Q": OP_Q, "C": OP_C, "Z": OP_Z}


class ByteWriter:
    def __init__(self) -> None:
        self.buf = bytearray()

    def u8(self, v: int) -> None:
        self.buf.append(v & 0xFF)

    def u16(self, v: int) -> None:
        self.buf.extend(struct.pack("<H", v))

    def u32(self, v: int) -> None:
        self.buf.extend(struct.pack("<I", v))

    def f32(self, v: float) -> None:
        self.buf.extend(struct.pack("<f", v))

    def varint(self, v: int) -> None:
        if v < 0:
            raise ValueError(f"varint must be >= 0, got {v}")
        while v >= 0x80:
            self.buf.append((v & 0x7F) | 0x80)
            v >>= 7
        self.buf.append(v)

    def zigzag(self, v: int) -> None:
        uv = ((v << 1) ^ (v >> 63)) & 0xFFFFFFFF
        self.varint(uv)

    def write_str(self, s: str) -> None:
        raw = s.encode("utf-8")
        self.varint(len(raw))
        self.buf.extend(raw)

    def write_commands(self, cmds: list[tuple], quant: int) -> None:
        self.varint(len(cmds))
        cur_x = 0
        cur_y = 0

        def qpt(x: float, y: float) -> tuple[int, int]:
            nonlocal cur_x, cur_y
            qx = int(round(x * quant))
            qy = int(round(y * quant))
            dx = qx - cur_x
            dy = qy - cur_y
            cur_x = qx
            cur_y = qy
            return dx, dy

        for cmd in cmds:
            op_name = cmd[0]
            op = OP_MAP[op_name]
            self.u8(op)
            if op == OP_M or op == OP_L:
                dx, dy = qpt(cmd[1], cmd[2])
                self.zigzag(dx)
                self.zigzag(dy)
            elif op == OP_Q:
                for i in (1, 3):
                    dx, dy = qpt(cmd[i], cmd[i + 1])
                    self.zigzag(dx)
                    self.zigzag(dy)
            elif op == OP_C:
                for i in (1, 3, 5):
                    dx, dy = qpt(cmd[i], cmd[i + 1])
                    self.zigzag(dx)
                    self.zigzag(dy)
            # OP_Z has no coordinates

    def finish(self) -> bytes:
        return bytes(self.buf)


def compute_commands_bbox(cmds: list[tuple]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for cmd in cmds:
        op = cmd[0]
        if op in ("M", "L"):
            xs.append(cmd[1]); ys.append(cmd[2])
        elif op == "Q":
            xs.extend((cmd[1], cmd[3])); ys.extend((cmd[2], cmd[4]))
        elif op == "C":
            xs.extend((cmd[1], cmd[3], cmd[5])); ys.extend((cmd[2], cmd[4], cmd[6]))
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class MagGlyphEntry:
    native_gid: int
    variant_tag: int
    commands: list[tuple]
    bbox: tuple[float, float, float, float]


@dataclass
class MagCutLigature:
    glyph_index: int
    pieces: list[list[tuple]]  # length == k RTL letter slots


def encode_mag1(
    quant: int,
    units_per_em: float,
    ascender: float,
    descender: float,
    glyphs: list[MagGlyphEntry],
    cut_ligatures: list[MagCutLigature],
) -> bytes:
    w = ByteWriter()
    w.buf.extend(b"MAG1")
    w.u16(1)
    w.u16(quant)
    w.f32(units_per_em)
    w.f32(ascender)
    w.f32(descender)
    w.u32(len(glyphs))
    w.u32(len(cut_ligatures))

    for g in glyphs:
        w.u32(g.native_gid)
        w.u16(g.variant_tag)
        for v in g.bbox:
            w.zigzag(int(round(v * quant)))
        w.write_commands(g.commands, quant)

    for cl in cut_ligatures:
        w.varint(cl.glyph_index)
        w.u8(len(cl.pieces))
        for p_cmds in cl.pieces:
            bb = compute_commands_bbox(p_cmds)
            for v in bb:
                w.zigzag(int(round(v * quant)))
            w.write_commands(p_cmds, quant)

    return w.finish()


@dataclass
class MarGlyphStep:
    glyph_idx: int
    x_advance: float
    x_offset: float
    y_offset: float
    char_start: int
    char_end: int
    flags: int  # bit 0 = is_mark, bit 1 = is_ligature
    cluster_letter_count: int = 1


@dataclass
class MarUniqueWord:
    text: str
    advance: float
    tight_box: tuple[float, float, float, float]
    steps: list[MarGlyphStep]


@dataclass
class MarAyahEntry:
    surah: int
    ayah: int
    tokens: list[tuple[int, int]]  # (unique_word_idx, token_type_code)


def encode_mar1(
    quant: int,
    font_id: str,
    script_code: str,
    text_sha256: str,
    unique_words: list[MarUniqueWord],
    ayahs: list[MarAyahEntry],
) -> bytes:
    w = ByteWriter()
    w.buf.extend(b"MAR1")
    w.u16(1)
    w.u16(quant)
    w.write_str(font_id)
    w.write_str(script_code)
    w.write_str(text_sha256)
    w.u32(len(unique_words))
    w.u32(len(ayahs))

    for uw in unique_words:
        w.write_str(uw.text)
        w.zigzag(int(round(uw.advance * quant)))
        for v in uw.tight_box:
            w.zigzag(int(round(v * quant)))
        w.varint(len(uw.steps))
        for st in uw.steps:
            w.varint(st.glyph_idx)
            w.zigzag(int(round(st.x_advance * quant)))
            w.zigzag(int(round(st.x_offset * quant)))
            w.zigzag(int(round(st.y_offset * quant)))
            w.varint(st.char_start)
            w.varint(st.char_end)
            w.u8(st.flags)
            w.u8(st.cluster_letter_count)

    for ae in ayahs:
        w.u16(ae.surah)
        w.u16(ae.ayah)
        w.varint(len(ae.tokens))
        for u_idx, ttype in ae.tokens:
            w.varint(u_idx)
            w.u8(ttype)

    return w.finish()


@dataclass
class MapLine:
    line_number: int
    line_type: int  # 0=ayah, 1=surah_name, 2=basmallah
    is_centered: bool
    surah_no: int
    juz_no: int
    hizb_no: int
    ink_top: float
    ink_bottom: float
    content_left: float
    content_right: float
    first_word_idx: int
    word_count: int


@dataclass
class MapWord:
    surah_no: int
    ayah_no: int
    word_pos: int  # 1-based within ayah
    token_type: int
    text: str
    x: float
    y: float
    advance: float
    box: tuple[float, float, float, float]
    first_glyph_idx: int
    glyph_count: int


@dataclass
class MapGlyphPlacement:
    glyph_idx: int
    x: float
    y: float
    char_start: int
    char_end: int
    flags: int
    cluster_letter_count: int = 1


def encode_map1(
    quant: int,
    page_number: int,
    page_width: float,
    page_height: float,
    lines: list[MapLine],
    words: list[MapWord],
    glyphs: list[MapGlyphPlacement],
) -> bytes:
    w = ByteWriter()
    w.buf.extend(b"MAP1")
    w.u16(1)
    w.u16(quant)
    w.u16(page_number)
    w.f32(page_width)
    w.f32(page_height)
    w.u16(len(lines))
    w.u16(len(words))
    w.u32(len(glyphs))

    for ln in lines:
        w.u8(ln.line_number)
        w.u8(ln.line_type)
        w.u8(1 if ln.is_centered else 0)
        w.u16(ln.surah_no)
        w.u8(ln.juz_no)
        w.u8(ln.hizb_no)
        w.zigzag(int(round(ln.ink_top * quant)))
        w.zigzag(int(round(ln.ink_bottom * quant)))
        w.zigzag(int(round(ln.content_left * quant)))
        w.zigzag(int(round(ln.content_right * quant)))
        w.varint(ln.first_word_idx)
        w.varint(ln.word_count)

    for wd in words:
        w.u16(wd.surah_no)
        w.u16(wd.ayah_no)
        w.u16(wd.word_pos)
        w.u8(wd.token_type)
        w.write_str(wd.text)
        w.zigzag(int(round(wd.x * quant)))
        w.zigzag(int(round(wd.y * quant)))
        w.zigzag(int(round(wd.advance * quant)))
        for v in wd.box:
            w.zigzag(int(round(v * quant)))
        w.varint(wd.first_glyph_idx)
        w.varint(wd.glyph_count)

    for gl in glyphs:
        w.varint(gl.glyph_idx)
        w.zigzag(int(round(gl.x * quant)))
        w.zigzag(int(round(gl.y * quant)))
        w.varint(gl.char_start)
        w.varint(gl.char_end)
        w.u8(gl.flags)
        w.u8(gl.cluster_letter_count)

    return w.finish()


def encode_mas1(
    script_code: str,
    text_sha256: str,
    groups: list[tuple[int, int, int, list[tuple[int, int, int]]]],
) -> bytes:
    """Encode Tajweed spans: groups of (surah, ayah, word_pos1, [(char_start, char_end, rule_id)])."""
    w = ByteWriter()
    w.buf.extend(b"MAS1")
    w.u16(1)
    w.write_str(script_code)
    w.write_str(text_sha256)
    w.u32(len(groups))
    for s, a, wp, spans in groups:
        w.u16(s)
        w.u16(a)
        w.u16(wp)
        w.u8(len(spans))
        for cs, ce, rid in spans:
            w.varint(cs)
            w.varint(ce)
            w.u8(rid)
    return w.finish()


def encode_mat1(
    reciter: str,
    verses: list[tuple[int, int, int, int, list[tuple[int, int, int]]]],
) -> bytes:
    """Encode MAT1 word-by-word timing track: [(surah, ayah, start_ms, end_ms, [(word_pos1, seg_start_ms, seg_end_ms)])]."""
    w = ByteWriter()
    w.buf.extend(b"MAT1")
    w.u16(1)
    w.write_str(reciter)
    w.u32(len(verses))
    for surah, ayah, v_start, v_end, segs in verses:
        w.u16(surah)
        w.u16(ayah)
        w.varint(max(0, v_start))
        w.varint(max(0, v_end - v_start))
        w.varint(len(segs))
        prev_ms = v_start
        for wpos, s_ms, e_ms in segs:
            w.varint(wpos)
            w.zigzag(s_ms - prev_ms)
            w.varint(max(0, e_ms - s_ms))
            prev_ms = e_ms
    return w.finish()


def encode_mrm1(
    roots: list[str],
    word_roots: list[tuple[int, int, int, int]],
    mutashabihat_groups: list[tuple[int, int, int, int, list[tuple[int, int, int, int]]]],
    riwayah_diffs: list[tuple[str, int, int, int, int]],
) -> bytes:
    """Encode MRM1 study overlays (triliteral roots, mutashabihat phrases, and Riwayah diff spans).

    - roots: unique Arabic triliteral roots list
    - word_roots: (surah, ayah, word_pos1, root_idx)
    - mutashabihat_groups: (phrase_id, anchor_s, anchor_a, occurrence_count, [(surah, ayah, w_start1, w_end1)])
    - riwayah_diffs: (riwayah_code, surah, ayah, word_pos1, diff_kind)
    """
    w = ByteWriter()
    w.buf.extend(b"MRM1")
    w.u16(1)
    w.u32(len(roots))
    for r in roots:
        w.write_str(r)
    w.u32(len(word_roots))
    prev_a = 0
    for s, a, wp, ridx in word_roots:
        aid = s * 1000 + a
        w.zigzag(aid - prev_a)
        prev_a = aid
        w.u16(wp)
        w.varint(ridx)
    w.u32(len(mutashabihat_groups))
    for pid, ans, ana, _, occs in mutashabihat_groups:
        w.varint(pid)
        w.u16(ans)
        w.u16(ana)
        w.varint(len(occs))
        for os, oa, ws, we in occs:
            w.u16(os)
            w.u16(oa)
            w.u16(ws)
            w.u16(we)
    by_r: dict[str, list[tuple[int, int, int, int]]] = {}
    for rc, s, a, wp, dk in riwayah_diffs:
        by_r.setdefault(rc, []).append((s, a, wp, dk))
    w.u16(len(by_r))
    for rc, diffs in sorted(by_r.items()):
        w.write_str(rc)
        w.u32(len(diffs))
        for s, a, wp, dk in diffs:
            w.u16(s)
            w.u16(a)
            w.u16(wp)
            w.u8(dk)
    return w.finish()


# ---------------------------------------------------------------------------
# MIDAD v2 Binary Codecs: MAG2, MST1, MAR2, MAP2 + MTX Implied Midpoint + Zstd
# ---------------------------------------------------------------------------

MTX_OP_LINE = 0
MTX_OP_QUAD = 1
MTX_OP_QUAD_IMPLIED = 2
MTX_OP_CLOSE = 3


def zstd_compress_payload(
    raw: bytes,
    level: int = 19,
    dict_bytes: bytes | None = None,
) -> tuple[bytes, int]:
    """Compress payload with Zstd level-19 (optional trained dictionary). Returns (blob, dict_id_u32)."""
    if dict_bytes:
        cdict = zstd.ZstdCompressionDict(dict_bytes)
        comp = zstd.ZstdCompressor(level=level, dict_data=cdict).compress(raw)
        return comp, (zlib.crc32(dict_bytes) & 0xFFFFFFFF)
    comp = zstd.ZstdCompressor(level=level).compress(raw)
    return comp, 0


def train_zstd_dict_from_samples(samples: list[bytes], dict_size: int = 112 * 1024) -> bytes:
    """Train a shared Zstd dictionary over corpus samples (`zstd --train` equivalent)."""
    valid = [s for s in samples if len(s) >= 64]
    if len(valid) < 8:
        return b""
    d = zstd.train_dictionary(dict_size, valid)
    return bytes(d.as_bytes())


def write_mtx_contours(w: ByteWriter, cmds: list[tuple], quant: int) -> None:
    """Encode pure M/L/Q/Z contours with 2-bit packed ops, implied quadratic midpoints, and split dx/dy."""
    contours: list[list[tuple]] = []
    cur_c: list[tuple] = []
    for c in cmds:
        op = c[0]
        if op == "M":
            if cur_c:
                contours.append(cur_c)
            cur_c = [c]
        else:
            cur_c.append(c)
            if op == "Z":
                contours.append(cur_c)
                cur_c = []
    if cur_c:
        contours.append(cur_c)
    contours = [c for c in contours if len(c) >= 2 and c[0][0] == "M"]
    w.varint(len(contours))

    for contour in contours:
        m_cmd = contour[0]
        sx = int(round(float(m_cmd[1]) * quant))
        sy = int(round(float(m_cmd[2]) * quant))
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
                # Fallback safety if any unreduced cubic slips through: emit centroid quad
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

        w.varint(len(ops))
        n_op_bytes = (len(ops) + 3) // 4
        op_bytes = bytearray(n_op_bytes)
        for oi, ov in enumerate(ops):
            op_bytes[oi >> 2] |= (ov & 3) << ((oi & 3) * 2)
        w.buf.extend(op_bytes)

        dxs: list[int] = [sx]
        dys: list[int] = [sy]
        px, py = sx, sy
        for pt_x, pt_y in pts:
            dxs.append(pt_x - px)
            dys.append(pt_y - py)
            px, py = pt_x, pt_y
        for dx in dxs:
            w.zigzag(dx)
        for dy in dys:
            w.zigzag(dy)


@dataclass
class MagAtom:
    kind: int
    winding_meta: int
    bbox: tuple[float, float, float, float]
    commands: list[tuple]


@dataclass
class MagAtomRef:
    atom_idx: int
    offset_x: float
    offset_y: float
    is_shared: bool = False


@dataclass
class MagSclxDeltas:
    adv50: float
    adv100: float
    adv200: float
    points50_delta: list[tuple[float, float]]   # pt(50) - pt(100) per flat curve vertex
    points200_delta: list[tuple[float, float]]  # pt(200) - pt(100) per flat curve vertex


@dataclass
class MagGlyph2Entry:
    native_gid: int
    variant_tag: int
    bbox: tuple[float, float, float, float]
    atom_refs: list[MagAtomRef]
    sclx_deltas: MagSclxDeltas | None = None


def encode_mag2(
    quant: int,
    units_per_em: float,
    ascender: float,
    descender: float,
    atoms: list[MagAtom],
    glyphs: list[MagGlyph2Entry],
    cut_ligatures: list[MagCutLigature],
    *,
    compress: bool = True,
    dict_bytes: bytes | None = None,
    has_external_shared_atoms: bool = False,
) -> bytes:
    """Encode MAG2 (AtomPool + MTX implied midpoints + optional CFF2 SCLX deltas + Zstd)."""
    body = ByteWriter()
    body.f32(units_per_em)
    body.f32(ascender)
    body.f32(descender)
    body.u32(len(atoms))
    body.u32(len(glyphs))
    body.u32(len(cut_ligatures))

    has_sclx = any(g.sclx_deltas is not None for g in glyphs)

    for atom in atoms:
        body.u8(atom.kind)
        body.u8(atom.winding_meta)
        for v in atom.bbox:
            body.zigzag(int(round(v * quant)))
        write_mtx_contours(body, atom.commands, quant)

    for g in glyphs:
        body.u32(g.native_gid)
        body.u16(g.variant_tag)
        for v in g.bbox:
            body.zigzag(int(round(v * quant)))
        body.varint(len(g.atom_refs))
        for ar in g.atom_refs:
            ref_val = (ar.atom_idx << 1) | (1 if ar.is_shared else 0)
            body.varint(ref_val)
            body.zigzag(int(round(ar.offset_x * quant)))
            body.zigzag(int(round(ar.offset_y * quant)))
        if g.sclx_deltas is None:
            body.u8(0)
        else:
            sd = g.sclx_deltas
            body.u8(1)
            body.zigzag(int(round(sd.adv50 * quant)))
            body.zigzag(int(round(sd.adv100 * quant)))
            body.zigzag(int(round(sd.adv200 * quant)))
            n_pts = len(sd.points50_delta)
            body.varint(n_pts)
            for dx, dy in sd.points50_delta:
                body.zigzag(int(round(dx * quant)))
                body.zigzag(int(round(dy * quant)))
            for dx, dy in sd.points200_delta:
                body.zigzag(int(round(dx * quant)))
                body.zigzag(int(round(dy * quant)))

    for cl in cut_ligatures:
        body.varint(cl.glyph_index)
        body.u8(len(cl.pieces))
        for p_cmds in cl.pieces:
            bb = compute_commands_bbox(p_cmds)
            for v in bb:
                body.zigzag(int(round(v * quant)))
            write_mtx_contours(body, p_cmds, quant)

    payload_raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MAG2")
    hdr.u16(2)
    flags = (1 if has_sclx else 0) | (2 if compress else 0) | (4 if has_external_shared_atoms else 0)
    hdr.u16(flags)
    hdr.u16(quant)
    if compress:
        comp, dict_id = zstd_compress_payload(payload_raw, dict_bytes=dict_bytes)
        hdr.u32(dict_id)
        hdr.buf.extend(comp)
    else:
        hdr.buf.extend(payload_raw)
    return hdr.finish()


def encode_mst1(
    script_code: str,
    text_sha256: str,
    strings: list[str],
    *,
    compress: bool = True,
) -> bytes:
    """Encode MST1 shared canonical script UTF-8 word dictionary."""
    body = ByteWriter()
    body.write_str(script_code)
    body.write_str(text_sha256)
    body.u32(len(strings))
    for s in strings:
        body.write_str(s)
    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MST1")
    hdr.u16(1)
    hdr.u16(2 if compress else 0)
    if compress:
        comp, _ = zstd_compress_payload(raw)
        hdr.buf.extend(comp)
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


@dataclass
class MarUniqueWord2:
    text: str
    advance: float
    tight_box: tuple[float, float, float, float]
    steps: list[MarGlyphStep]
    string_idx: int = -1
    elasticity: int = 0
    ss01_alt_idx: int = 0


@dataclass
class MarAyahEntry2:
    surah: int
    ayah: int
    tokens: list[tuple[int, int, int]]  # (unique_word_idx, token_type_code, waqf_code)


def encode_mar2(
    quant: int,
    font_id: str,
    script_code: str,
    text_sha256: str,
    unique_words: list[MarUniqueWord2],
    ayahs: list[MarAyahEntry2],
    *,
    use_shared_strings: bool = False,
    has_elasticity: bool = True,
    compress: bool = True,
    dict_bytes: bytes | None = None,
) -> bytes:
    """Encode MAR2 word runs (shared MST1 strings + Kashida elasticity + ss01 alt + Zstd)."""
    body = ByteWriter()
    body.write_str(font_id)
    body.write_str(script_code)
    body.write_str(text_sha256)
    body.u32(len(unique_words))
    body.u32(len(ayahs))

    for uw in unique_words:
        if use_shared_strings:
            body.varint(max(0, uw.string_idx))
        else:
            body.write_str(uw.text)
        body.zigzag(int(round(uw.advance * quant)))
        for v in uw.tight_box:
            body.zigzag(int(round(v * quant)))
        if has_elasticity:
            body.u8(uw.elasticity & 0xFF)
            body.varint(max(0, uw.ss01_alt_idx))
        body.varint(len(uw.steps))
        for st in uw.steps:
            body.varint(st.glyph_idx)
            body.zigzag(int(round(st.x_advance * quant)))
            body.zigzag(int(round(st.x_offset * quant)))
            body.zigzag(int(round(st.y_offset * quant)))
            body.varint(st.char_start)
            body.varint(st.char_end)
            body.u8(st.flags)
            body.u8(st.cluster_letter_count)

    for ae in ayahs:
        body.u16(ae.surah)
        body.u16(ae.ayah)
        body.varint(len(ae.tokens))
        for u_idx, ttype, waqf in ae.tokens:
            body.varint(u_idx)
            body.u8(((waqf & 0x1F) << 3) | (ttype & 0x07))

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MAR2")
    hdr.u16(2)
    flags = (1 if use_shared_strings else 0) | (2 if compress else 0) | (4 if has_elasticity else 0)
    hdr.u16(flags)
    hdr.u16(quant)
    if compress:
        comp, did = zstd_compress_payload(raw, dict_bytes=dict_bytes)
        hdr.u32(did)
        hdr.buf.extend(comp)
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


@dataclass
class MapLine2:
    line_number: int
    line_type: int
    is_centered: bool
    surah_no: int
    juz_no: int
    hizb_no: int
    ink_top: float
    ink_bottom: float
    content_left: float
    content_right: float
    first_word_idx: int
    word_count: int
    top_skyline: list[float] = field(default_factory=lambda: [0.0] * 16)
    bottom_skyline: list[float] = field(default_factory=lambda: [0.0] * 16)


@dataclass
class MapWord2:
    surah_no: int
    ayah_no: int
    word_pos: int
    token_type: int
    waqf_code: int
    x: float
    y: float
    word_variant_idx: int = 0
    scale_x_permille: int = 1000
    text: str = ""
    advance: float = 0.0
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    first_glyph_idx: int = 0
    glyph_count: int = 0


@dataclass
class MapMarginalia:
    kind: int  # 1=RUB_EL_HIZB, 2=RUKU, 3=SAJDAH, 4=JUZ_CORNER, 5=MANZIL
    unit_no: int
    sub_quarter: int
    anchor_line: int
    surah: int
    ayah: int


def encode_map2(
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
    dict_bytes: bytes | None = None,
) -> bytes:
    """Encode MAP2 Mushaf layout (Class B word-ref mode or Class A/C inline + 16-slice skylines + marginalia)."""
    marg = marginalia or []
    body = ByteWriter()
    body.f32(page_width)
    body.f32(page_height)
    body.u16(len(lines))
    body.u32(len(words))
    inline_glyphs = [] if word_ref_mode else glyphs
    body.u32(len(inline_glyphs))
    body.u16(len(marg))

    for ln in lines:
        body.u8(ln.line_number)
        body.u8(ln.line_type)
        body.u8(1 if ln.is_centered else 0)
        body.u16(ln.surah_no)
        body.u8(ln.juz_no)
        body.u8(ln.hizb_no)
        body.zigzag(int(round(ln.ink_top * quant)))
        body.zigzag(int(round(ln.ink_bottom * quant)))
        body.zigzag(int(round(ln.content_left * quant)))
        body.zigzag(int(round(ln.content_right * quant)))
        body.varint(ln.first_word_idx)
        body.varint(ln.word_count)
        ts = (ln.top_skyline + [ln.ink_top] * 16)[:16]
        bs = (ln.bottom_skyline + [ln.ink_bottom] * 16)[:16]
        for sv in ts:
            body.zigzag(int(round((sv - ln.ink_top) * quant)))
        for sv in bs:
            body.zigzag(int(round((sv - ln.ink_bottom) * quant)))

    for wd in words:
        body.u16(wd.surah_no)
        body.u16(wd.ayah_no)
        body.u16(wd.word_pos)
        body.u8(((wd.waqf_code & 0x1F) << 3) | (wd.token_type & 0x07))
        body.zigzag(int(round(wd.x * quant)))
        body.zigzag(int(round(wd.y * quant)))
        if word_ref_mode:
            body.varint(wd.word_variant_idx)
            body.u16(wd.scale_x_permille & 0xFFFF)
        else:
            body.write_str(wd.text)
            body.zigzag(int(round(wd.advance * quant)))
            for v in wd.box:
                body.zigzag(int(round(v * quant)))
            body.varint(wd.first_glyph_idx)
            body.varint(wd.glyph_count)

    for gl in inline_glyphs:
        body.varint(gl.glyph_idx)
        body.zigzag(int(round(gl.x * quant)))
        body.zigzag(int(round(gl.y * quant)))
        body.varint(gl.char_start)
        body.varint(gl.char_end)
        body.u8(gl.flags)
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
    hdr.buf.extend(b"MAP2")
    hdr.u16(2)
    hdr.u16(quant)
    hdr.u16(page_number)
    flags = (1 if word_ref_mode else 0) | (2 if len(marg) > 0 else 0) | (4 if compress else 0)
    hdr.u16(flags)
    if compress:
        comp, did = zstd_compress_payload(raw, dict_bytes=dict_bytes)
        hdr.u32(did)
        hdr.buf.extend(comp)
    else:
        hdr.buf.extend(raw)
    return hdr.finish()
