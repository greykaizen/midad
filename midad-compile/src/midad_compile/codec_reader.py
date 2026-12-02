"""Binary decoders for MIDAD1 pack files (MAG1, MAR1, MAP1, MAS1)."""

from __future__ import annotations

import struct
from dataclasses import dataclass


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
