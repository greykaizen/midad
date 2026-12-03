use crate::outline::{ring_bbox, ring_signed_area, FlatOutline, OP_L, OP_M, OP_Z};
use crate::raster::outlines_raster_equivalent;
use crate::refit::refit_single_outline;

fn clip_ring_halfplane(ring: &[[f64; 2]], x_cut: f64, keep_left: bool) -> Vec<[f64; 2]> {
    if ring.len() < 3 {
        return Vec::new();
    }
    let clean: Vec<[f64; 2]> = if ring.first() == ring.last() {
        ring[..ring.len() - 1].to_vec()
    } else {
        ring.to_vec()
    };
    if clean.len() < 3 {
        return Vec::new();
    }
    let inside = |p: [f64; 2]| -> bool {
        if keep_left {
            p[0] <= x_cut + 1e-6
        } else {
            p[0] >= x_cut - 1e-6
        }
    };
    let intersect = |a: [f64; 2], b: [f64; 2]| -> [f64; 2] {
        let dx = b[0] - a[0];
        if dx.abs() < 1e-12 {
            [x_cut, a[1]]
        } else {
            let t = ((x_cut - a[0]) / dx).clamp(0.0, 1.0);
            [x_cut, a[1] + t * (b[1] - a[1])]
        }
    };

    let mut out: Vec<[f64; 2]> = Vec::with_capacity(clean.len() + 2);
    let n = clean.len();
    for i in 0..n {
        let s = clean[i];
        let e = clean[(i + 1) % n];
        let si = inside(s);
        let ei = inside(e);
        if ei {
            if !si {
                out.push(intersect(s, e));
            }
            out.push(e);
        } else if si {
            out.push(intersect(s, e));
        }
    }
    out
}

fn rings_to_outline(rings: &[Vec<[f64; 2]>], shift_x: f64, shift_y: f64, quant: f64) -> Option<(f64, f64, f64, f64, FlatOutline)> {
    let valid: Vec<&Vec<[f64; 2]>> = rings.iter().filter(|r| r.len() >= 3 && ring_signed_area(r).abs() > 1.0).collect();
    if valid.is_empty() {
        return None;
    }
    let inv_q = if quant > 0.0 { 1.0 / quant } else { 1.0 };
    let snap = |v: f64| -> f64 {
        if quant > 0.0 {
            (v * quant).round() * inv_q
        } else {
            v
        }
    };
    let mut x0 = f64::INFINITY;
    let mut y0 = f64::INFINITY;
    let mut x1 = f64::NEG_INFINITY;
    let mut y1 = f64::NEG_INFINITY;
    for r in &valid {
        let bb = ring_bbox(r);
        x0 = x0.min(bb[0]);
        y0 = y0.min(bb[1]);
        x1 = x1.max(bb[2]);
        y1 = y1.max(bb[3]);
    }
    let ox = snap(x0);
    let oy = snap(y0);
    let _ = (shift_x, shift_y);

    let mut ops = Vec::new();
    let mut coords = Vec::new();
    for r in valid {
        ops.push(OP_M);
        coords.push(snap(r[0][0] - ox));
        coords.push(snap(r[0][1] - oy));
        for p in &r[1..] {
            let sx = snap(p[0] - ox);
            let sy = snap(p[1] - oy);
            let lx = coords[coords.len() - 2];
            let ly = coords[coords.len() - 1];
            if (sx - lx).abs() > 1e-4 || (sy - ly).abs() > 1e-4 {
                ops.push(OP_L);
                coords.push(sx);
                coords.push(sy);
            }
        }
        ops.push(OP_Z);
    }
    if ops.len() < 4 {
        return None;
    }
    Some((ox, oy, (x1 - ox).max(0.0), (y1 - oy).max(0.0), FlatOutline::new(ops, coords)))
}

fn vertical_thickness_at_x(rings: &[Vec<[f64; 2]>], x_cut: f64) -> Option<(f64, usize)> {
    let mut ys: Vec<f64> = Vec::new();
    for r in rings {
        for seg in r.windows(2) {
            let x0 = seg[0][0];
            let x1 = seg[1][0];
            if (x0 <= x_cut && x1 > x_cut) || (x1 <= x_cut && x0 > x_cut) {
                let t = (x_cut - x0) / (x1 - x0);
                ys.push(seg[0][1] + t * (seg[1][1] - seg[0][1]));
            }
        }
    }
    if ys.len() % 2 != 0 {
        return None;
    }
    ys.sort_by(|a, b| a.total_cmp(b));
    let mut span_sum = 0.0;
    let mut intervals = 0usize;
    for pair in ys.chunks_exact(2) {
        let dy = (pair[1] - pair[0]).abs();
        if dy > 1e-3 {
            span_sum += dy;
            intervals += 1;
        }
    }
    Some((span_sum, intervals))
}

#[derive(Clone)]
pub struct SplitPiece {
    pub dx: f64,
    pub dy: f64,
    pub w: f64,
    pub h: f64,
    pub outline: FlatOutline,
}

/// Attempt one clean vertical baseline-neck cut on a complex `BASE` atom (`kind == 0`).
/// Returns `Some(pieces)` only when the union reproduces 0 hard pixel errors at 192 px/em.
pub fn try_split_subword_atom(
    outline: &FlatOutline,
    upem: f64,
    quant: f64,
) -> Option<Vec<SplitPiece>> {
    let bb = outline.bbox();
    let w = bb[2] - bb[0];
    let h = bb[3] - bb[1];
    if outline.cmd_count() < 28 || w < 0.42 * upem || h < 0.12 * upem {
        return None;
    }
    let (_, holes, total_area) = outline.contour_topology();
    if total_area <= 1.0 {
        return None;
    }

    let rings = outline.flatten_rings(1.0, 0.0, 0.0, 8);
    if rings.is_empty() {
        return None;
    }

    // Check 19 interior candidate x positions across [26%, 74%] of width
    let mut best_x: Option<f64> = None;
    let mut best_thick = f64::INFINITY;
    for step in 0..19 {
        let frac = 0.26 + (0.48 * (step as f64)) / 18.0;
        let x_cut = bb[0] + frac * w;
        if let Some((thick, intervals)) = vertical_thickness_at_x(&rings, x_cut) {
            if intervals <= 1 && thick < 0.115 * upem && thick < best_thick {
                best_thick = thick;
                best_x = Some(x_cut);
            }
        }
    }
    let x_cut = best_x?;

    let left_rings: Vec<Vec<[f64; 2]>> = rings
        .iter()
        .map(|r| clip_ring_halfplane(r, x_cut, true))
        .filter(|r| r.len() >= 3)
        .collect();
    let right_rings: Vec<Vec<[f64; 2]>> = rings
        .iter()
        .map(|r| clip_ring_halfplane(r, x_cut, false))
        .filter(|r| r.len() >= 3)
        .collect();

    let (lox, loy, lw, lh, l_raw) = rings_to_outline(&left_rings, 0.0, 0.0, quant)?;
    let (rox, roy, rw, rh, r_raw) = rings_to_outline(&right_rings, 0.0, 0.0, quant)?;

    let (l_out, l_hol, l_area) = l_raw.contour_topology();
    let (r_out, r_hol, r_area) = r_raw.contour_topology();
    if l_out == 0 || r_out == 0 || (l_hol + r_hol) != holes {
        return None;
    }
    if l_area < 0.14 * total_area || r_area < 0.14 * total_area {
        return None;
    }

    let refit_tol = (upem * 0.00018).clamp(0.10, 0.22);
    let l_fit = refit_single_outline(&l_raw, refit_tol, upem, quant);
    let r_fit = refit_single_outline(&r_raw, refit_tol, upem, quant);

    let l_world = l_fit.scale_translated(1.0, 1.0, lox, loy);
    let r_world = r_fit.scale_translated(1.0, 1.0, rox, roy);
    if !outlines_raster_equivalent(
        &[outline],
        &[&l_world, &r_world],
        bb,
        upem,
        192.0,
        24,
        220,
        0,
    ) {
        return None;
    }

    // Order right-to-left (dx descending) to match MIDAD Arabic convention
    let mut pieces = vec![
        SplitPiece { dx: rox - bb[0], dy: roy - bb[1], w: rw, h: rh, outline: r_fit },
        SplitPiece { dx: lox - bb[0], dy: loy - bb[1], w: lw, h: lh, outline: l_fit },
    ];
    pieces.sort_by(|a, b| b.dx.total_cmp(&a.dx));
    Some(pieces)
}
