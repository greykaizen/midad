"""Exact binary reader for quran.ws QVL1 (v1) letter segmentation layer files."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .qvp_reader import QvpPage, read_opt, read_varint, read_zigzag


@dataclass
class QvlLetter:
    word_idx: int
    at: int
    more_at: list[int]
    char: str
    first_member: int
    member_count: int


@dataclass
class QvlMember:
    is_body: bool
    is_piece: bool
    path_or_piece_idx: int
    at: int | None


@dataclass
class QvlWordMark:
    word_idx: int
    path_idx: int
    at: int | None


@dataclass
class QvlLayer:
    page_number: int
    quant: int
    n_words: int
    n_paths: int
    letters: list[QvlLetter]
    members: list[QvlMember]
    word_marks: list[QvlWordMark]
    piece_source_paths: list[int]
    piece_commands: list[list[tuple]]


def _commands_to_segments(cmds: list[tuple], quant: int) -> list[tuple[int, list[tuple[int, int]]]]:
    """Convert QVP path commands (floats) into integer-quantized segments `(deg, pts)`."""
    segs: list[tuple[int, list[tuple[int, int]]]] = []
    cur: tuple[int, int] | None = None
    start: tuple[int, int] | None = None

    def qi(x: float, y: float) -> tuple[int, int]:
        return (int(round(x * quant)), int(round(y * quant)))

    def flush_implicit() -> None:
        nonlocal cur, start
        if cur is not None and start is not None and cur != start:
            segs.append((1, [cur, start]))

    for c in cmds:
        op = c[0]
        if op == "M":
            flush_implicit()
            p = qi(c[1], c[2])
            cur = p
            start = p
        elif op == "L":
            if cur is None:
                p = qi(c[1], c[2])
                cur = start = p
            else:
                p = qi(c[1], c[2])
                segs.append((1, [cur, p]))
                cur = p
        elif op == "Q":
            assert cur is not None
            p1 = qi(c[1], c[2])
            p2 = qi(c[3], c[4])
            segs.append((2, [cur, p1, p2]))
            cur = p2
        elif op == "C":
            assert cur is not None
            p1 = qi(c[1], c[2])
            p2 = qi(c[3], c[4])
            p3 = qi(c[5], c[6])
            segs.append((3, [cur, p1, p2, p3]))
            cur = p3
        elif op == "Z":
            flush_implicit()
            cur = start
    flush_implicit()
    return segs


def _blossom_1d(vals: list[int], weights: list[int]) -> int:
    arr = [v << 14 for v in vals]
    for w in weights:
        arr = [arr[j] + (((arr[j + 1] - arr[j]) * w) >> 16) for j in range(len(arr) - 1)]
    return (arr[0] + (1 << 13)) >> 14


def _seg_bits(pts: list[tuple[int, int]]) -> int:
    L = 0
    for i in range(len(pts) - 1):
        L += max(abs(pts[i + 1][0] - pts[i][0]), abs(pts[i + 1][1] - pts[i][1]))
    bits = max(L, 1).bit_length() + 1
    return max(2, min(16, bits))


def _eval_seg_point(pts: list[tuple[int, int]], u: int) -> tuple[int, int]:
    d = len(pts) - 1
    w = [u] * d
    return (
        _blossom_1d([p[0] for p in pts], w),
        _blossom_1d([p[1] for p in pts], w),
    )


def _eval_part_point(pts: list[tuple[int, int]], u0: int, u1: int, i: int) -> tuple[int, int]:
    d = len(pts) - 1
    w = [u0] * (d - i) + [u1] * i
    return (
        _blossom_1d([p[0] for p in pts], w),
        _blossom_1d([p[1] for p in pts], w),
    )


def decode_qvl(data: bytes, page: QvpPage, *, decode_pieces: bool = True) -> QvlLayer:
    if data[:4] != b"QVL1":
        raise ValueError(f"Expected QVL1, got {data[:4]!r}")
    ver, quant, page_no, n_words = struct.unpack_from("<HHHH", data, 4)
    n_paths = struct.unpack_from("<I", data, 12)[0]
    if ver != 1:
        raise ValueError(f"Unsupported QVL1 version {ver}")
    sec_lens = struct.unpack_from("<10I", data, 32)
    off = 72
    secs: list[bytes] = []
    for sl in sec_lens:
        secs.append(data[off : off + sl])
        off += sl

    s1_tbl, s2_ops, s3_run, s4_seg, s5_ref, s6_spl, s7_cor, s8_lcor, s9_xs, s10_ys = secs

    p = 0
    n_letters, p = read_varint(s1_tbl, p)
    n_members, p = read_varint(s1_tbl, p)
    n_wmarks, p = read_varint(s1_tbl, p)
    n_pieces, p = read_varint(s1_tbl, p)

    alpha_cnt, p = read_varint(s1_tbl, p)
    alphabet: list[str] = []
    cp = 0
    for _ in range(alpha_cnt):
        dcp, p = read_varint(s1_tbl, p)
        cp += dcp
        alphabet.append(chr(cp))

    letters: list[QvlLetter] = []
    prev_word = 0
    prev_at = 0
    same_word_prev_at = False
    running_mem = 0
    for _ in range(n_letters):
        hdr = s1_tbl[p]
        p += 1
        mc_low = hdr & 7
        next_word_bit = (hdr >> 3) & 1
        more_at_bit = (hdr >> 4) & 1
        at_code = (hdr >> 5) & 3
        word_delta_bit = (hdr >> 7) & 1

        if word_delta_bit:
            wd, p = read_zigzag(s1_tbl, p)
            word_idx = prev_word + wd
            in_new_word = word_idx != prev_word
        elif next_word_bit:
            word_idx = prev_word + 1
            in_new_word = True
        else:
            word_idx = prev_word
            in_new_word = False

        if mc_low == 7:
            mc, p = read_varint(s1_tbl, p)
        else:
            mc = mc_low + 1

        if at_code == 3:
            at_val, p = read_varint(s1_tbl, p)
        else:
            if len(letters) == 0 or in_new_word:
                at_val = at_code
            else:
                at_val = prev_at + 1 + at_code

        more_at: list[int] = []
        if more_at_bit:
            ma_cnt, p = read_varint(s1_tbl, p)
            for _ in range(ma_cnt):
                ma_v, p = read_varint(s1_tbl, p)
                more_at.append(ma_v)

        txt_idx, p = read_varint(s1_tbl, p)
        letters.append(
            QvlLetter(
                word_idx=word_idx,
                at=at_val,
                more_at=more_at,
                char=alphabet[txt_idx],
                first_member=running_mem,
                member_count=mc,
            )
        )
        running_mem += mc
        prev_word = word_idx
        prev_at = at_val
        _ = same_word_prev_at

    # Members (columnar)
    mem_flags = [s1_tbl[p + i] for i in range(n_members)]
    p += n_members

    mem_paths: list[int] = []
    prev_page_p = 0
    prev_piece_p = 0
    for i in range(n_members):
        d, p = read_zigzag(s1_tbl, p)
        if mem_flags[i] & 2:
            val = (prev_piece_p + d) & 0xFFFFFFFF
            prev_piece_p = (val + 1) & 0xFFFFFFFF
        else:
            val = (prev_page_p + d) & 0xFFFFFFFF
            prev_page_p = val
        mem_paths.append(val)

    # Precompute owning letter per member so at_code 1..5 resolves cleanly
    mem_letter_idx = [0] * n_members
    for li, lt in enumerate(letters):
        for mi in range(lt.first_member, lt.first_member + lt.member_count):
            mem_letter_idx[mi] = li

    members: list[QvlMember] = []
    for i in range(n_members):
        fl = mem_flags[i]
        is_body = bool(fl & 1)
        is_piece = bool(fl & 2)
        ac = (fl >> 2) & 7
        lt_at = letters[mem_letter_idx[i]].at
        if ac == 0:
            mat: int | None = lt_at if is_body else None
        elif 1 <= ac <= 5:
            mat = lt_at + ac - 1
        elif ac == 7:
            av, p = read_varint(s1_tbl, p)
            mat = av
        else:
            raise ValueError(f"Invalid member at_code={ac}")
        members.append(QvlMember(is_body, is_piece, mem_paths[i], mat))

    # Word marks
    word_marks: list[QvlWordMark] = []
    wm_w = 0
    wm_p = 0
    for _ in range(n_wmarks):
        dw, p = read_zigzag(s1_tbl, p)
        dp, p = read_zigzag(s1_tbl, p)
        wat, p = read_opt(s1_tbl, p)
        wm_w += dw
        wm_p = (wm_p + dp) & 0xFFFFFFFF
        word_marks.append(QvlWordMark(wm_w, wm_p, wat))

    # Piece groups & op counts
    n_groups, p = read_varint(s1_tbl, p)
    groups: list[tuple[int, int]] = []
    prev_src = 0
    for gi in range(n_groups):
        sd, p = read_varint(s1_tbl, p)
        cnt_m1, p = read_varint(s1_tbl, p)
        src = sd if gi == 0 else prev_src + 1 + sd
        prev_src = src
        groups.append((src, cnt_m1 + 1))

    op_counts: list[int] = []
    for _ in range(n_pieces):
        oc, p = read_varint(s1_tbl, p)
        op_counts.append(oc)

    piece_source_paths: list[int] = []
    for src, cnt in groups:
        piece_source_paths.extend([src] * cnt)

    piece_commands: list[list[tuple]] = []
    if decode_pieces and n_pieces > 0:
        op_i = 0
        r_p = 0
        s_p = 0
        b_p = 0
        sp_p = 0
        c_i = 0
        lc_p = 0
        x_p = 0
        y_p = 0
        inv_q = 1.0 / quant

        def next_op() -> int:
            nonlocal op_i
            byte = s2_ops[op_i >> 1]
            v = (byte & 0x0F) if (op_i & 1) == 0 else ((byte >> 4) & 0x0F)
            op_i += 1
            return v

        def next_corr() -> int:
            nonlocal c_i, lc_p
            byte = s7_cor[c_i >> 2]
            code = (byte >> ((c_i & 3) * 2)) & 3
            c_i += 1
            if code == 0:
                return 0
            if code == 1:
                return 1
            if code == 2:
                return -1
            val, lc_p = read_zigzag(s8_lcor, lc_p)
            return val

        def next_delta_pt(base: tuple[int, int]) -> tuple[int, int]:
            nonlocal x_p, y_p
            dx, x_p = read_zigzag(s9_xs, x_p)
            dy, y_p = read_zigzag(s10_ys, y_p)
            return (base[0] + dx, base[1] + dy)

        def pt_f(pt: tuple[int, int]) -> tuple[float, float]:
            return (round(pt[0] * inv_q, 4), round(pt[1] * inv_q, 4))

        cur_pt = (0, 0)
        piece_idx = 0

        for src, cnt in groups:
            segs = _commands_to_segments(page.paths[src].commands, quant)
            # Build subpath next_seg index
            # Detect subpath boundaries by continuity of end_pt -> next_start_pt
            next_seg = [0] * len(segs)
            sub_start = 0
            for si in range(len(segs)):
                end_p = segs[si][1][-1]
                nxt = segs[si + 1][1][0] if si + 1 < len(segs) else None
                if nxt is None or end_p != nxt:
                    for k in range(sub_start, si):
                        next_seg[k] = k + 1
                    next_seg[si] = sub_start
                    sub_start = si + 1

            starts_at: dict[tuple[int, int], list[int]] = {}
            for si, (_deg, pts) in enumerate(segs):
                starts_at.setdefault(pts[0], []).append(si)

            registry: list[tuple[tuple[int, int], int, int]] = []
            reverse_list: list[tuple[tuple[int, int], tuple]] = []

            for _ in range(cnt):
                n_ops = op_counts[piece_idx]
                piece_idx += 1
                cmds: list[tuple] = []
                first_pt = (0, 0)
                is_open = False
                first_move_pt: tuple[int, int] | None = None

                def close_subpath() -> None:
                    nonlocal cur_pt, is_open
                    cmds.append(("Z",))
                    if cur_pt != first_pt:
                        reverse_list.append((cur_pt, ("L", first_pt)))
                    cur_pt = first_pt
                    is_open = False

                def draw_move(pt: tuple[int, int]) -> None:
                    nonlocal cur_pt, first_pt, is_open, first_move_pt
                    if is_open:
                        close_subpath()
                    cmds.append(("M", *pt_f(pt)))
                    if first_move_pt is None:
                        first_move_pt = pt
                    first_pt = pt
                    cur_pt = pt
                    is_open = True

                def draw_line(pt: tuple[int, int], record_rev: bool) -> None:
                    nonlocal cur_pt, is_open
                    if record_rev:
                        reverse_list.append((cur_pt, ("L", pt)))
                    cmds.append(("L", *pt_f(pt)))
                    cur_pt = pt
                    is_open = True

                for _ in range(n_ops):
                    code = next_op()
                    if code == 0:
                        sub, s_p = read_varint(s4_seg, s_p)
                        if sub == 0:
                            pt = next_delta_pt(cur_pt)
                            draw_move(pt)
                        elif sub == 1:
                            is_open = False
                        elif sub == 2:
                            pt = next_delta_pt(cur_pt)
                            draw_line(pt, True)
                        elif sub == 3:
                            p1 = next_delta_pt(cur_pt)
                            p2 = next_delta_pt(p1)
                            reverse_list.append((cur_pt, ("Q", p1, p2)))
                            cmds.append(("Q", *pt_f(p1), *pt_f(p2)))
                            cur_pt = p2
                            is_open = True
                        elif sub == 4:
                            close_subpath()
                        else:
                            raise ValueError(f"Invalid escape subcode {sub}")
                    elif code == 1:
                        cands = starts_at.get(cur_pt, [])
                        if len(cands) > 1:
                            pos_i, s_p = read_varint(s4_seg, s_p)
                            si = cands[pos_i]
                        else:
                            si = cands[0]
                        rlen_m1, r_p = read_varint(s3_run, r_p)
                        for _step in range(rlen_m1 + 1):
                            deg, spts = segs[si]
                            if deg == 1:
                                cmds.append(("L", *pt_f(spts[1])))
                            elif deg == 2:
                                cmds.append(("Q", *pt_f(spts[1]), *pt_f(spts[2])))
                            else:
                                cmds.append(("C", *pt_f(spts[1]), *pt_f(spts[2]), *pt_f(spts[3])))
                            cur_pt = spts[-1]
                            is_open = True
                            si = next_seg[si]
                    elif code in (2, 3, 4, 13, 14, 15):
                        stored = code >= 13
                        base_code = code - 11 if stored else code
                        if stored:
                            si, s_p = read_varint(s4_seg, s_p)
                            v0, sp_p = read_varint(s6_spl, sp_p)
                            bits = _seg_bits(segs[si][1])
                            u0 = v0 << (16 - bits)
                        else:
                            cands = starts_at.get(cur_pt, [])
                            if cands:
                                if len(cands) > 1:
                                    pos_i, s_p = read_varint(s4_seg, s_p)
                                    si = cands[pos_i]
                                else:
                                    si = cands[0]
                                bits = _seg_bits(segs[si][1])
                                v0 = 0
                                u0 = 0
                            else:
                                # Latest registry entry of cur_pt
                                r_entry = next(e for e in reversed(registry) if e[0] == cur_pt)
                                si = r_entry[1]
                                v0 = r_entry[2]
                                bits = _seg_bits(segs[si][1])
                                u0 = v0 << (16 - bits)
                        deg, spts = segs[si]
                        if base_code == 2:
                            u1 = 1 << 16
                            end_pt = spts[-1]
                            v1_new = None
                        elif base_code == 3:
                            v1, sp_p = read_varint(s6_spl, sp_p)
                            u1 = v1 << (16 - bits)
                            v1_new = v1
                            end_pt = (0, 0) # computed below
                        else:
                            back, b_p = read_varint(s5_ref, b_p)
                            reg_pt, _rsi, rv = registry[len(registry) - 1 - back]
                            u1 = rv << (16 - bits)
                            end_pt = reg_pt
                            v1_new = None

                        mid_pts: list[tuple[int, int]] = []
                        for j in range(1, deg):
                            px, py = _eval_part_point(spts, u0, u1, j)
                            px += next_corr()
                            py += next_corr()
                            mid_pts.append((px, py))
                        if base_code == 3:
                            ex, ey = _eval_part_point(spts, u0, u1, deg)
                            ex += next_corr()
                            ey += next_corr()
                            end_pt = (ex, ey)

                        start_snap = cur_pt
                        if deg == 1:
                            cmds.append(("L", *pt_f(end_pt)))
                        elif deg == 2:
                            cmds.append(("Q", *pt_f(mid_pts[0]), *pt_f(end_pt)))
                        else:
                            cmds.append(("C", *pt_f(mid_pts[0]), *pt_f(mid_pts[1]), *pt_f(end_pt)))
                        cur_pt = end_pt
                        is_open = True
                        if stored:
                            registry.append((start_snap, si, v0))
                        if v1_new is not None:
                            registry.append((end_pt, si, v1_new))
                    elif code == 5:
                        back, b_p = read_varint(s5_ref, b_p)
                        rev_start, rcmd = reverse_list[len(reverse_list) - 1 - back]
                        if rcmd[0] == "L":
                            cmds.append(("L", *pt_f(rev_start)))
                        elif rcmd[0] == "Q":
                            cmds.append(("Q", *pt_f(rcmd[1]), *pt_f(rev_start)))
                        else:
                            cmds.append(("C", *pt_f(rcmd[2]), *pt_f(rcmd[1]), *pt_f(rev_start)))
                        cur_pt = rev_start
                        is_open = True
                    elif code == 6:
                        p1 = next_delta_pt(cur_pt)
                        p2 = next_delta_pt(p1)
                        p3 = next_delta_pt(p2)
                        reverse_list.append((cur_pt, ("C", p1, p2, p3)))
                        cmds.append(("C", *pt_f(p1), *pt_f(p2), *pt_f(p3)))
                        cur_pt = p3
                        is_open = True
                    elif code == 7:
                        si, s_p = read_varint(s4_seg, s_p)
                        draw_move(segs[si][1][0])
                    elif code == 8:
                        back, b_p = read_varint(s5_ref, b_p)
                        draw_move(registry[len(registry) - 1 - back][0])
                    elif code == 9:
                        si, s_p = read_varint(s4_seg, s_p)
                        v, sp_p = read_varint(s6_spl, sp_p)
                        bits = _seg_bits(segs[si][1])
                        ex, ey = _eval_seg_point(segs[si][1], v << (16 - bits))
                        pt = (ex + next_corr(), ey + next_corr())
                        registry.append((pt, si, v))
                        draw_move(pt)
                    elif code == 10:
                        si, s_p = read_varint(s4_seg, s_p)
                        draw_line(segs[si][1][0], True)
                    elif code == 11:
                        back, b_p = read_varint(s5_ref, b_p)
                        draw_line(registry[len(registry) - 1 - back][0], True)
                    elif code == 12:
                        si, s_p = read_varint(s4_seg, s_p)
                        v, sp_p = read_varint(s6_spl, sp_p)
                        bits = _seg_bits(segs[si][1])
                        ex, ey = _eval_seg_point(segs[si][1], v << (16 - bits))
                        pt = (ex + next_corr(), ey + next_corr())
                        registry.append((pt, si, v))
                        draw_line(pt, True)
                    else:
                        raise ValueError(f"Unknown QVL1 piece opcode {code}")

                if is_open:
                    close_subpath()
                cur_pt = first_move_pt if first_move_pt is not None else (0, 0)
                piece_commands.append(cmds)

    return QvlLayer(
        page_number=page_no,
        quant=quant,
        n_words=n_words,
        n_paths=n_paths,
        letters=letters,
        members=members,
        word_marks=word_marks,
        piece_source_paths=piece_source_paths,
        piece_commands=piece_commands,
    )
