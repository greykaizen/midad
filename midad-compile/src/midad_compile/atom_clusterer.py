"""Vector JBIG2-style cross-page Master Atom Dictionary & Affine Instancing for MIDAD v3.

Canonicalizes calligraphic atom shapes (dots, harakat, waqf marks, rosettes, and recurring rasm
components) across 604 Mushaf pages via aspect/occupancy LSH bucketing + exact Hausdorff verification
(<= 0.25 UPM under quantized affine scaling), falling back to exact local atoms whenever needed.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np

from .codec_writer import MagAtom, compute_commands_bbox
from .v2_packer import measure_hausdorff_upm

Cmd = tuple


def scale_commands(cmds: list[Cmd], sx: float, sy: float) -> list[Cmd]:
    """Scale origin-normalized M/L/Q/C/Z commands by (sx, sy)."""
    if abs(sx - 1.0) <= 1e-6 and abs(sy - 1.0) <= 1e-6:
        return cmds
    out: list[Cmd] = []
    for c in cmds:
        op = c[0]
        if op in ("M", "L"):
            out.append((op, float(c[1]) * sx, float(c[2]) * sy))
        elif op == "Q":
            out.append(("Q", float(c[1]) * sx, float(c[2]) * sy, float(c[3]) * sx, float(c[4]) * sy))
        elif op == "C":
            out.append((
                "C",
                float(c[1]) * sx,
                float(c[2]) * sy,
                float(c[3]) * sx,
                float(c[4]) * sy,
                float(c[5]) * sx,
                float(c[6]) * sy,
            ))
        else:
            out.append(("Z",))
    return out


def _sample_fast_points(cmds: list[Cmd], quad_samples: int = 3) -> tuple[np.ndarray, int]:
    """Sample lightweight polyline points + contour count for fast LSH & pre-filtering."""
    pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    contours = 0
    ts = [i / quad_samples for i in range(1, quad_samples + 1)]
    for c in cmds:
        op = c[0]
        if op == "M":
            contours += 1
            cx, cy = float(c[1]), float(c[2])
            pts.append((cx, cy))
        elif op == "L":
            cx, cy = float(c[1]), float(c[2])
            pts.append((cx, cy))
        elif op == "Q":
            p1x, p1y, p2x, p2y = float(c[1]), float(c[2]), float(c[3]), float(c[4])
            for t in ts:
                mt = 1.0 - t
                pts.append((
                    mt * mt * cx + 2.0 * mt * t * p1x + t * t * p2x,
                    mt * mt * cy + 2.0 * mt * t * p1y + t * t * p2y,
                ))
            cx, cy = p2x, p2y
        elif op == "C":
            cx, cy = float(c[5]), float(c[6])
            pts.append((cx, cy))
    if not pts:
        return np.zeros((0, 2), dtype=np.float64), contours
    return np.asarray(pts, dtype=np.float64), contours


def _exact_sig(kind: int, wmeta: int, cmds: list[Cmd], quant: int) -> bytes:
    parts = [f"{kind}:{wmeta}:{len(cmds)}"]
    for c in cmds:
        parts.append(c[0])
        for v in c[1:]:
            parts.append(str(int(round(float(v) * quant))))
    return hashlib.blake2b(";".join(parts).encode("ascii"), digest_size=16).digest()


def _bucket_keys(
    kind: int,
    n_contours: int,
    pts: np.ndarray,
    w: float,
    h: float,
) -> tuple[tuple[int, int, int], np.ndarray, np.ndarray]:
    norm = np.empty_like(pts)
    norm[:, 0] = pts[:, 0] / w
    norm[:, 1] = pts[:, 1] / h
    density = np.zeros(16, dtype=np.float32)
    gxs = np.clip((norm[:, 0] * 3.99).astype(np.int32), 0, 3)
    gys = np.clip((norm[:, 1] * 3.99).astype(np.int32), 0, 3)
    for gx, gy in zip(gxs, gys):
        density[int(gy) * 4 + int(gx)] += 1.0
    inv_n = 1.0 / max(1, len(pts))
    density *= inv_n
    aspect_bin = int(round(math.log2(max(1e-4, w) / max(1e-4, h)) * 8.0))
    return (kind, n_contours, aspect_bin), norm, density


def _fast_seg_hausdorff(pts_a: np.ndarray, pts_b: np.ndarray) -> float:
    """Fast bidirectional symmetric point-to-segment Hausdorff on closed polyline rings."""
    if len(pts_a) < 2 or len(pts_b) < 2:
        return 9999.0

    def dir_max(p: np.ndarray, q: np.ndarray) -> float:
        a = q[:-1]
        b = q[1:]
        ab = b - a
        abl2 = ab[:, 0] ** 2 + ab[:, 1] ** 2
        abl2_safe = np.where(abl2 > 1e-10, abl2, 1.0)
        ap = p[:, None, :] - a[None, :, :]
        t = np.clip(np.sum(ap * ab[None, :, :], axis=2) / abl2_safe[None, :], 0.0, 1.0)
        proj = a[None, :, :] + t[:, :, None] * ab[None, :, :]
        d2 = np.sum((p[:, None, :] - proj) ** 2, axis=2)
        return math.sqrt(float(np.max(np.min(d2, axis=1))))

    return max(dir_max(pts_a, pts_b), dir_max(pts_b, pts_a))


@dataclass
class MasterMatch:
    master_idx: int
    sx_permille: int
    sy_permille: int
    exact_hit: bool


class MasterAtomPool:
    """Edition-wide deduplicating + Hausdorff-clustering pool for MAG3 Master Atoms."""

    def __init__(
        self,
        *,
        upem: float = 1000.0,
        quant: int = 4,
        tol_upm: float | None = None,
        max_scale_delta: float = 0.14,
        max_bucket_scan: int = 24,
        top_k_verify: int = 2,
    ) -> None:
        self.upem = upem
        self.quant = quant
        self.tol_upm = tol_upm if tol_upm is not None else min(0.24, max(0.005, upem * 0.00024))
        self.max_scale_delta = max_scale_delta
        self.max_bucket_scan = max_bucket_scan
        self.top_k_verify = top_k_verify
        self.masters: list[MagAtom] = []
        self._master_pts_norm: list[np.ndarray] = []
        self._master_wh: list[tuple[float, float]] = []
        self._master_density: list[np.ndarray] = []
        self._exact_map: dict[bytes, int] = {}
        self._buckets: dict[tuple[int, int, int], list[int]] = {}
        self.total_queries = 0
        self.exact_hits = 0
        self.cluster_hits = 0

    def intern_atom(self, atom: MagAtom, *, tol_override: float | None = None) -> MasterMatch:
        """Return existing matching MasterAtom + quantized affine scale, or append a new MasterAtom."""
        self.total_queries += 1
        tol_limit = self.tol_upm if tol_override is None else tol_override
        sig = _exact_sig(atom.kind, atom.winding_meta, atom.commands, self.quant)
        exact_idx = self._exact_map.get(sig)
        if exact_idx is not None:
            self.exact_hits += 1
            return MasterMatch(exact_idx, 1000, 1000, True)

        pts, n_contours = _sample_fast_points(atom.commands, quad_samples=3)
        bb = atom.bbox if atom.bbox[2] > atom.bbox[0] else compute_commands_bbox(atom.commands)
        w = max(1e-3, float(bb[2] - bb[0]))
        h = max(1e-3, float(bb[3] - bb[1]))

        can_cluster = len(pts) >= 3 and not (atom.kind == 0 and len(atom.commands) > 55)
        if can_cluster:
            bkey, pts_norm, cand_dens = _bucket_keys(atom.kind, n_contours, pts, w, h)
            cands = self._buckets.get(bkey, ())
            shortlist: list[tuple[float, int, int, int]] = []
            max_l1 = 0.24 if atom.kind == 0 else 0.44
            m_wh = self._master_wh
            m_list = self.masters
            m_dens = self._master_density
            wm = atom.winding_meta
            max_sd = self.max_scale_delta
            for m_idx in cands[-self.max_bucket_scan :]:
                if m_list[m_idx].winding_meta != wm:
                    continue
                mw, mh = m_wh[m_idx]
                sx_raw = w / mw
                sy_raw = h / mh
                if abs(sx_raw - 1.0) > max_sd or abs(sy_raw - 1.0) > max_sd:
                    continue
                l1 = float(np.abs(cand_dens - m_dens[m_idx]).sum())
                if l1 > max_l1:
                    continue
                sx_pm = max(500, min(2000, int(round(sx_raw * 1000.0))))
                sy_pm = max(500, min(2000, int(round(sy_raw * 1000.0))))
                shortlist.append((l1, m_idx, sx_pm, sy_pm))
            if len(shortlist) > 2:
                shortlist.sort(key=lambda x: x[0])
                shortlist = shortlist[:2]

            best_m_idx = -1
            best_coarse = tol_limit * 1.05
            best_sx_pm, best_sy_pm = 1000, 1000
            for _, m_idx, sx_pm, sy_pm in shortlist:
                mw, mh = m_wh[m_idx]
                sx = sx_pm / 1000.0
                sy = sy_pm / 1000.0
                m_scaled_pts = self._master_pts_norm[m_idx] * np.array([mw * sx, mh * sy], dtype=np.float64)
                coarse = _fast_seg_hausdorff(pts, m_scaled_pts)
                if coarse < best_coarse:
                    best_coarse = coarse
                    best_m_idx = m_idx
                    best_sx_pm, best_sy_pm = sx_pm, sy_pm
                    if coarse <= tol_limit * 0.85:
                        break
            if best_m_idx >= 0:
                if best_coarse <= tol_limit * 0.90:
                    self.cluster_hits += 1
                    return MasterMatch(best_m_idx, best_sx_pm, best_sy_pm, False)
                scaled_cmds = scale_commands(
                    self.masters[best_m_idx].commands, best_sx_pm / 1000.0, best_sy_pm / 1000.0
                )
                if measure_hausdorff_upm(atom.commands, scaled_cmds) <= tol_limit:
                    self.cluster_hits += 1
                    return MasterMatch(best_m_idx, best_sx_pm, best_sy_pm, False)
        else:
            bkey, pts_norm, cand_dens = None, np.zeros((0, 2), dtype=np.float64), np.zeros(16, dtype=np.float32)

        m_idx = len(self.masters)
        self.masters.append(atom)
        self._master_pts_norm.append(pts_norm)
        self._master_wh.append((w, h))
        self._master_density.append(cand_dens)
        self._exact_map[sig] = m_idx
        if bkey is not None:
            self._buckets.setdefault(bkey, []).append(m_idx)
        return MasterMatch(m_idx, 1000, 1000, False)

    def stats(self) -> dict[str, int | float]:
        return {
            "totalQueries": self.total_queries,
            "masterCount": len(self.masters),
            "exactHits": self.exact_hits,
            "clusterHits": self.cluster_hits,
            "dedupRatio": round(1.0 - (len(self.masters) / max(1, self.total_queries)), 4),
        }
