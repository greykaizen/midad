"""Eric Lengyel Slug (2017) GPU Quadratic Bezier Curve & Spatial Band Packer (`SLG1`).

Converts MIDAD `MAG2` Atoms (or any quadratic vector glyph outlines) into GPU-ready
spatial H/V bands with descending max-extent ordering for early shader termination.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from .codec_reader import DecodedAtom, ByteReader, decode_mag_any, zstd_decompress_payload
from .codec_writer import ByteWriter, zstd_compress_payload
from .ligature_cutter import cu2qu_reduce


@dataclass
class SlugCurve:
    p0x: float
    p0y: float
    p1x: float
    p1y: float
    p2x: float
    p2y: float


@dataclass
class SlugAtomDesc:
    width: float
    height: float
    h_band_count: int
    v_band_count: int
    h_band_start: int
    v_band_start: int


def extract_atom_quadratic_curves(cmds: list[tuple]) -> list[SlugCurve]:
    """Flatten pure quadratic M/L/Q/Z outline commands into Slug quadratic Bezier segments."""
    qcmds = cu2qu_reduce(cmds, max_err_fu=0.14)
    curves: list[SlugCurve] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)

    def add_line(ax: float, ay: float, bx: float, by: float) -> None:
        if max(abs(bx - ax), abs(by - ay)) < 1e-4:
            return
        curves.append(SlugCurve(ax, ay, 0.5 * (ax + bx), 0.5 * (ay + by), bx, by))

    for c in qcmds:
        op = c[0]
        if op == "M":
            cur = (float(c[1]), float(c[2]))
            start = cur
        elif op == "L":
            ex, ey = float(c[1]), float(c[2])
            add_line(cur[0], cur[1], ex, ey)
            cur = (ex, ey)
        elif op == "Q":
            cx, cy, ex, ey = float(c[1]), float(c[2]), float(c[3]), float(c[4])
            # Degenerate zero-span skip
            if max(abs(cx - cur[0]), abs(cy - cur[1]), abs(ex - cur[0]), abs(ey - cur[1])) >= 1e-4:
                curves.append(SlugCurve(cur[0], cur[1], cx, cy, ex, ey))
            cur = (ex, ey)
        elif op == "Z":
            add_line(cur[0], cur[1], start[0], start[1])
            cur = start
    return curves


def pack_atoms_to_slg1(atoms: list[DecodedAtom], compress: bool = True) -> bytes:
    """Pack MAG2 atoms into an `SLG1` spatial band & quadratic control buffer."""
    atom_descs: list[SlugAtomDesc] = []
    all_curves: list[SlugCurve] = []
    band_headers: list[tuple[int, int]] = []  # (ref_start, ref_count)
    band_refs: list[int] = []

    eps = 1e-3
    for atom in atoms:
        curves = extract_atom_quadratic_curves(atom.commands)
        w = max(1e-3, atom.bbox[2] - atom.bbox[0])
        h = max(1e-3, atom.bbox[3] - atom.bbox[1])
        base_curve_idx = len(all_curves)
        all_curves.extend(curves)

        n_c = len(curves)
        hb_cnt = min(8, max(2, n_c // 4 + 1)) if n_c > 0 else 1
        vb_cnt = min(8, max(2, n_c // 4 + 1)) if n_c > 0 else 1

        # Horizontal Y bands (sorted descending by curve maxX for +X ray early break)
        h_band_start = len(band_headers)
        for bi in range(hb_cnt):
            by0 = (bi / hb_cnt) * h - eps
            by1 = ((bi + 1) / hb_cnt) * h + eps
            hits: list[tuple[float, int]] = []
            for li, cv in enumerate(curves):
                ymin = min(cv.p0y, cv.p1y, cv.p2y)
                ymax = max(cv.p0y, cv.p1y, cv.p2y)
                if ymax >= by0 and ymin <= by1:
                    # Skip purely horizontal flat lines from horizontal (+X) ray test
                    if abs(ymax - ymin) > 1e-5:
                        xmax = max(cv.p0x, cv.p1x, cv.p2x)
                        hits.append((xmax, base_curve_idx + li))
            hits.sort(key=lambda t: t[0], reverse=True)
            ref_start = len(band_refs)
            band_refs.extend(idx for _, idx in hits)
            band_headers.append((ref_start, len(hits)))

        # Vertical X bands (sorted descending by curve maxY for +Y ray early break)
        v_band_start = len(band_headers)
        for bi in range(vb_cnt):
            bx0 = (bi / vb_cnt) * w - eps
            bx1 = ((bi + 1) / vb_cnt) * w + eps
            hits_v: list[tuple[float, int]] = []
            for li, cv in enumerate(curves):
                xmin = min(cv.p0x, cv.p1x, cv.p2x)
                xmax = max(cv.p0x, cv.p1x, cv.p2x)
                if xmax >= bx0 and xmin <= bx1:
                    if abs(xmax - xmin) > 1e-5:
                        ymax = max(cv.p0y, cv.p1y, cv.p2y)
                        hits_v.append((ymax, base_curve_idx + li))
            hits_v.sort(key=lambda t: t[0], reverse=True)
            ref_start = len(band_refs)
            band_refs.extend(idx for _, idx in hits_v)
            band_headers.append((ref_start, len(hits_v)))

        atom_descs.append(SlugAtomDesc(w, h, hb_cnt, vb_cnt, h_band_start, v_band_start))

    body = ByteWriter()
    body.u32(len(atom_descs))
    body.u32(len(all_curves))
    body.u32(len(band_headers))
    body.u32(len(band_refs))

    for ad in atom_descs:
        body.f32(ad.width)
        body.f32(ad.height)
        body.u8(ad.h_band_count)
        body.u8(ad.v_band_count)
        body.u32(ad.h_band_start)
        body.u32(ad.v_band_start)

    for rs, rc in band_headers:
        body.u32(rs)
        body.u16(min(65535, rc))

    for cv in all_curves:
        body.buf.extend(struct.pack("<6f", cv.p0x, cv.p0y, cv.p1x, cv.p1y, cv.p2x, cv.p2y))

    for r_idx in band_refs:
        body.u32(r_idx)

    raw = body.finish()
    hdr = ByteWriter()
    hdr.buf.extend(b"SLG1")
    hdr.u16(1)
    hdr.u16(2 if compress else 0)
    if compress:
        comp, _ = zstd_compress_payload(raw)
        hdr.buf.extend(comp)
    else:
        hdr.buf.extend(raw)
    return hdr.finish()


def decode_slg1(data: bytes) -> dict:
    r = ByteReader(data)
    if r.magic() != "SLG1":
        raise ValueError("Not an SLG1 pack")
    _ver = r.u16()
    flags = r.u16()
    br = ByteReader(zstd_decompress_payload(data[r.pos :])) if (flags & 2) else r
    n_atoms = br.u32()
    n_curves = br.u32()
    n_bands = br.u32()
    n_refs = br.u32()

    atoms = []
    for _ in range(n_atoms):
        w = br.f32()
        h = br.f32()
        hb = br.u8()
        vb = br.u8()
        hs = br.u32()
        vs = br.u32()
        atoms.append({"width": w, "height": h, "hBands": hb, "vBands": vb, "hStart": hs, "vStart": vs})
    bands = [(br.u32(), br.u16()) for _ in range(n_bands)]
    curves = []
    for _ in range(n_curves):
        p0x, p0y, p1x, p1y, p2x, p2y = struct.unpack_from("<6f", br.data, br.pos)
        br.pos += 24
        curves.append((p0x, p0y, p1x, p1y, p2x, p2y))
    refs = [br.u32() for _ in range(n_refs)]
    return {"atoms": atoms, "bands": bands, "curves": curves, "refs": refs}


def compile_slg1_for_pack_dir(pack_dir: Path) -> int:
    """Compile optional `glyphs.slg1` sidecar alongside an Ayah/Mushaf `glyphs.midad`."""
    mag_path = pack_dir / "glyphs.midad"
    if not mag_path.exists():
        return 0
    mag = decode_mag_any(mag_path.read_bytes())
    atoms = getattr(mag, "atoms", None)
    if not atoms:
        return 0
    slg_bytes = pack_atoms_to_slg1(atoms, compress=True)
    (pack_dir / "glyphs.slg1").write_bytes(slg_bytes)
    return len(slg_bytes)
