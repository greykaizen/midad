"""Geometric outline decomposition and ligature cutting for MIDAD.

Converts HarfBuzz DrawFuncs outline commands (M/L/Q/C/Z) into closed loops,
groups outer contours with their inner holes, keeps disconnected dot/diacritic
islands intact, and slices only multi-letter connected stroke bodies into `k`
closed sub-polygons using Sutherland-Hodgman half-plane clipping along optimal
throats (vertical for Naskh, tilted ~35 deg for Nastaleeq).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fontTools.cu2qu import curve_to_quadratic

Point = tuple[float, float]
Cmd = tuple

ATOM_BASE = 0
ATOM_DOT = 1
ATOM_HARAKAT = 2
ATOM_WAQF = 3
ATOM_MEDALLION = 4


def _quad_pts(p0: Point, p1: Point, p2: Point, tol: float = 0.75) -> list[Point]:
    # De Casteljau subdivision depth bounded by chord deviation
    dx = (p0[0] + p2[0]) * 0.5 - p1[0]
    dy = (p0[1] + p2[1]) * 0.5 - p1[1]
    err = math.hypot(dx, dy)
    n = max(1, min(16, int(math.ceil(math.sqrt(max(err, 0.01) / tol)))))
    pts: list[Point] = []
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
        pts.append((x, y))
    return pts


def _cubic_pts(p0: Point, p1: Point, p2: Point, p3: Point, tol: float = 0.75) -> list[Point]:
    d1 = math.hypot(p1[0] - (2 * p0[0] + p3[0]) / 3, p1[1] - (2 * p0[1] + p3[1]) / 3)
    d2 = math.hypot(p2[0] - (p0[0] + 2 * p3[0]) / 3, p2[1] - (p0[1] + 2 * p3[1]) / 3)
    err = max(d1, d2)
    n = max(1, min(20, int(math.ceil(math.sqrt(max(err, 0.01) / tol)))))
    pts: list[Point] = []
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def commands_to_rings(cmds: list[Cmd], tol: float = 0.75) -> list[list[Point]]:
    """Flatten M/L/Q/C/Z commands into closed polygon rings."""
    rings: list[list[Point]] = []
    cur: list[Point] = []
    pos: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)

    for cmd in cmds:
        op = cmd[0]
        if op == "M":
            if len(cur) >= 3:
                rings.append(cur)
            pos = (float(cmd[1]), float(cmd[2]))
            start = pos
            cur = [pos]
        elif op == "L":
            nxt = (float(cmd[1]), float(cmd[2]))
            if nxt != pos:
                cur.append(nxt)
            pos = nxt
        elif op == "Q":
            p1 = (float(cmd[1]), float(cmd[2]))
            p2 = (float(cmd[3]), float(cmd[4]))
            cur.extend(_quad_pts(pos, p1, p2, tol))
            pos = p2
        elif op == "C":
            p1 = (float(cmd[1]), float(cmd[2]))
            p2 = (float(cmd[3]), float(cmd[4]))
            p3 = (float(cmd[5]), float(cmd[6]))
            cur.extend(_cubic_pts(pos, p1, p2, p3, tol))
            pos = p3
        elif op == "Z":
            if len(cur) >= 3:
                if cur[-1] == cur[0] and len(cur) > 3:
                    cur.pop()
                if len(cur) >= 3:
                    rings.append(cur)
            cur = []
            pos = start

    if len(cur) >= 3:
        rings.append(cur)
    return rings


def _ring_area(ring: list[Point]) -> float:
    s = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _ring_bbox(ring: list[Point]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _point_in_ring(pt: Point, ring: list[Point]) -> bool:
    x, y = pt
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _clip_ring_halfplane(
    ring: list[Point],
    nx: float,
    ny: float,
    threshold: float,
    keep_ge: bool,
) -> list[Point]:
    """Sutherland-Hodgman clip against half-plane nx*x + ny*y >= threshold (or <=)."""
    if len(ring) < 3:
        return []

    def val(p: Point) -> float:
        return nx * p[0] + ny * p[1] - threshold

    def inside(p: Point) -> bool:
        v = val(p)
        return v >= 0.0 if keep_ge else v <= 0.0

    def intersect(a: Point, b: Point) -> Point:
        va = val(a)
        vb = val(b)
        denom = va - vb
        if abs(denom) < 1e-12:
            return a
        t = va / denom
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))

    out: list[Point] = []
    prev = ring[-1]
    prev_in = inside(prev)
    for cur in ring:
        cur_in = inside(cur)
        if cur_in:
            if not prev_in:
                out.append(intersect(prev, cur))
            out.append(cur)
        elif prev_in:
            out.append(intersect(prev, cur))
        prev = cur
        prev_in = cur_in
    return out if len(out) >= 3 else []


def _rings_to_commands(rings: list[list[Point]]) -> list[Cmd]:
    cmds: list[Cmd] = []
    for ring in rings:
        if len(ring) < 3:
            continue
        cmds.append(("M", round(ring[0][0], 2), round(ring[0][1], 2)))
        for p in ring[1:]:
            cmds.append(("L", round(p[0], 2), round(p[1], 2)))
        cmds.append(("Z",))
    return cmds


def _group_islands(rings: list[list[Point]]) -> list[list[list[Point]]]:
    """Group each outer ring with its enclosed counter-hole rings."""
    if not rings:
        return []
    areas = [abs(_ring_area(r)) for r in rings]
    bboxes = [_ring_bbox(r) for r in rings]
    # Sort largest area first so outers precede holes
    order = sorted(range(len(rings)), key=lambda i: areas[i], reverse=True)
    islands: list[list[list[Point]]] = []
    island_outers: list[tuple[int, tuple[float, float, float, float]]] = []

    for idx in order:
        r = rings[idx]
        bb = bboxes[idx]
        pt = r[0]
        parent: int | None = None
        for isl_idx, (outer_idx, obb) in enumerate(island_outers):
            if obb[0] <= pt[0] <= obb[2] and obb[1] <= pt[1] <= obb[3]:
                if _point_in_ring(pt, rings[outer_idx]):
                    parent = isl_idx
        if parent is not None and len(islands[parent]) == 1:
            # First nested ring is a hole inside the outer contour
            islands[parent].append(r)
        elif parent is not None:
            # Check if inside any hole (island within a hole) vs another hole of same outer
            in_hole = any(_point_in_ring(pt, h) for h in islands[parent][1:])
            if in_hole:
                islands.append([r])
                island_outers.append((idx, bb))
            else:
                islands[parent].append(r)
        else:
            islands.append([r])
            island_outers.append((idx, bb))
    return islands


def _scan_cut_threshold(
    outer_ring: list[Point],
    nx: float,
    ny: float,
    target_frac: float,
) -> float:
    """Find a cut coordinate along (nx, ny) near target_frac that hits minimum stroke thickness."""
    projs = [nx * p[0] + ny * p[1] for p in outer_ring]
    p_min, p_max = min(projs), max(projs)
    span = p_max - p_min
    if span <= 1e-3:
        return p_min
    center = p_min + target_frac * span
    lo = p_min + max(0.08, target_frac - 0.14) * span
    hi = p_min + min(0.92, target_frac + 0.14) * span

    # Measure cross-sectional chord span along perpendicular vector (-ny, nx)
    px, py = -ny, nx
    best_t = center
    best_score = float("inf")
    n = len(outer_ring)
    steps = 17
    for s in range(steps):
        t = lo + (hi - lo) * s / (steps - 1)
        crosses: list[float] = []
        for i in range(n):
            a = outer_ring[i]
            b = outer_ring[(i + 1) % n]
            da = nx * a[0] + ny * a[1] - t
            db = nx * b[0] + ny * b[1] - t
            if (da <= 0 < db) or (db <= 0 < da):
                u = da / (da - db)
                ix = a[0] + u * (b[0] - a[0])
                iy = a[1] + u * (b[1] - a[1])
                crosses.append(px * ix + py * iy)
        if not crosses:
            continue
        crosses.sort()
        thickness = 0.0
        for j in range(0, len(crosses) - 1, 2):
            thickness += crosses[j + 1] - crosses[j]
        dist_penalty = abs(t - center) / span * 0.15
        score = thickness + dist_penalty * span
        if score < best_score:
            best_score = score
            best_t = t
    return best_t


@dataclass
class CutPiece:
    letter_slot: int  # 0..k-1 in logical RTL reading order (rightmost -> leftmost)
    commands: list[Cmd]


def split_ligature_commands(
    cmds: list[Cmd],
    letter_count: int,
    tilt_deg: float = 0.0,
) -> list[CutPiece]:
    """Split a multi-letter ligature glyph's commands into `letter_count` closed sub-letter pieces.

    In RTL reading order: letter_slot 0 is rightmost (largest projected x),
    letter_slot `letter_count - 1` is leftmost.
    """
    if letter_count <= 1 or not cmds:
        return [CutPiece(0, cmds)]

    rings = commands_to_rings(cmds)
    if not rings:
        return [CutPiece(0, cmds)]

    islands = _group_islands(rings)
    # Identify the primary body island (largest outer area) vs dot/diacritic islands
    areas = [abs(_ring_area(isl[0])) for isl in islands]
    body_idx = max(range(len(islands)), key=lambda i: areas[i])
    body_island = islands[body_idx]

    rad = math.radians(tilt_deg)
    # Projection axis pointing LEFT->RIGHT with optional Nastaleeq tilt
    nx = math.cos(rad)
    ny = -math.sin(rad)

    body_projs = [nx * p[0] + ny * p[1] for p in body_island[0]]
    b_min, b_max = min(body_projs), max(body_projs)
    b_span = b_max - b_min
    if b_span <= 1e-3:
        return [CutPiece(0, cmds)]

    # Cut thresholds in ascending projection order (left-to-right), so RTL slots reverse them
    thresholds: list[float] = []
    for i in range(1, letter_count):
        frac = i / letter_count
        thresholds.append(_scan_cut_threshold(body_island[0], nx, ny, frac))
    thresholds.sort()

    # Slice body rings into `letter_count` RTL pieces
    ltr_pieces_rings: list[list[list[Point]]] = [[] for _ in range(letter_count)]
    bounds = [-1e12, *thresholds, 1e12]
    for slot_ltr in range(letter_count):
        lo_t = bounds[slot_ltr]
        hi_t = bounds[slot_ltr + 1]
        for ring in body_island:
            r1 = _clip_ring_halfplane(ring, nx, ny, lo_t, keep_ge=True) if lo_t > -1e11 else ring
            if not r1:
                continue
            r2 = _clip_ring_halfplane(r1, nx, ny, hi_t, keep_ge=False) if hi_t < 1e11 else r1
            if len(r2) >= 3 and abs(_ring_area(r2)) > 1e-3:
                ltr_pieces_rings[slot_ltr].append(r2)

    # Reverse LTR order -> RTL logical letter order (0 = rightmost)
    rtl_pieces_rings: list[list[list[Point]]] = list(reversed(ltr_pieces_rings))

    # Assign dot/diacritic islands whole to the nearest RTL slot by projection centroid
    for idx, isl in enumerate(islands):
        if idx == body_idx:
            continue
        bb = _ring_bbox(isl[0])
        cx = 0.5 * (bb[0] + bb[2])
        cy = 0.5 * (bb[1] + bb[3])
        proj = nx * cx + ny * cy
        slot_ltr = 0
        while slot_ltr < len(thresholds) and proj >= thresholds[slot_ltr]:
            slot_ltr += 1
        slot_rtl = letter_count - 1 - slot_ltr
        rtl_pieces_rings[slot_rtl].extend(isl)

    result: list[CutPiece] = []
    for rtl_slot, piece_rings in enumerate(rtl_pieces_rings):
        piece_cmds = _rings_to_commands(piece_rings)
        if piece_cmds:
            result.append(CutPiece(rtl_slot, piece_cmds))
    return result or [CutPiece(0, cmds)]


def cu2qu_reduce(cmds: list[Cmd], max_err_fu: float = 0.35) -> list[Cmd]:
    """Convert any cubic ('C') segments to pure quadratic ('Q') splines within `max_err_fu`."""
    if not cmds:
        return cmds
    has_cubic = any(c[0] == "C" for c in cmds)
    if not has_cubic:
        return cmds
    out: list[Cmd] = []
    cur: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    tol = max(0.05, float(max_err_fu))
    for cmd in cmds:
        op = cmd[0]
        if op == "M":
            cur = (float(cmd[1]), float(cmd[2]))
            start = cur
            out.append(("M", cur[0], cur[1]))
        elif op == "L":
            cur = (float(cmd[1]), float(cmd[2]))
            out.append(("L", cur[0], cur[1]))
        elif op == "Q":
            out.append(("Q", float(cmd[1]), float(cmd[2]), float(cmd[3]), float(cmd[4])))
            cur = (float(cmd[3]), float(cmd[4]))
        elif op == "C":
            p1 = (float(cmd[1]), float(cmd[2]))
            p2 = (float(cmd[3]), float(cmd[4]))
            p3 = (float(cmd[5]), float(cmd[6]))
            qpts = curve_to_quadratic((cur, p1, p2, p3), tol)
            if len(qpts) <= 2:
                out.append(("L", float(p3[0]), float(p3[1])))
            else:
                off_pts = qpts[1:-1]
                for idx, c_pt in enumerate(off_pts):
                    if idx + 1 < len(off_pts):
                        nx_pt = off_pts[idx + 1]
                        end_pt = (0.5 * (c_pt[0] + nx_pt[0]), 0.5 * (c_pt[1] + nx_pt[1]))
                    else:
                        end_pt = qpts[-1]
                    out.append(("Q", float(c_pt[0]), float(c_pt[1]), float(end_pt[0]), float(end_pt[1])))
            cur = p3
        elif op == "Z":
            out.append(("Z",))
            cur = start
    return out


def _split_contours(cmds: list[Cmd]) -> list[list[Cmd]]:
    contours: list[list[Cmd]] = []
    cur: list[Cmd] = []
    for cmd in cmds:
        if cmd[0] == "M":
            if cur:
                contours.append(cur)
            cur = [cmd]
        else:
            cur.append(cmd)
            if cmd[0] == "Z":
                contours.append(cur)
                cur = []
    if cur:
        contours.append(cur)
    return [c for c in contours if len(c) >= 2]


def _commands_bbox(cmds: list[Cmd]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for c in cmds:
        for i in range(1, len(c), 2):
            xs.append(float(c[i]))
            ys.append(float(c[i + 1]))
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return min(xs), min(ys), max(xs), max(ys)


def _shift_cmds(cmds: list[Cmd], dx: float, dy: float) -> list[Cmd]:
    out: list[Cmd] = []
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


def _group_contour_islands(
    contours: list[list[Cmd]],
) -> list[tuple[list[int], list[list[Point]], float]]:
    """Group contours into islands: returns [(contour_indices, island_rings, outer_abs_area)]."""
    rings_per_contour: list[list[Point]] = []
    valid_contours: list[list[Cmd]] = []
    for c in contours:
        rs = commands_to_rings(c)
        if rs and abs(_ring_area(rs[0])) > 1e-6:
            rings_per_contour.append(rs[0])
            valid_contours.append(c)
    if not rings_per_contour:
        return []

    areas = [abs(_ring_area(r)) for r in rings_per_contour]
    bboxes = [_ring_bbox(r) for r in rings_per_contour]
    order = sorted(range(len(rings_per_contour)), key=lambda i: areas[i], reverse=True)
    island_cidxs: list[list[int]] = []
    island_rings: list[list[list[Point]]] = []
    island_outers: list[tuple[int, tuple[float, float, float, float]]] = []

    for idx in order:
        r = rings_per_contour[idx]
        bb = bboxes[idx]
        pt = r[0]
        step_v = max(1, len(r) // 8)
        sample_pts = r[::step_v]
        parent: int | None = None
        for isl_idx, (outer_idx, obb) in enumerate(island_outers):
            # True inner holes lie within the enclosing outer contour bounds (with small rounding tolerance)
            if (
                bb[0] >= obb[0] - 1.5
                and bb[1] >= obb[1] - 1.5
                and bb[2] <= obb[2] + 1.5
                and bb[3] <= obb[3] + 1.5
            ):
                outer_r = rings_per_contour[outer_idx]
                inside_cnt = sum(1 for sp in sample_pts if _point_in_ring(sp, outer_r))
                if inside_cnt * 2 >= len(sample_pts):
                    parent = isl_idx
        if parent is not None and len(island_rings[parent]) == 1:
            island_rings[parent].append(r)
            island_cidxs[parent].append(idx)
        elif parent is not None:
            in_hole = any(
                sum(1 for sp in sample_pts if _point_in_ring(sp, h)) * 2 >= len(sample_pts)
                for h in island_rings[parent][1:]
            )
            if in_hole:
                island_rings.append([r])
                island_cidxs.append([idx])
                island_outers.append((idx, bb))
            else:
                island_rings[parent].append(r)
                island_cidxs[parent].append(idx)
        else:
            island_rings.append([r])
            island_cidxs.append([idx])
            island_outers.append((idx, bb))

    contours[:] = valid_contours
    return [
        (cidxs, irings, abs(_ring_area(irings[0])))
        for cidxs, irings in zip(island_cidxs, island_rings)
    ]


def _classify_island_kind(
    abs_area: float,
    largest_area: float,
    hole_count: int,
    w: float,
    h: float,
    island_count: int,
    upem: float,
    token_type: str,
    is_mark: bool,
) -> int:
    if token_type in ("ayah_marker", "rub_el_hizb", "sajdah"):
        return ATOM_MEDALLION
    if token_type == "waqf_sign":
        return ATOM_WAQF
    if is_mark:
        return ATOM_HARAKAT
    aspect = w / max(1e-3, h)
    max_dim = max(w, h)
    # Multi-island glyph: small satellites vs main letter body
    if island_count > 1 and hole_count == 0 and abs_area < 0.20 * largest_area and abs_area < (0.095 * upem) ** 2:
        if 0.35 <= aspect <= 2.6:
            return ATOM_DOT
    if island_count > 1 and abs_area < 0.28 * largest_area and abs_area < (0.16 * upem) ** 2:
        return ATOM_HARAKAT
    # Single-island COLR / QVP1 glyph: dots & marks arrive as standalone paths
    if island_count == 1:
        if hole_count == 0 and abs_area < (0.072 * upem) ** 2 and max_dim <= 0.135 * upem:
            if 0.38 <= aspect <= 2.4:
                return ATOM_DOT
        if abs_area < (0.115 * upem) ** 2 and max_dim <= 0.23 * upem:
            return ATOM_HARAKAT
    return ATOM_BASE


def extract_topological_invariants(cmds: list[Cmd], upem: float = 1000.0) -> tuple[int, int, int, float]:
    """Return (outer_loop_count, inner_hole_count, dot_count, signed_area) for Gate G9."""
    if not cmds:
        return (0, 0, 0, 0.0)
    contours = _split_contours(cu2qu_reduce(cmds, max_err_fu=min(0.08, max(0.04, upem * 0.00008))))
    islands = _group_contour_islands(contours)
    if not islands:
        return (0, 0, 0, 0.0)
    largest_area = max(a for _, _, a in islands)
    outer_count = len(islands)
    hole_count = sum(len(cidxs) - 1 for cidxs, _, _ in islands)
    signed_area = 0.0
    dot_count = 0
    for cidxs, irings, outer_a in islands:
        bb = _ring_bbox(irings[0])
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        kind = _classify_island_kind(
            outer_a, largest_area, len(cidxs) - 1, w, h, len(islands), upem, "word", False
        )
        if kind == ATOM_DOT:
            dot_count += 1
        signed_area += outer_a - sum(abs(_ring_area(r)) for r in irings[1:])
    return (outer_count, hole_count, dot_count, signed_area)


@dataclass
class DecomposedAtom:
    kind: int
    winding_meta: int
    offset_x: float
    offset_y: float
    bbox: tuple[float, float, float, float]
    commands: list[Cmd]


def decompose_glyph_atoms(
    cmds: list[Cmd],
    upem: float = 1000.0,
    token_type: str = "word",
    is_mark: bool = False,
    quant: int = 10,
) -> list[DecomposedAtom]:
    """Convert a glyph into quadratic-only normalized topological island atoms (BASE/DOT/HARAKAT/WAQF/MEDALLION)."""
    if not cmds:
        return []
    qcmds = cu2qu_reduce(cmds, max_err_fu=min(0.08, max(0.04, upem * 0.00008)))
    contours = _split_contours(qcmds)
    islands = _group_contour_islands(contours)
    if not islands:
        return []

    largest_area = max(a for _, _, a in islands)
    inv_q = 1.0 / max(1, quant)
    atoms: list[DecomposedAtom] = []
    for cidxs, irings, outer_a in islands:
        icmds: list[Cmd] = []
        for ci in cidxs:
            icmds.extend(contours[ci])
        bb = _commands_bbox(icmds)
        # Snap origin onto exact quantization grid BEFORE subtracting so Atom points never double-round
        x0 = round(bb[0] * quant) * inv_q
        y0 = round(bb[1] * quant) * inv_q
        x1, y1 = bb[2], bb[3]
        w, h = x1 - x0, y1 - y0
        holes = len(cidxs) - 1
        kind = _classify_island_kind(
            outer_a, largest_area, holes, w, h, len(islands), upem, token_type, is_mark
        )
        winding_meta = (1 << 4) | min(15, holes)
        local_cmds = _shift_cmds(icmds, -x0, -y0)
        atoms.append(
            DecomposedAtom(
                kind=kind,
                winding_meta=winding_meta,
                offset_x=x0,
                offset_y=y0,
                bbox=(0.0, 0.0, max(0.0, w), max(0.0, h)),
                commands=local_cmds,
            )
        )
    # Deterministic spatial sort: primary largest/rightmost bases first, then marks/dots
    atoms.sort(key=lambda a: (a.kind, -round(a.offset_x, 2), round(a.offset_y, 2)))
    return atoms
