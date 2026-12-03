"""MIDAD v4 binary codecs: MAG4, QVL4, MJUZ-v4 (tiered Core+Juz bank + .zdict), MATX, MWBW."""

from __future__ import annotations

import json
import re
import sqlite3
import struct
from dataclasses import dataclass
from pathlib import Path

import midad_native
import zstandard as zstd

from .codec_writer import (
    ByteWriter,
    MagAtom,
    MagCutLigature,
    MagGlyph2Entry,
    compute_commands_bbox,
)
from .font_catalog import ASSETS_DIR, WORKSPACE_ROOT
from .v3_codec import (
    ByteReader,
    DecodedAtom,
    DecodedGlyph,
    DecodedMag2,
    Mag3AtomRef,
    read_mtx3_plane,
    write_mtx3_plane,
    zstd_decompress_payload,
    zstd_v3_compress,
)

try:
    import zstandard as _zstd_mod
except Exception:
    _zstd_mod = None


def zstd_v4_compress(data: bytes, dict_bytes: bytes | None = None, level: int = 22) -> bytes:
    if dict_bytes:
        return midad_native.zstd_compress_with_dict(data, dict_bytes, level)
    return zstd_v3_compress(data, level=level)


def zstd_v4_decompress(data: bytes, dict_bytes: bytes | None = None) -> bytes:
    if dict_bytes:
        return midad_native.zstd_decompress_with_dict(data, dict_bytes)
    return zstd_decompress_payload(data)


def encode_mag4(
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
    dict_bytes: bytes | None = None,
) -> bytes:
    """Encode MAG4 Columnar SoA glyph & atom bank (optional Zstd .zdict + core/local tiering)."""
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
        write_mtx3_plane(body, [a.commands for a in atoms], quant)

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
        write_mtx3_plane(body, flat_pieces, quant)

    raw = body.finish()
    uses_dict = compress and bool(dict_bytes)
    hdr = ByteWriter()
    hdr.buf.extend(b"MAG4")
    hdr.u16(4)
    flags = (
        (1 if has_sclx else 0)
        | (2 if compress else 0)
        | (4 if has_external_shared_atoms else 0)
        | (8 if has_affine else 0)
        | (16 if uses_dict else 0)
    )
    hdr.u16(flags)
    hdr.u16(quant)
    if compress:
        hdr.u32(len(raw))
        hdr.buf.extend(zstd_v4_compress(raw, dict_bytes=dict_bytes))
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_mag4(
    data: bytes,
    shared_atoms: list[DecodedAtom] | None = None,
    *,
    local_bank_atoms: list[DecodedAtom] | None = None,
    dict_bytes: bytes | None = None,
    eager_reconstruct: bool = True,
) -> DecodedMag2:
    r = ByteReader(data)
    if r.magic() != "MAG4":
        raise ValueError("Not a MAG4 pack")
    if r.u16() != 4:
        raise ValueError("Unsupported MAG4 version")
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    has_sclx = (flags & 1) != 0
    is_comp = (flags & 2) != 0
    has_affine = (flags & 8) != 0
    uses_dict = (flags & 16) != 0
    if is_comp:
        _raw_len = r.u32()
        br = ByteReader(zstd_v4_decompress(data[r.pos :], dict_bytes=dict_bytes if uses_dict else None))
    else:
        br = r

    upem = br.f32()
    asc = br.f32()
    desc = br.f32()
    atom_cnt = br.u32()
    glyph_cnt = br.u32()
    cut_cnt = br.u32()

    atoms: list[DecodedAtom] = []
    if atom_cnt > 0:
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
    elif local_bank_atoms is not None:
        atoms = local_bank_atoms

    glyphs: list[DecodedGlyph] = []
    glyph_atom_refs: list[list[tuple[int, float, float, bool]]] = []
    if glyph_cnt > 0:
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

        if has_sclx:
            sflags = [br.u8() for _ in range(glyph_cnt)]
            for sf in sflags:
                if sf:
                    _ = br.zigzag(), br.zigzag(), br.zigzag()
                    npts = br.varint()
                    for _ in range(npts * 2):
                        _ = br.zigzag(), br.zigzag()

        s_atoms = shared_atoms or []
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
                sx = raw_sx[r_pos] * 0.001
                sy = raw_sy[r_pos] * 0.001
                r_pos += 1
                refs.append((aidx, ox, oy, is_sh))
                if eager_reconstruct:
                    src_pool = s_atoms if is_sh else atoms
                    atom = src_pool[aidx]
                    for cmd in atom.commands:
                        op = cmd[0]
                        if op in ("M", "L"):
                            cmds.append((op, cmd[1] * sx + ox, cmd[2] * sy + oy))
                        elif op == "Q":
                            cmds.append(
                                ("Q", cmd[1] * sx + ox, cmd[2] * sy + oy, cmd[3] * sx + ox, cmd[4] * sy + oy)
                            )
                        else:
                            cmds.append((op,))
            glyphs.append(DecodedGlyph(gids[i], vtags[i], tuple(g_bbs[i]), cmds))  # type: ignore[arg-type]
            glyph_atom_refs.append(refs)

    cut_ligatures: list[tuple[int, list[tuple[tuple[float, float, float, float], list[tuple]]]]] = []
    if cut_cnt > 0:
        cgids = [br.varint() for _ in range(cut_cnt)]
        cpcnts = [br.u8() for _ in range(cut_cnt)]
        tot_p = sum(cpcnts)
        p_bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(tot_p)]
        for bi in range(4):
            for pi in range(tot_p):
                p_bbs[pi][bi] = br.zigzag() * inv_q
        p_cmds = read_mtx3_plane(br, tot_p, quant)
        p_cur = 0
        for cg, pc in zip(cgids, cpcnts):
            plist = [(tuple(p_bbs[p_cur + j]), p_cmds[p_cur + j]) for j in range(pc)]
            cut_ligatures.append((cg, plist))  # type: ignore[arg-type]
            p_cur += pc

    return DecodedMag2(
        quant=quant,
        units_per_em=upem,
        ascender=asc,
        descender=desc,
        atoms=atoms,
        glyphs=glyphs,
        cut_ligatures=cut_ligatures,
        glyph_atom_refs=glyph_atom_refs,
    )


def encode_qvl4(
    page_no: int,
    letter_spans: list[tuple[int, int, int, int, tuple[float, float, float, float]]],
    quant: int = 100,
) -> bytes:
    """Encode per-page QVL1 segmented letters [(word_idx, char_start, char_len, cp, bbox)] into columnar QVL4."""
    w = ByteWriter()
    w.buf.extend(b"QVL4")
    w.u16(1)
    w.u16(quant)
    w.u16(page_no)
    w.u32(len(letter_spans))

    prev_w = 0
    for wi, _cs, _cl, _cp, _bb in letter_spans:
        w.zigzag(wi - prev_w)
        prev_w = wi
    for _wi, cs, _cl, _cp, _bb in letter_spans:
        w.u8(min(255, cs))
    for _wi, _cs, cl, _cp, _bb in letter_spans:
        w.u8(max(1, min(255, cl)))
    for _wi, _cs, _cl, cp, _bb in letter_spans:
        w.u16(cp & 0xFFFF)

    prev_x = 0
    for _wi, _cs, _cl, _cp, bb in letter_spans:
        x0q = int(round(bb[0] * quant))
        w.zigzag(x0q - prev_x)
        prev_x = x0q
    prev_y = 0
    for _wi, _cs, _cl, _cp, bb in letter_spans:
        y0q = int(round(bb[1] * quant))
        w.zigzag(y0q - prev_y)
        prev_y = y0q
    for _wi, _cs, _cl, _cp, bb in letter_spans:
        w.zigzag(int(round((bb[2] - bb[0]) * quant)))
    for _wi, _cs, _cl, _cp, bb in letter_spans:
        w.zigzag(int(round((bb[3] - bb[1]) * quant)))
    return w.finish()


def decode_qvl4(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "QVL4":
        raise ValueError("Not a QVL4 payload")
    ver = r.u16()
    if ver != 1:
        raise ValueError(f"Unsupported QVL4 version {ver}")
    quant = r.u16()
    inv_q = 1.0 / quant
    page_no = r.u16()
    n = r.u32()
    widxs: list[int] = []
    cur_w = 0
    for _ in range(n):
        cur_w += r.zigzag()
        widxs.append(cur_w)
    css = [r.u8() for _ in range(n)]
    cls = [r.u8() for _ in range(n)]
    cps = [r.u16() for _ in range(n)]
    x0s: list[float] = []
    cx = 0
    for _ in range(n):
        cx += r.zigzag()
        x0s.append(cx * inv_q)
    y0s: list[float] = []
    cy = 0
    for _ in range(n):
        cy += r.zigzag()
        y0s.append(cy * inv_q)
    ws = [r.zigzag() * inv_q for _ in range(n)]
    hs = [r.zigzag() * inv_q for _ in range(n)]
    letters = [
        {
            "wordIdx": widxs[i],
            "charStart": css[i],
            "charLen": cls[i],
            "char": chr(cps[i]),
            "bbox": (x0s[i], y0s[i], x0s[i] + ws[i], y0s[i] + hs[i]),
        }
        for i in range(n)
    ]
    return {"pageNumber": page_no, "quant": quant, "letters": letters}


def encode_mjuz_v4(
    juz_no: int,
    atom_quant: int,
    juz_local_atoms: list[MagAtom],
    page_entries: list[tuple[int, bytes, bytes, bytes]],
    *,
    dict_bytes: bytes | None = None,
) -> bytes:
    """Pack Juz local atom bank + contiguous pages [(pno, map_raw, mag4_raw, qvl4_raw)] into MJUZ v4."""
    body = ByteWriter()
    body.u16(juz_no)
    body.u16(atom_quant)
    body.u32(len(juz_local_atoms))
    if juz_local_atoms:
        for a in juz_local_atoms:
            body.u8(a.kind)
        for a in juz_local_atoms:
            body.u8(a.winding_meta)
        for bi in range(4):
            for a in juz_local_atoms:
                body.zigzag(int(round(a.bbox[bi] * atom_quant)))
        write_mtx3_plane(body, [a.commands for a in juz_local_atoms], atom_quant)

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
    uses_dict = bool(dict_bytes)
    hdr = ByteWriter()
    hdr.buf.extend(b"MJUZ")
    hdr.u16(4)
    hdr.u8(1 if uses_dict else 0)
    hdr.u32(len(raw))
    hdr.buf.extend(zstd_v4_compress(raw, dict_bytes=dict_bytes))
    return hdr.finish()


@dataclass
class DecodedMjuzV4:
    juz_no: int
    atom_quant: int
    local_atoms: list[DecodedAtom]
    pages: dict[int, tuple[bytes, bytes, bytes]]


def decode_mjuz_v4(data: bytes, *, dict_bytes: bytes | None = None) -> DecodedMjuzV4:
    r = ByteReader(data)
    if r.magic() != "MJUZ":
        raise ValueError("Not an MJUZ archive")
    ver = r.u16()
    if ver != 4:
        raise ValueError(f"Expected MJUZ v4, got {ver}")
    flags = r.u8()
    _raw_len = r.u32()
    uses_dict = (flags & 1) != 0
    br = ByteReader(zstd_v4_decompress(data[r.pos :], dict_bytes=dict_bytes if uses_dict else None))

    juz_no = br.u16()
    atom_quant = br.u16()
    inv_q = 1.0 / atom_quant
    local_cnt = br.u32()
    local_atoms: list[DecodedAtom] = []
    if local_cnt > 0:
        kinds = [br.u8() for _ in range(local_cnt)]
        winds = [br.u8() for _ in range(local_cnt)]
        bbs = [[0.0, 0.0, 0.0, 0.0] for _ in range(local_cnt)]
        for bi in range(4):
            for i in range(local_cnt):
                bbs[i][bi] = br.zigzag() * inv_q
        cmds = read_mtx3_plane(br, local_cnt, atom_quant)
        local_atoms = [
            DecodedAtom(kinds[i], winds[i], tuple(bbs[i]), cmds[i])  # type: ignore[arg-type]
            for i in range(local_cnt)
        ]

    cnt = br.u16()
    pnos = [br.u16() for _ in range(cnt)]
    lens = [(br.u32(), br.u32(), br.u32()) for _ in range(cnt)]
    pages: dict[int, tuple[bytes, bytes, bytes]] = {}
    for pno, (ml, gl, ql) in zip(pnos, lens):
        mp = bytes(br.data[br.pos : br.pos + ml])
        br.pos += ml
        mg = bytes(br.data[br.pos : br.pos + gl])
        br.pos += gl
        qv = bytes(br.data[br.pos : br.pos + ql]) if ql > 0 else b""
        br.pos += ql
        pages[pno] = (mp, mg, qv)
    return DecodedMjuzV4(juz_no=juz_no, atom_quant=atom_quant, local_atoms=local_atoms, pages=pages)


_STRIP_MARKS_RE = re.compile(
    r"[\u0610-\u061A\u0640\u064B-\u065F\u0670\u06D6-\u06ED\u08D3-\u08FF\uFE70-\uFE7F\u06DD\u06DE\u06E9]"
)


_ORTHO_FOLDS = (
    ("ذالك", "ذلك"),
    ("هاذ", "هذ"),
    ("رحمان", "رحمن"),
    ("لاكن", "لكن"),
)


def normalize_arabic_search(text: str) -> str:
    s = _STRIP_MARKS_RE.sub("", text)
    s = (
        s.replace("\u0623", "\u0627")
        .replace("\u0625", "\u0627")
        .replace("\u0622", "\u0627")
        .replace("\u0671", "\u0627")
        .replace("\u0649", "\u064a")
        .replace("\u0629", "\u0647")
        .replace("\u0624", "\u0648")
        .replace("\u0626", "\u064a")
    )
    out_words: list[str] = []
    for w in s.split():
        for src, dst in _ORTHO_FOLDS:
            if src in w:
                w = w.replace(src, dst)
        if w != "الاهله" and "الاه" in w:
            w = w.replace("الاه", "اله")
        out_words.append(w)
    return " ".join(out_words)


def build_matx_search_pack(
    madani_pages_by_ayah: dict[tuple[int, int], int] | None = None,
) -> tuple[bytes, dict]:
    """Compile study/search.matx from s0_canonical.db imlaei_clean + study.mrm1 triliteral roots."""
    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    ayah_rows = db.execute(
        "SELECT ayah_id, surah_no, ayah_no FROM ayahs ORDER BY ayah_id"
    ).fetchall()
    words_by_ayah: dict[int, list[str]] = {}
    for aid, txt in db.execute(
        "SELECT ayah_id, text FROM words WHERE script_code='imlaei_clean' AND token_type='word' ORDER BY ayah_id, word_index"
    ):
        words_by_ayah.setdefault(aid, []).append(txt)

    if madani_pages_by_ayah is None:
        madani_pages_by_ayah = {}
        for pno, _lt, sa, ea in db.execute(
            "SELECT page_number, line_type, start_ayah_id, end_ayah_id FROM mushaf_lines WHERE mushaf_code='madani_1441' AND start_ayah_id IS NOT NULL"
        ):
            for aid in range(sa, (ea or sa) + 1):
                s = aid // 1000
                a = aid % 1000
                if (s, a) not in madani_pages_by_ayah:
                    madani_pages_by_ayah[(s, a)] = pno
    db.close()

    # Load triliteral roots from study.mrm1
    from .codec_reader import decode_mrm1

    mrm_path = ASSETS_DIR.parent / "packs" / "study" / "study.mrm1"
    root_postings: dict[str, list[tuple[int, int]]] = {}
    if mrm_path.exists():
        mrm = decode_mrm1(mrm_path.read_bytes())
        roots = mrm["roots"]
        ayah_id_to_idx = {aid: i for i, (aid, _, _) in enumerate(ayah_rows)}
        for sno, ano, wp, r_idx in mrm["wordRoots"]:
            if 0 <= r_idx < len(roots):
                aidx = ayah_id_to_idx.get(sno * 1000 + ano)
                if aidx is not None:
                    rn = normalize_arabic_search(roots[r_idx])
                    if rn:
                        root_postings.setdefault(rn, []).append((aidx, wp))

    body = ByteWriter()
    body.u16(len(ayah_rows))
    for aid, sno, ano in ayah_rows:
        pno = madani_pages_by_ayah.get((sno, ano), 1)
        wlist = words_by_ayah.get(aid, [])
        body.u16(sno)
        body.u16(ano)
        body.u16(pno)
        body.u16(len(wlist))
    for aid, _sno, _ano in ayah_rows:
        norm = normalize_arabic_search(" ".join(words_by_ayah.get(aid, [])))
        raw_s = norm.encode("utf-8")
        body.varint(len(raw_s))
        body.buf.extend(raw_s)

    sorted_roots = sorted(root_postings.items())
    body.u32(len(sorted_roots))
    for r_str, plist in sorted_roots:
        rb = r_str.encode("utf-8")
        body.varint(len(rb))
        body.buf.extend(rb)
        # Deduplicate & sort monotonically by (aidx << 8) | wp
        codes = sorted({(aidx << 8) | min(255, wp) for aidx, wp in plist})
        body.varint(len(codes))
        prev_c = 0
        for c in codes:
            body.varint(c - prev_c)
            prev_c = c

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MATX")
    hdr.u16(1)
    hdr.u32(len(raw))
    hdr.buf.extend(zstd_v3_compress(raw))
    out = hdr.finish()
    return out, {
        "ayahs": len(ayah_rows),
        "roots": len(sorted_roots),
        "bytes": len(out),
    }


def decode_matx(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MATX":
        raise ValueError("Not a MATX pack")
    if r.u16() != 1:
        raise ValueError("Unsupported MATX version")
    _raw_len = r.u32()
    br = ByteReader(zstd_decompress_payload(data[r.pos :]))
    n_ayahs = br.u16()
    ayah_meta = [(br.u16(), br.u16(), br.u16(), br.u16()) for _ in range(n_ayahs)]
    ayah_texts = [br.read_str() for _ in range(n_ayahs)]
    n_roots = br.u32()
    roots: dict[str, list[tuple[int, int]]] = {}
    for _ in range(n_roots):
        rstr = br.read_str()
        cnt = br.varint()
        cur = 0
        plist: list[tuple[int, int]] = []
        for _ in range(cnt):
            cur += br.varint()
            plist.append((cur >> 8, cur & 0xFF))
        roots[rstr] = plist
    return {"ayahMeta": ayah_meta, "ayahTexts": ayah_texts, "roots": roots}


def build_mwbw_pack(wbw_db_path: Path | None = None, lang: str = "en") -> tuple[bytes, dict]:
    """Compile study/wbw_en.mwbw from khushu-data-api/data/packs/wbw-en.db."""
    if wbw_db_path is None:
        wbw_db_path = WORKSPACE_ROOT / "khushu-data-api" / "data" / "packs" / "wbw-en.db"
    db = sqlite3.connect(wbw_db_path)
    rows = db.execute(
        "SELECT ayah_id, ordinal, word_json FROM wbw_words WHERE lang_code=? AND version=1 ORDER BY ayah_id, ordinal",
        (lang,),
    ).fetchall()
    db.close()

    by_ayah: dict[int, list[tuple[str, str]]] = {}
    gloss_map: dict[str, int] = {"": 0}
    gloss_list: list[str] = [""]
    tr_map: dict[str, int] = {"": 0}
    tr_list: list[str] = [""]

    def g_idx(s: str) -> int:
        i = gloss_map.get(s)
        if i is None:
            i = len(gloss_list)
            gloss_map[s] = i
            gloss_list.append(s)
        return i

    def t_idx(s: str) -> int:
        i = tr_map.get(s)
        if i is None:
            i = len(tr_list)
            tr_map[s] = i
            tr_list.append(s)
        return i

    parsed_rows = 0
    for aid, _ord, wjson in rows:
        arr = json.loads(wjson)
        if isinstance(arr, list) and len(arr) >= 2:
            g = str(arr[0] or "")
            tr = str(arr[1] or "")
        else:
            g = str(arr)
            tr = ""
        by_ayah.setdefault(aid, []).append((g, tr))
        g_idx(g)
        t_idx(tr)
        parsed_rows += 1

    body = ByteWriter()
    lb = lang.encode("utf-8")
    body.varint(len(lb))
    body.buf.extend(lb)
    body.varint(len(gloss_list))
    for s in gloss_list:
        sb = s.encode("utf-8")
        body.varint(len(sb))
        body.buf.extend(sb)
    body.varint(len(tr_list))
    for s in tr_list:
        sb = s.encode("utf-8")
        body.varint(len(sb))
        body.buf.extend(sb)

    sorted_aids = sorted(by_ayah.keys())
    body.u16(len(sorted_aids))
    prev_aid = 0
    for aid in sorted_aids:
        body.zigzag(aid - prev_aid)
        prev_aid = aid
        wlist = by_ayah[aid]
        body.u16(len(wlist))
    for aid in sorted_aids:
        for g, tr in by_ayah[aid]:
            body.varint(gloss_map[g])
            body.varint(tr_map[tr])

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"MWBW")
    hdr.u16(1)
    hdr.u32(len(raw))
    hdr.buf.extend(zstd_v3_compress(raw))
    out = hdr.finish()
    return out, {
        "lang": lang,
        "ayahs": len(sorted_aids),
        "words": parsed_rows,
        "uniqueGlosses": len(gloss_list),
        "uniqueTranslits": len(tr_list),
        "bytes": len(out),
    }


def decode_mwbw(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "MWBW":
        raise ValueError("Not an MWBW pack")
    if r.u16() != 1:
        raise ValueError("Unsupported MWBW version")
    _raw_len = r.u32()
    br = ByteReader(zstd_decompress_payload(data[r.pos :]))
    lang = br.read_str()
    ng = br.varint()
    glosses = [br.read_str() for _ in range(ng)]
    nt = br.varint()
    translits = [br.read_str() for _ in range(nt)]
    na = br.u16()
    headers = []
    aid = 0
    for _ in range(na):
        aid += br.zigzag()
        wc = br.u16()
        headers.append((aid, wc))
    verses: dict[int, list[tuple[str, str]]] = {}
    for a, wc in headers:
        verses[a] = [(glosses[br.varint()], translits[br.varint()]) for _ in range(wc)]
    return {"lang": lang, "verses": verses}
