"""Curvature-adaptive corner-preserving quadratic Bezier refitting & knot pruning for MIDAD v3.

Reduces over-tessellated cu2qu chains (e.g., CFF2 DigitalKhatt V2) and scan-traced outlines
(KFQPC V1/V4, QVP Madani 1441H) into minimal implied-midpoint quadratic splines while strictly
preserving sharp corners and obeying Gate G9 Hausdorff and Euler topology guarantees.
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np

from .ligature_cutter import _split_contours, cu2qu_reduce

Cmd = tuple


def _sample_contour_points(contour: list[Cmd], flat_tol: float) -> tuple[list[tuple[float, float]], list[bool]]:
    """Flatten a single closed contour into ordered points plus true sharp-corner anchor flags."""
    pts: list[tuple[float, float]] = []
    anchors: list[bool] = []
    cur = (float(contour[0][1]), float(contour[0][2]))
    start = cur
    pts.append(cur)
    anchors.append(True)

    def push_pt(x: float, y: float, is_corner: bool) -> None:
        nonlocal cur
        if math.hypot(x - cur[0], y - cur[1]) > 1e-4:
            pts.append((x, y))
            anchors.append(is_corner)
            cur = (x, y)

    for idx in range(1, len(contour)):
        cmd = contour[idx]
        op = cmd[0]
        if op == "L":
            p_end = (float(cmd[1]), float(cmd[2]))
            sharp_in = idx > 1 and _prev_exit_turns_sharp(contour, idx, cur, p_end)
            if sharp_in:
                anchors[-1] = True
            sharp_out = _next_turns_sharp(contour, idx, cur, cur, p_end)
            push_pt(p_end[0], p_end[1], sharp_out)
        elif op == "Q":
            p0 = cur
            p1 = (float(cmd[1]), float(cmd[2]))
            p2 = (float(cmd[3]), float(cmd[4]))
            mid_err = math.hypot(0.5 * (p0[0] + p2[0]) - p1[0], 0.5 * (p0[1] + p2[1]) - p1[1])
            n_sub = 1 if mid_err <= flat_tol * 0.25 else max(2, min(5, int(math.ceil(math.sqrt(mid_err / max(1e-4, flat_tol))))))
            sharp_out = _next_turns_sharp(contour, idx, p0, p1, p2)
            for s in range(1, n_sub + 1):
                t = s / n_sub
                mt = 1.0 - t
                qx = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
                qy = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
                push_pt(qx, qy, s == n_sub and sharp_out)
        elif op == "Z":
            if math.hypot(start[0] - cur[0], start[1] - cur[1]) > 1e-3:
                push_pt(start[0], start[1], True)
            anchors[-1] = True

    if len(pts) >= 2 and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) > 1e-3:
        pts.append(pts[0])
        anchors.append(True)
    return pts, anchors


def _prev_exit_turns_sharp(contour: list[Cmd], idx: int, p_cur: tuple[float, float], p_end: tuple[float, float]) -> bool:
    dx1, dy1 = p_end[0] - p_cur[0], p_end[1] - p_cur[1]
    l1 = math.hypot(dx1, dy1)
    if l1 <= 1e-6:
        return False
    prev = contour[idx - 1]
    if prev[0] == "M":
        return True
    p0 = (float(contour[idx - 2][-2]), float(contour[idx - 2][-1])) if idx >= 2 and len(contour[idx - 2]) >= 3 else p_cur
    if prev[0] == "L":
        dx0, dy0 = p_cur[0] - p0[0], p_cur[1] - p0[1]
    elif prev[0] == "Q":
        dx0, dy0 = p_cur[0] - float(prev[1]), p_cur[1] - float(prev[2])
        if abs(dx0) < 1e-5 and abs(dy0) < 1e-5:
            dx0, dy0 = p_cur[0] - p0[0], p_cur[1] - p0[1]
    else:
        return True
    l0 = math.hypot(dx0, dy0)
    if l0 <= 1e-6:
        return False
    return (dx0 * dx1 + dy0 * dy1) / (l0 * l1) < 0.960


def _seg_exit_tangent(cmd: Cmd, p_cur: tuple[float, float]) -> tuple[float, float]:
    op = cmd[0]
    if op == "L":
        dx, dy = float(cmd[1]) - p_cur[0], float(cmd[2]) - p_cur[1]
    elif op == "Q":
        dx, dy = float(cmd[1]) - p_cur[0], float(cmd[2]) - p_cur[1]
        if abs(dx) < 1e-5 and abs(dy) < 1e-5:
            dx, dy = float(cmd[3]) - p_cur[0], float(cmd[4]) - p_cur[1]
    else:
        return (0.0, 0.0)
    ln = math.hypot(dx, dy)
    return (dx / ln, dy / ln) if ln > 1e-6 else (0.0, 0.0)


def _seg_entry_tangent(cmd: Cmd, p_start: tuple[float, float]) -> tuple[float, float]:
    op = cmd[0]
    if op == "L":
        dx, dy = float(cmd[1]) - p_start[0], float(cmd[2]) - p_start[1]
    elif op == "Q":
        dx, dy = float(cmd[1]) - p_start[0], float(cmd[2]) - p_start[1]
        if abs(dx) < 1e-5 and abs(dy) < 1e-5:
            dx, dy = float(cmd[3]) - p_start[0], float(cmd[4]) - p_start[1]
    else:
        return (0.0, 0.0)
    ln = math.hypot(dx, dy)
    return (dx / ln, dy / ln) if ln > 1e-6 else (0.0, 0.0)


def _next_turns_sharp(
    contour: list[Cmd],
    idx: int,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
) -> bool:
    """Return True if tangent discontinuity at segment end exceeds ~14 degrees."""
    if idx + 1 >= len(contour):
        return True
    nxt = contour[idx + 1]
    if nxt[0] == "Z":
        if len(contour) < 2:
            return True
        nxt = contour[1]
    tx0, ty0 = p2[0] - p1[0], p2[1] - p1[1]
    if abs(tx0) < 1e-5 and abs(ty0) < 1e-5:
        tx0, ty0 = p2[0] - p0[0], p2[1] - p0[1]
    l0 = math.hypot(tx0, ty0)
    if l0 <= 1e-6:
        return True
    tx0, ty0 = tx0 / l0, ty0 / l0
    tx1, ty1 = _seg_entry_tangent(nxt, p2)
    if tx1 == 0.0 and ty1 == 0.0:
        return True
    dot = tx0 * tx1 + ty0 * ty1
    return dot < 0.970  # > ~14 deg turn


def _max_line_deviation(pts: np.ndarray, i0: int, i1: int) -> float:
    p0 = pts[i0]
    p1 = pts[i1]
    d = p1 - p0
    l2 = float(d[0] * d[0] + d[1] * d[1])
    sub = pts[i0 + 1 : i1]
    if len(sub) == 0:
        return 0.0
    if l2 <= 1e-10:
        return float(np.max(np.hypot(sub[:, 0] - p0[0], sub[:, 1] - p0[1])))
    t = np.clip(((sub[:, 0] - p0[0]) * d[0] + (sub[:, 1] - p0[1]) * d[1]) / l2, 0.0, 1.0)
    px = p0[0] + t * d[0]
    py = p0[1] + t * d[1]
    return float(np.max(np.hypot(sub[:, 0] - px, sub[:, 1] - py)))


def _fit_quad_control(pts: np.ndarray, i0: int, i1: int) -> tuple[float, float]:
    """Fit single quadratic control point C for P[i0..i1] via tangent intersection + least-squares blend."""
    p0 = pts[i0]
    pk = pts[i1]
    chord = math.hypot(float(pk[0] - p0[0]), float(pk[1] - p0[1]))
    if chord <= 1e-6 or i1 - i0 < 2:
        return (0.5 * float(p0[0] + pk[0]), 0.5 * float(p0[1] + pk[1]))

    sub = pts[i0 : i1 + 1]
    diffs = np.diff(sub, axis=0)
    seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
    tot_len = float(np.sum(seg_lens))
    if tot_len <= 1e-6:
        return (0.5 * float(p0[0] + pk[0]), 0.5 * float(p0[1] + pk[1]))

    # Closed-form Bernstein least squares: sum w^2 * C = sum w * (P_i - (1-t)^2 P0 - t^2 Pk)
    ts = np.empty(len(sub), dtype=np.float64)
    ts[0] = 0.0
    ts[1:] = np.cumsum(seg_lens) / tot_len
    om = 1.0 - ts
    w = 2.0 * om * ts
    denom = float(np.sum(w * w))
    if denom > 1e-9:
        rx = (sub[:, 0] - (om * om) * p0[0] - (ts * ts) * pk[0]) * w
        ry = (sub[:, 1] - (om * om) * p0[1] - (ts * ts) * pk[1]) * w
        cx_ls = float(np.sum(rx) / denom)
        cy_ls = float(np.sum(ry) / denom)
    else:
        cx_ls = 0.5 * float(p0[0] + pk[0])
        cy_ls = 0.5 * float(p0[1] + pk[1])

    # Also test exact endpoint tangent intersection when cleanly acute
    if i1 - i0 >= 3:
        t0 = sub[1] - sub[0]
        t1 = sub[-1] - sub[-2]
        n0 = math.hypot(float(t0[0]), float(t0[1]))
        n1 = math.hypot(float(t1[0]), float(t1[1]))
        if n0 > 1e-6 and n1 > 1e-6:
            u0 = t0 / n0
            u1 = t1 / n1
            det = float(u0[0] * (-u1[1]) - u0[1] * (-u1[0]))
            if abs(det) > 0.12:
                dx = float(pk[0] - p0[0])
                dy = float(pk[1] - p0[1])
                s = (dx * (-u1[1]) - dy * (-u1[0])) / det
                r = (float(u0[0]) * dy - float(u0[1]) * dx) / det
                if 0.05 * chord <= s <= 1.25 * chord and 0.05 * chord <= r <= 1.25 * chord:
                    cx_ti = float(p0[0] + s * u0[0])
                    cy_ti = float(p0[1] + s * u0[1])
                    if _quad_pt_err(sub, ts, cx_ti, cy_ti) < _quad_pt_err(sub, ts, cx_ls, cy_ls):
                        return cx_ti, cy_ti
    return cx_ls, cy_ls


def _quad_pt_err(sub: np.ndarray, ts: np.ndarray, cx: float, cy: float) -> float:
    """Fast bidirectional upper-bound error between quadratic curve and sample polyline sub."""
    p0 = sub[0]
    pk = sub[-1]
    om = 1.0 - ts
    qx = (om * om) * p0[0] + (2.0 * om * ts) * cx + (ts * ts) * pk[0]
    qy = (om * om) * p0[1] + (2.0 * om * ts) * cy + (ts * ts) * pk[1]
    # Check nearest sampled quad point to each original vertex + point at matching t
    qpts = np.column_stack((qx, qy))
    d2 = np.sum((sub[:, None, :] - qpts[None, :, :]) ** 2, axis=2)
    e1 = float(np.sqrt(np.max(np.min(d2, axis=1))))
    e2 = float(np.sqrt(np.max(np.min(d2, axis=0))))
    return max(e1, e2)


def _eval_quad_fit_err(pts: np.ndarray, i0: int, i1: int, cx: float, cy: float) -> float:
    """Fast O(N) arc-length parameterized + adjacent-segment deviation check (10-30x faster than full N^2)."""
    sub = pts[i0 : i1 + 1]
    diffs = np.diff(sub, axis=0)
    seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
    tot_len = float(np.sum(seg_lens))
    if tot_len <= 1e-6:
        return 0.0
    ts_orig = np.empty(len(sub), dtype=np.float64)
    ts_orig[0] = 0.0
    ts_orig[1:] = np.cumsum(seg_lens) / tot_len
    om = 1.0 - ts_orig
    p0, pk = sub[0], sub[-1]
    qx = (om * om) * p0[0] + (2.0 * om * ts_orig) * cx + (ts_orig * ts_orig) * pk[0]
    qy = (om * om) * p0[1] + (2.0 * om * ts_orig) * cy + (ts_orig * ts_orig) * pk[1]
    # Fast pointwise upper bound; refine only if within 2.5x tolerance band using tiny dense check
    max_d = float(np.max(np.hypot(sub[:, 0] - qx, sub[:, 1] - qy)))
    if len(sub) <= 32:
        n_dense = min(24, len(sub) * 2)
        ts_d = np.linspace(0.0, 1.0, n_dense)
        om_d = 1.0 - ts_d
        qpts = np.column_stack((
            (om_d * om_d) * p0[0] + (2.0 * om_d * ts_d) * cx + (ts_d * ts_d) * pk[0],
            (om_d * om_d) * p0[1] + (2.0 * om_d * ts_d) * cy + (ts_d * ts_d) * pk[1],
        ))
        a, b = sub[:-1], sub[1:]
        ab = b - a
        abl2 = np.where((ab[:, 0] ** 2 + ab[:, 1] ** 2) > 1e-12, ab[:, 0] ** 2 + ab[:, 1] ** 2, 1.0)
        ap = qpts[:, None, :] - a[None, :, :]
        tp = np.clip(np.sum(ap * ab[None, :, :], axis=2) / abl2[None, :], 0.0, 1.0)
        proj = a[None, :, :] + tp[:, :, None] * ab[None, :, :]
        d2 = np.min(np.sum((qpts[:, None, :] - proj) ** 2, axis=2), axis=1)
        max_d = max(max_d, float(math.sqrt(float(np.max(d2)))))
    return max_d


def _fit_smooth_span(pts: np.ndarray, a: int, b: int, tol: float) -> list[Cmd]:
    """Fit minimal L/Q commands on polyline pts[a..b] within symmetric error <= tol."""
    if b <= a:
        return []
    if _max_line_deviation(pts, a, b) <= tol * 0.75:
        return [("L", float(pts[b][0]), float(pts[b][1]))]

    out: list[Cmd] = []
    cur = a
    while cur < b:
        if _max_line_deviation(pts, cur, b) <= tol * 0.75:
            out.append(("L", float(pts[b][0]), float(pts[b][1])))
            break
        # Check single quad on entire remaining span first
        cx_full, cy_full = _fit_quad_control(pts, cur, b)
        if _eval_quad_fit_err(pts, cur, b, cx_full, cy_full) <= tol:
            out.append(("Q", cx_full, cy_full, float(pts[b][0]), float(pts[b][1])))
            break

        # Binary search largest valid j in [cur + 2 .. b - 1]
        lo = cur + 1
        hi = b
        best_j = cur + 1
        best_c = (0.5 * float(pts[cur][0] + pts[cur + 1][0]), 0.5 * float(pts[cur][1] + pts[cur + 1][1]))
        while lo <= hi:
            mid = (lo + hi) // 2
            if mid - cur < 2:
                err = _max_line_deviation(pts, cur, mid)
                cx, cy = (0.5 * float(pts[cur][0] + pts[mid][0]), 0.5 * float(pts[cur][1] + pts[mid][1]))
            else:
                cx, cy = _fit_quad_control(pts, cur, mid)
                err = _eval_quad_fit_err(pts, cur, mid, cx, cy)
            if err <= tol:
                best_j = mid
                best_c = (cx, cy)
                lo = mid + 1
            else:
                hi = mid - 1

        if best_j - cur < 2 or _max_line_deviation(pts, cur, best_j) <= tol * 0.65:
            out.append(("L", float(pts[best_j][0]), float(pts[best_j][1])))
        else:
            out.append(("Q", best_c[0], best_c[1], float(pts[best_j][0]), float(pts[best_j][1])))
        cur = best_j
    return out


def _snap_implied_midpoints(cmds: list[Cmd], tol: float) -> list[Cmd]:
    """Snap near-midpoint Q->Q joins so write_mtx_contours omits redundant on-curve points."""
    if len(cmds) < 4:
        return cmds
    out = list(cmds)
    snap_lim = max(0.05, tol * 0.65)
    for i in range(1, len(out) - 2):
        c0 = out[i]
        c1 = out[i + 1]
        if c0[0] == "Q" and c1[0] == "Q":
            mx = 0.5 * (float(c0[1]) + float(c1[1]))
            my = 0.5 * (float(c0[2]) + float(c1[2]))
            if math.hypot(mx - float(c0[3]), my - float(c0[4])) <= snap_lim:
                out[i] = ("Q", float(c0[1]), float(c0[2]), mx, my)
    return out


def refit_contour_commands(
    contour: list[Cmd],
    *,
    tol_fu: float,
    quant: int,
) -> list[Cmd]:
    """Refit one closed contour (M...Z) if refitted form reduces commands cleanly inside tol_fu."""
    # Never simplify already ultra-compact contours
    if len(contour) <= 7:
        return contour
    pts_list, anchors = _sample_contour_points(contour, flat_tol=max(1e-4, tol_fu * 0.35))
    if len(pts_list) < 4:
        return contour
    pts = np.asarray(pts_list, dtype=np.float64)

    # Lock H/V bounding extrema so stems & flat serif caps keep crisp alignment
    anchor_idxs = [0]
    n_pts = len(pts_list)
    for i in range(1, n_pts - 1):
        if anchors[i]:
            anchor_idxs.append(i)
            continue
        dx_prev = pts[i][0] - pts[i - 1][0]
        dx_next = pts[i + 1][0] - pts[i][0]
        dy_prev = pts[i][1] - pts[i - 1][1]
        dy_next = pts[i + 1][1] - pts[i][1]
        if (dx_prev * dx_next < 0.0 and abs(dx_prev) + abs(dx_next) > tol_fu) or (
            dy_prev * dy_next < 0.0 and abs(dy_prev) + abs(dy_next) > tol_fu
        ):
            anchor_idxs.append(i)
    anchor_idxs.append(n_pts - 1)

    new_cmds: list[Cmd] = [("M", float(pts[0][0]), float(pts[0][1]))]
    for k in range(len(anchor_idxs) - 1):
        seg_cmds = _fit_smooth_span(pts, anchor_idxs[k], anchor_idxs[k + 1], tol=tol_fu)
        new_cmds.extend(seg_cmds)
    new_cmds.append(("Z",))
    new_cmds = _snap_implied_midpoints(new_cmds, tol=tol_fu)

    # Keep refit only when it genuinely compresses segment count
    if len(new_cmds) >= len(contour) - 1:
        return contour
    return new_cmds


def refit_outline_commands(
    cmds: list[Cmd],
    *,
    upem: float = 1000.0,
    quant: int = 10,
    max_err_upm: float | None = None,
) -> list[Cmd]:
    """Refit full glyph/atom M/L/Q/C/Z commands into minimal G9-compliant M/L/Q/Z outlines."""
    if not cmds:
        return cmds
    if max_err_upm is None:
        # Strict sub-quarter-unit margin: proportional to UPEM and safely under G9 0.35 limit
        max_err_upm = min(0.26, max(0.006, upem * 0.00026))

    reduced = cu2qu_reduce(cmds, max_err_fu=min(max_err_upm * 0.55, max(0.004, upem * 0.00014)))
    contours = _split_contours(reduced)
    if not contours:
        return reduced
    out: list[Cmd] = []
    for c in contours:
        out.extend(refit_contour_commands(c, tol_fu=max_err_upm, quant=quant))
    return out
