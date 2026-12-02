"""Binary encoders/decoders for the MIDAD1 pack format (MAG1, MAR1, MAP1, MAS1)."""

from __future__ import annotations

import struct
from dataclasses import dataclass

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
