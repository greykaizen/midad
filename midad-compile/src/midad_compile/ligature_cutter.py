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

Point = tuple[float, float]
Cmd = tuple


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
