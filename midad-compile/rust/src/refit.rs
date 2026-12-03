use kurbo::{CubicBez, Point};
use rayon::prelude::*;

use crate::outline::{FlatOutline, OP_C, OP_L, OP_M, OP_Q, OP_Z};
use crate::raster::outlines_raster_equivalent;

fn normalize_vec(vx: f64, vy: f64) -> Option<[f64; 2]> {
    let n = (vx * vx + vy * vy).sqrt();
    if n > 1e-9 {
        Some([vx / n, vy / n])
    } else {
        None
    }
}

fn contour_to_quads_only(outline: &FlatOutline, err_tol: f64) -> FlatOutline {
    if !outline.ops.contains(&OP_C) {
        return outline.clone();
    }
    let mut ops = Vec::with_capacity(outline.ops.len() * 2);
    let mut coords = Vec::with_capacity(outline.coords.len() * 2);
    let mut cur = [0.0f64; 2];
    let mut start = [0.0f64; 2];
    let mut ci = 0usize;
    let qtol = (err_tol * 0.25).max(0.02);
    for &op in &outline.ops {
        match op {
            OP_M => {
                cur = [outline.coords[ci], outline.coords[ci + 1]];
                start = cur;
                ci += 2;
                ops.push(OP_M);
                coords.extend_from_slice(&cur);
            }
            OP_L => {
                cur = [outline.coords[ci], outline.coords[ci + 1]];
                ci += 2;
                ops.push(OP_L);
                coords.extend_from_slice(&cur);
            }
            OP_Q => {
                let c = [outline.coords[ci], outline.coords[ci + 1]];
                let p = [outline.coords[ci + 2], outline.coords[ci + 3]];
                ci += 4;
                cur = p;
                ops.push(OP_Q);
                coords.extend_from_slice(&c);
                coords.extend_from_slice(&p);
            }
            OP_C => {
                let c1 = Point::new(outline.coords[ci], outline.coords[ci + 1]);
                let c2 = Point::new(outline.coords[ci + 2], outline.coords[ci + 3]);
                let p3 = Point::new(outline.coords[ci + 4], outline.coords[ci + 5]);
                ci += 6;
                let cb = CubicBez::new(Point::new(cur[0], cur[1]), c1, c2, p3);
                for (_, _, qp) in cb.to_quads(qtol) {
                    ops.push(OP_Q);
                    coords.push(qp.p1.x);
                    coords.push(qp.p1.y);
                    coords.push(qp.p2.x);
                    coords.push(qp.p2.y);
                }
                cur = [p3.x, p3.y];
            }
            _ => {
                ops.push(OP_Z);
                cur = start;
            }
        }
    }
    FlatOutline::new(ops, coords)
}

#[derive(Clone)]
struct SegEntry {
    op: u8,
    pts: [[f64; 2]; 2], // [p_end] for L; [ctrl, p_end] for Q
    start: [f64; 2],
}

fn split_contours_entries(outline: &FlatOutline) -> Vec<Vec<SegEntry>> {
    let mut contours: Vec<Vec<SegEntry>> = Vec::new();
    let mut cur_contour: Vec<SegEntry> = Vec::new();
    let mut cur = [0.0f64; 2];
    let mut start = [0.0f64; 2];
    let mut ci = 0usize;
    for &op in &outline.ops {
        match op {
            OP_M => {
                if !cur_contour.is_empty() {
                    contours.push(cur_contour);
                    cur_contour = Vec::new();
                }
                cur = [outline.coords[ci], outline.coords[ci + 1]];
                start = cur;
                ci += 2;
            }
            OP_L => {
                let p = [outline.coords[ci], outline.coords[ci + 1]];
                ci += 2;
                if (p[0] - cur[0]).hypot(p[1] - cur[1]) > 1e-6 {
                    cur_contour.push(SegEntry {
                        op: OP_L,
                        pts: [p, p],
                        start: cur,
                    });
                    cur = p;
                }
            }
            OP_Q => {
                let c = [outline.coords[ci], outline.coords[ci + 1]];
                let p = [outline.coords[ci + 2], outline.coords[ci + 3]];
                ci += 4;
                if (p[0] - cur[0]).hypot(p[1] - cur[1]) > 1e-6
                    || (c[0] - cur[0]).hypot(c[1] - cur[1]) > 1e-6
                {
                    cur_contour.push(SegEntry {
                        op: OP_Q,
                        pts: [c, p],
                        start: cur,
                    });
                    cur = p;
                }
            }
            OP_Z => {
                if !cur_contour.is_empty() {
                    if (cur[0] - start[0]).hypot(cur[1] - start[1]) > 1e-3 {
                        cur_contour.push(SegEntry {
                            op: OP_L,
                            pts: [start, start],
                            start: cur,
                        });
                    }
                    contours.push(cur_contour);
                    cur_contour = Vec::new();
                }
                cur = start;
            }
            _ => {}
        }
    }
    if !cur_contour.is_empty() {
        contours.push(cur_contour);
    }
    contours
}

fn seg_entry_tangent(seg: &SegEntry) -> [f64; 2] {
    if seg.op == OP_L {
        let p = seg.pts[0];
        normalize_vec(p[0] - seg.start[0], p[1] - seg.start[1]).unwrap_or([1.0, 0.0])
    } else {
        let c = seg.pts[0];
        let p = seg.pts[1];
        normalize_vec(c[0] - seg.start[0], c[1] - seg.start[1])
            .or_else(|| normalize_vec(p[0] - seg.start[0], p[1] - seg.start[1]))
            .unwrap_or([1.0, 0.0])
    }
}

fn seg_exit_tangent(seg: &SegEntry) -> [f64; 2] {
    if seg.op == OP_L {
        let p = seg.pts[0];
        normalize_vec(p[0] - seg.start[0], p[1] - seg.start[1]).unwrap_or([1.0, 0.0])
    } else {
        let c = seg.pts[0];
        let p = seg.pts[1];
        normalize_vec(p[0] - c[0], p[1] - c[1])
            .or_else(|| normalize_vec(p[0] - seg.start[0], p[1] - seg.start[1]))
            .unwrap_or([1.0, 0.0])
    }
}

fn sample_run_points(run: &[SegEntry]) -> Vec<[f64; 2]> {
    let mut pts = Vec::with_capacity(run.len() * 4 + 1);
    pts.push(run[0].start);
    for seg in run {
        if seg.op == OP_L {
            let len = (seg.pts[0][0] - seg.start[0]).hypot(seg.pts[0][1] - seg.start[1]);
            let steps = ((len / 10.0).ceil() as usize).clamp(1, 6);
            for k in 1..=steps {
                let t = (k as f64) / (steps as f64);
                pts.push([
                    seg.start[0] + t * (seg.pts[0][0] - seg.start[0]),
                    seg.start[1] + t * (seg.pts[0][1] - seg.start[1]),
                ]);
            }
        } else {
            let p0 = seg.start;
            let p1 = seg.pts[0];
            let p2 = seg.pts[1];
            let steps = 5usize;
            for k in 1..=steps {
                let t = (k as f64) / (steps as f64);
                let u = 1.0 - t;
                pts.push([
                    u * u * p0[0] + 2.0 * u * t * p1[0] + t * t * p2[0],
                    u * u * p0[1] + 2.0 * u * t * p1[1] + t * t * p2[1],
                ]);
            }
        }
    }
    pts
}

fn fit_single_quad(pts: &[[f64; 2]]) -> Option<([f64; 2], f64)> {
    let n = pts.len();
    if n < 3 {
        return None;
    }
    let p0 = pts[0];
    let p2 = pts[n - 1];
    let mut s = vec![0.0f64; n];
    for i in 1..n {
        let d = (pts[i][0] - pts[i - 1][0]).hypot(pts[i][1] - pts[i - 1][1]);
        s[i] = s[i - 1] + d;
    }
    let total = s[n - 1];
    if total < 1e-4 {
        return None;
    }
    let mut num_x = 0.0f64;
    let mut num_y = 0.0f64;
    let mut den = 0.0f64;
    for i in 1..n - 1 {
        let t = s[i] / total;
        let u = 1.0 - t;
        let w = 2.0 * u * t;
        let rx = pts[i][0] - (u * u * p0[0] + t * t * p2[0]);
        let ry = pts[i][1] - (u * u * p0[1] + t * t * p2[1]);
        num_x += w * rx;
        num_y += w * ry;
        den += w * w;
    }
    if den < 1e-9 {
        return None;
    }
    let c = [num_x / den, num_y / den];
    let mut max_err = 0.0f64;
    for i in 1..n - 1 {
        let t = s[i] / total;
        let u = 1.0 - t;
        let qx = u * u * p0[0] + 2.0 * u * t * c[0] + t * t * p2[0];
        let qy = u * u * p0[1] + 2.0 * u * t * c[1] + t * t * p2[1];
        let err = (pts[i][0] - qx).hypot(pts[i][1] - qy);
        if err > max_err {
            max_err = err;
        }
    }
    Some((c, max_err))
}

fn fit_poly_line_or_quads(pts: &[[f64; 2]], err_tol: f64, depth: usize, out: &mut Vec<(u8, [f64; 2], [f64; 2])>) {
    let n = pts.len();
    if n < 2 {
        return;
    }
    let p0 = pts[0];
    let p2 = pts[n - 1];
    let dx = p2[0] - p0[0];
    let dy = p2[1] - p0[1];
    let seg_len = dx.hypot(dy);
    if seg_len > 1e-5 {
        let mut max_line_err = 0.0f64;
        for p in &pts[1..n - 1] {
            let d = ((p[0] - p0[0]) * dy - (p[1] - p0[1]) * dx).abs() / seg_len;
            if d > max_line_err {
                max_line_err = d;
            }
        }
        if max_line_err <= err_tol * 0.65 {
            out.push((OP_L, p2, p2));
            return;
        }
    }
    if let Some((c, max_err)) = fit_single_quad(pts) {
        if max_err <= err_tol || depth >= 5 || n <= 5 {
            out.push((OP_Q, c, p2));
            return;
        }
    }
    // Split at max-chord point
    let mut split = n / 2;
    let mut best_d = -1.0f64;
    for i in 1..n - 1 {
        let d = if seg_len > 1e-5 {
            ((pts[i][0] - p0[0]) * dy - (pts[i][1] - p0[1]) * dx).abs() / seg_len
        } else {
            (pts[i][0] - p0[0]).hypot(pts[i][1] - p0[1])
        };
        if d > best_d {
            best_d = d;
            split = i;
        }
    }
    split = split.clamp(1, n - 2);
    fit_poly_line_or_quads(&pts[..=split], err_tol, depth + 1, out);
    fit_poly_line_or_quads(&pts[split..], err_tol, depth + 1, out);
}

pub fn refit_single_outline(outline: &FlatOutline, err_tol: f64, upem: f64, quant: f64) -> FlatOutline {
    let q_only = contour_to_quads_only(outline, err_tol);
    if q_only.ops.len() <= 14 {
        return q_only;
    }
    let contours = split_contours_entries(&q_only);
    if contours.is_empty() {
        return q_only;
    }
    let inv_q = if quant > 0.0 { 1.0 / quant } else { 1.0 };
    let snap = |v: f64| -> f64 {
        if quant > 0.0 {
            (v * quant).round() * inv_q
        } else {
            v
        }
    };

    let mut ops = Vec::with_capacity(q_only.ops.len());
    let mut coords = Vec::with_capacity(q_only.coords.len());

    for segs in &contours {
        let m = segs.len();
        if m <= 3 {
            ops.push(OP_M);
            coords.push(snap(segs[0].start[0]));
            coords.push(snap(segs[0].start[1]));
            for s in segs {
                if s.op == OP_L {
                    ops.push(OP_L);
                    coords.push(snap(s.pts[0][0]));
                    coords.push(snap(s.pts[0][1]));
                } else {
                    ops.push(OP_Q);
                    coords.push(snap(s.pts[0][0]));
                    coords.push(snap(s.pts[0][1]));
                    coords.push(snap(s.pts[1][0]));
                    coords.push(snap(s.pts[1][1]));
                }
            }
            ops.push(OP_Z);
            continue;
        }

        // Preserve corners where exit->entry angle > ~20 deg OR sharp length jump
        let mut corners = vec![false; m];
        for i in 0..m {
            let prev = &segs[(i + m - 1) % m];
            let curr = &segs[i];
            let te = seg_exit_tangent(prev);
            let ts = seg_entry_tangent(curr);
            let dot = te[0] * ts[0] + te[1] * ts[1];
            let cross = (te[0] * ts[1] - te[1] * ts[0]).abs();
            // Corner if angle > ~20 degrees or inflection/long-line break
            if dot < 0.94 || (prev.op == OP_L && curr.op == OP_L && cross > 0.25) {
                corners[i] = true;
            }
        }
        let first_corner = corners.iter().position(|&b| b).unwrap_or(0);
        let mut rotated: Vec<SegEntry> = Vec::with_capacity(m);
        let mut rot_corners: Vec<bool> = Vec::with_capacity(m);
        for k in 0..m {
            let idx = (first_corner + k) % m;
            rotated.push(segs[idx].clone());
            rot_corners.push(corners[idx]);
        }
        rot_corners[0] = true;

        ops.push(OP_M);
        coords.push(snap(rotated[0].start[0]));
        coords.push(snap(rotated[0].start[1]));

        let mut i = 0usize;
        while i < m {
            let mut j = i + 1;
            while j < m && !rot_corners[j] {
                j += 1;
            }
            let run = &rotated[i..j];
            if run.len() >= 2 {
                let pts = sample_run_points(run);
                let mut fitted: Vec<(u8, [f64; 2], [f64; 2])> = Vec::new();
                fit_poly_line_or_quads(&pts, err_tol, 0, &mut fitted);
                if fitted.len() < run.len() {
                    for (op, c, p) in fitted {
                        if op == OP_L {
                            ops.push(OP_L);
                            coords.push(snap(p[0]));
                            coords.push(snap(p[1]));
                        } else {
                            ops.push(OP_Q);
                            coords.push(snap(c[0]));
                            coords.push(snap(c[1]));
                            coords.push(snap(p[0]));
                            coords.push(snap(p[1]));
                        }
                    }
                    i = j;
                    continue;
                }
            }
            for s in run {
                if s.op == OP_L {
                    ops.push(OP_L);
                    coords.push(snap(s.pts[0][0]));
                    coords.push(snap(s.pts[0][1]));
                } else {
                    ops.push(OP_Q);
                    coords.push(snap(s.pts[0][0]));
                    coords.push(snap(s.pts[0][1]));
                    coords.push(snap(s.pts[1][0]));
                    coords.push(snap(s.pts[1][1]));
                }
            }
            i = j;
        }
        ops.push(OP_Z);
    }

    let candidate = FlatOutline::new(ops, coords);
    if candidate.cmd_count() + 1 >= q_only.cmd_count() {
        return q_only;
    }
    let (ro, rh, _) = q_only.contour_topology();
    let (co, ch, _) = candidate.contour_topology();
    if (ro, rh) != (co, ch) {
        return q_only;
    }
    let bb = q_only.bbox();
    if outlines_raster_equivalent(&[&q_only], &[&candidate], bb, upem, 192.0, 14, 512, 0) {
        candidate
    } else {
        q_only
    }
}

pub fn refit_batch_parallel(
    outlines: &[FlatOutline],
    err_tol: f64,
    upem: f64,
    quant: f64,
) -> Vec<FlatOutline> {
    outlines
        .par_iter()
        .map(|o| refit_single_outline(o, err_tol, upem, quant))
        .collect()
}
