"""Binary readers for quran.ws QVP1, QVL1, QVO1 formats (docs/FORMAT.md)."""

from __future__ import annotations

import struct
from dataclasses import dataclass


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            return val, pos
        shift += 7


def zigzag_decode(v: int) -> int:
    return (v >> 1) ^ -(v & 1)


def read_zigzag(buf: bytes, pos: int) -> tuple[int, int]:
    v, pos = read_varint(buf, pos)
    return zigzag_decode(v), pos


def read_opt(buf: bytes, pos: int) -> tuple[int | None, int]:
    v, pos = read_varint(buf, pos)
    return (None if v == 0 else v - 1), pos


@dataclass
class QvpLine:
    line_number: int
    first_word: int
    word_count: int


@dataclass
class QvpWord:
    surah: int
    ayah: int
    word: int
    line_index: int
    fragment_index: int
    first_path: int
    path_count: int
    text: str | None


@dataclass
class QvpPath:
    kind: int
    mark: int
    family: int
    flags: int
    commands: list[tuple]
    glyph_instance_idx: int | None = None
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class QvpDecoration:
    kind: int
    surah: int
    ayah: int
    first_path: int
    path_count: int
    line_index: int | None
    text: str | None


@dataclass
class QvpGlyphInstance:
    glyph_index: int
    matrix: tuple[float, float, float, float, float, float]


@dataclass
class QvpPage:
    page_number: int
    quant: int
    width: float
    height: float
    lines: list[QvpLine]
    words: list[QvpWord]
    paths: list[QvpPath]
    decorations: list[QvpDecoration]
    glyph_outlines: list[list[tuple]]
    glyph_instances: list[QvpGlyphInstance]
    strings: list[str]


def _decode_run(
    run_len: int,
    opcodes: bytes,
    op_idx: int,
    close_set: set[int],
    xs: list[int],
    ys: list[int],
    pt_idx: int,
    prev_x: int,
    prev_y: int,
    quant: int,
) -> tuple[list[tuple], int, int, int, int]:
    cmds: list[tuple] = []
    first_pt_x = prev_x
    first_pt_y = prev_y
    got_first = False
    inv_q = 1.0 / quant

    for local_i in range(run_len):
        global_op = op_idx + local_i
        b = opcodes[global_op >> 2]
        code = (b >> ((global_op & 3) * 2)) & 0x3

        def next_pt() -> tuple[float, float]:
            nonlocal pt_idx, prev_x, prev_y, first_pt_x, first_pt_y, got_first
            prev_x += xs[pt_idx]
            prev_y += ys[pt_idx]
            pt_idx += 1
            if not got_first:
                first_pt_x = prev_x
                first_pt_y = prev_y
                got_first = True
            return (prev_x * inv_q, prev_y * inv_q)

        if code == 0:
            x, y = next_pt()
            cmds.append(("M", x, y))
        elif code == 1:
            x, y = next_pt()
            cmds.append(("L", x, y))
        elif code == 2:
            cx, cy = next_pt()
            x, y = next_pt()
            cmds.append(("Q", cx, cy, x, y))
        else:
            c1x, c1y = next_pt()
            c2x, c2y = next_pt()
            x, y = next_pt()
            cmds.append(("C", c1x, c1y, c2x, c2y, x, y))

        if (global_op + 1) in close_set:
            cmds.append(("Z",))

    return cmds, op_idx + run_len, pt_idx, first_pt_x, first_pt_y


def decode_qvp(data: bytes) -> QvpPage:
    if data[:4] != b"QVP1":
        raise ValueError(f"Invalid magic: {data[:4]!r}")
    version, quant, page_no, _flags = struct.unpack_from("<HHHH", data, 4)
    if version != 1:
        raise ValueError(f"Unsupported QVP version {version}")
    page_w, page_h = struct.unpack_from("<ff", data, 12)
    n_lines, n_frags, n_words, n_decs = struct.unpack_from("<HHHH", data, 20)
    n_paths = struct.unpack_from("<I", data, 28)[0]
    n_strings, n_g_outlines, n_g_instances, _pad = struct.unpack_from("<HHHH", data, 32)
    sec_lens = struct.unpack_from("<6I", data, 40)

    off = 64
    s_tables = data[off : off + sec_lens[0]]; off += sec_lens[0]
    s_opcodes = data[off : off + sec_lens[1]]; off += sec_lens[1]
    s_closes = data[off : off + sec_lens[2]]; off += sec_lens[2]
    s_xs = data[off : off + sec_lens[3]]; off += sec_lens[3]
    s_ys = data[off : off + sec_lens[4]]; off += sec_lens[4]
    s_strings = data[off : off + sec_lens[5]]; off += sec_lens[5]

    # Strings first
    strings: list[str] = []
    sp = 0
    for _ in range(n_strings):
        slen, sp = read_varint(s_strings, sp)
        strings.append(s_strings[sp : sp + slen].decode("utf-8"))
        sp += slen

    p = 0
    # Lines
    lines: list[QvpLine] = []
    running_w = 0
    for _ in range(n_lines):
        lno = s_tables[p]; p += 1
        wcnt, p = read_varint(s_tables, p)
        lines.append(QvpLine(lno, running_w, wcnt))
        running_w += wcnt

    # Ayah fragments (skip values while advancing offset cleanly)
    for _ in range(n_frags):
        _, p = read_zigzag(s_tables, p)  # surah
        _, p = read_zigzag(s_tables, p)  # ayah
        p += 3  # frag_idx, frag_cnt, flags
        _, p = read_varint(s_tables, p)  # word_count
        _, p = read_opt(s_tables, p)  # ayah_mark
        _, p = read_varint(s_tables, p)  # rub

    # Words
    words: list[QvpWord] = []
    prev_end_path = 0
    ps, pa, pw, pl, pf = 0, 0, 0, 0, 0
    for _ in range(n_words):
        dfp, p = read_zigzag(s_tables, p)
        first_path = prev_end_path + dfp
        ds, p = read_zigzag(s_tables, p); ps += ds
        da, p = read_zigzag(s_tables, p); pa += da
        dw, p = read_zigzag(s_tables, p); pw += dw
        dl, p = read_zigzag(s_tables, p); pl += dl
        df, p = read_zigzag(s_tables, p); pf += df
        t_idx, p = read_opt(s_tables, p)
        for _ in range(4):
            _, p = read_opt(s_tables, p)
        pcnt, p = read_varint(s_tables, p)
        prev_end_path = first_path + pcnt
        words.append(
            QvpWord(
                surah=ps,
                ayah=pa,
                word=pw,
                line_index=pl,
                fragment_index=pf,
                first_path=first_path,
                path_count=pcnt,
                text=strings[t_idx] if t_idx is not None else None,
            )
        )

    # Paths (columnar)
    kinds = list(s_tables[p : p + n_paths]); p += n_paths
    marks = list(s_tables[p : p + n_paths]); p += n_paths
    families = list(s_tables[p : p + n_paths]); p += n_paths
    flags = list(s_tables[p : p + n_paths]); p += n_paths
    run_or_inst: list[int] = []
    for _ in range(n_paths):
        v, p = read_varint(s_tables, p)
        run_or_inst.append(v)

    inst_boxes: dict[int, tuple[float, float, float, float]] = {}
    inv_q = 1.0 / quant
    for i in range(n_paths):
        if flags[i] & 0x10:
            x0, p = read_zigzag(s_tables, p)
            y0, p = read_zigzag(s_tables, p)
            bw, p = read_zigzag(s_tables, p)
            bh, p = read_zigzag(s_tables, p)
            inst_boxes[i] = (x0 * inv_q, y0 * inv_q, bw * inv_q, bh * inv_q)

    # Decorations
    decorations: list[QvpDecoration] = []
    prev_dec_end = 0
    ds_cur = 0
    for _ in range(n_decs):
        dfp, p = read_zigzag(s_tables, p)
        fp = prev_dec_end + dfp
        dkind = s_tables[p]; p += 1
        ds, p = read_zigzag(s_tables, p); ds_cur += ds
        dayah, p = read_varint(s_tables, p)
        dt_idx, p = read_opt(s_tables, p)
        dpcnt, p = read_varint(s_tables, p)
        dline, p = read_opt(s_tables, p)
        prev_dec_end = fp + dpcnt
        decorations.append(
            QvpDecoration(
                kind=dkind,
                surah=ds_cur,
                ayah=dayah,
                first_path=fp,
                path_count=dpcnt,
                line_index=dline,
                text=strings[dt_idx] if dt_idx is not None else None,
            )
        )

    # Glyph outlines
    outline_lens: list[int] = []
    for _ in range(n_g_outlines):
        rl, p = read_varint(s_tables, p)
        for _ in range(4):
            _, p = read_zigzag(s_tables, p)
        outline_lens.append(rl)

    # Glyph instances
    glyph_instances: list[QvpGlyphInstance] = []
    for _ in range(n_g_instances):
        g_idx = struct.unpack_from("<H", s_tables, p)[0]; p += 2
        mat = struct.unpack_from("<6f", s_tables, p); p += 24
        glyph_instances.append(QvpGlyphInstance(g_idx, mat))

    # Decode closes
    cp = 0
    n_closes, cp = read_varint(s_closes, cp)
    close_set: set[int] = set()
    cur_c = 0
    for _ in range(n_closes):
        dc, cp = read_varint(s_closes, cp)
        cur_c += dc
        close_set.add(cur_c)

    # Decode x, y deltas
    xs: list[int] = []
    xp = 0
    while xp < len(s_xs):
        dx, xp = read_zigzag(s_xs, xp)
        xs.append(dx)
    ys: list[int] = []
    yp = 0
    while yp < len(s_ys):
        dy, yp = read_zigzag(s_ys, yp)
        ys.append(dy)

    # Decode path runs then glyph outlines
    op_idx = 0
    pt_idx = 0
    prev_x = 0
    prev_y = 0
    paths: list[QvpPath] = []
    for i in range(n_paths):
        is_inst = (flags[i] & 0x10) != 0
        if is_inst:
            paths.append(
                QvpPath(
                    kind=kinds[i],
                    mark=marks[i],
                    family=families[i],
                    flags=flags[i],
                    commands=[],
                    glyph_instance_idx=run_or_inst[i],
                    bbox=inst_boxes.get(i),
                )
            )
        else:
            cmds, op_idx, pt_idx, prev_x, prev_y = _decode_run(
                run_or_inst[i], s_opcodes, op_idx, close_set, xs, ys, pt_idx, prev_x, prev_y, quant
            )
            paths.append(QvpPath(kinds[i], marks[i], families[i], flags[i], cmds))

    glyph_outlines: list[list[tuple]] = []
    for rl in outline_lens:
        cmds, op_idx, pt_idx, prev_x, prev_y = _decode_run(
            rl, s_opcodes, op_idx, close_set, xs, ys, pt_idx, prev_x, prev_y, quant
        )
        glyph_outlines.append(cmds)

    return QvpPage(
        page_number=page_no,
        quant=quant,
        width=page_w,
        height=page_h,
        lines=lines,
        words=words,
        paths=paths,
        decorations=decorations,
        glyph_outlines=glyph_outlines,
        glyph_instances=glyph_instances,
        strings=strings,
    )
