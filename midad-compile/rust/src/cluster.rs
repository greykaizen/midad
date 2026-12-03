use std::collections::HashMap;
use std::hash::{Hash, Hasher};
use std::collections::hash_map::DefaultHasher;

use rayon::prelude::*;

use crate::outline::{FlatOutline, OP_C, OP_L, OP_M, OP_Q, OP_Z};
use crate::raster::outlines_raster_equivalent;

pub const KIND_BASE: u8 = 0;
pub const KIND_DOT: u8 = 1;
pub const KIND_HARAKAT: u8 = 2;

#[derive(Clone)]
pub struct PrecomputedAtom {
    pub kind: u8,
    pub winding_meta: u8,
    pub w: f64,
    pub h: f64,
    pub n_contours: usize,
    pub outer_loops: usize,
    pub inner_holes: usize,
    pub exact_sig: u64,
    pub aspect_bin: i32,
    pub norm_pts: Vec<[f64; 2]>,
    pub density: [f32; 16],
    pub outline: FlatOutline,
}

fn exact_sig_outline(
    kind: u8,
    winding: u8,
    w: f64,
    h: f64,
    outline: &FlatOutline,
    quant: f64,
) -> u64 {
    let mut hasher = DefaultHasher::new();
    kind.hash(&mut hasher);
    winding.hash(&mut hasher);
    ((w * quant).round() as i64).hash(&mut hasher);
    ((h * quant).round() as i64).hash(&mut hasher);
    outline.ops.hash(&mut hasher);
    for &c in &outline.coords {
        ((c * quant).round() as i64).hash(&mut hasher);
    }
    hasher.finish()
}

fn sample_normalized_pts(outline: &FlatOutline, w: f64, h: f64) -> (usize, Vec<[f64; 2]>, [f32; 16]) {
    let rings = outline.flatten_rings(1.0, 0.0, 0.0, 4);
    let n_contours = outline.ops.iter().filter(|&&op| op == OP_M).count().max(rings.len());
    let mut all_pts: Vec<[f64; 2]> = Vec::new();
    let iw = 1.0 / w.max(1e-4);
    let ih = 1.0 / h.max(1e-4);
    for r in &rings {
        for p in r {
            all_pts.push([p[0] * iw, p[1] * ih]);
        }
    }
    // Downsample uniformly if large
    let sampled = if all_pts.len() > 64 {
        let mut out = Vec::with_capacity(64);
        let n = all_pts.len();
        for i in 0..64 {
            out.push(all_pts[(i * n) / 64]);
        }
        out
    } else {
        all_pts
    };
    let mut density = [0.0f32; 16];
    for p in &sampled {
        let gx = (p[0] * 3.99).clamp(0.0, 3.0) as usize;
        let gy = (p[1] * 3.99).clamp(0.0, 3.0) as usize;
        density[gy * 4 + gx] += 1.0;
    }
    let inv_n = 1.0f32 / (sampled.len().max(1) as f32);
    for d in &mut density {
        *d *= inv_n;
    }
    let _ = (OP_L, OP_Q, OP_C, OP_Z);
    (n_contours, sampled, density)
}

pub fn precompute_atom(
    kind: u8,
    winding_meta: u8,
    w: f64,
    h: f64,
    outline: FlatOutline,
    quant: f64,
) -> PrecomputedAtom {
    let exact_sig = exact_sig_outline(kind, winding_meta, w, h, &outline, quant);
    let (n_contours, norm_pts, density) = sample_normalized_pts(&outline, w, h);
    let (outer_loops, inner_holes, _) = outline.contour_topology();
    let ratio = w.max(1e-4) / h.max(1e-4);
    let aspect_bin = (ratio.log2() * 4.0).round() as i32;
    PrecomputedAtom {
        kind,
        winding_meta,
        w: w.max(1e-4),
        h: h.max(1e-4),
        n_contours,
        outer_loops,
        inner_holes,
        exact_sig,
        aspect_bin,
        norm_pts,
        density,
        outline,
    }
}

fn dir_seg_hausdorff_upm(a_pts: &[[f64; 2]], b_pts: &[[f64; 2]], mw: f64, mh: f64) -> f64 {
    if a_pts.len() < 2 || b_pts.len() < 2 {
        return 9999.0;
    }
    let mut max_d2 = 0.0f64;
    for p in a_pts {
        let px = p[0] * mw;
        let py = p[1] * mh;
        let mut best_d2 = f64::INFINITY;
        for seg in b_pts.windows(2) {
            let ax = seg[0][0] * mw;
            let ay = seg[0][1] * mh;
            let bx = seg[1][0] * mw;
            let by = seg[1][1] * mh;
            let abx = bx - ax;
            let aby = by - ay;
            let abl2 = abx * abx + aby * aby;
            let t = if abl2 > 1e-10 {
                (((px - ax) * abx + (py - ay) * aby) / abl2).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let qx = ax + t * abx;
            let qy = ay + t * aby;
            let d2 = (px - qx) * (px - qx) + (py - qy) * (py - qy);
            if d2 < best_d2 {
                best_d2 = d2;
            }
        }
        if best_d2 > max_d2 {
            max_d2 = best_d2;
        }
    }
    max_d2.sqrt()
}

pub fn fast_seg_hausdorff_upm(a_pts: &[[f64; 2]], b_pts: &[[f64; 2]], mw: f64, mh: f64) -> f64 {
    dir_seg_hausdorff_upm(a_pts, b_pts, mw, mh).max(dir_seg_hausdorff_upm(b_pts, a_pts, mw, mh))
}

pub struct ClusterOutput {
    pub masters: Vec<PrecomputedAtom>,
    pub assignments: Vec<(usize, u16, u16)>, // (master_idx, sx_permille, sy_permille)
    pub exact_hits: usize,
    pub approx_hits: usize,
    pub jbig2_rejects: usize,
}

pub fn cluster_atoms_native(
    inputs: Vec<(u8, u8, f64, f64, FlatOutline)>,
    upem: f64,
    quant: f64,
    tol_upm: f64,
    max_scale_base: f64,
    max_scale_mark: f64,
    max_bucket_scan: usize,
) -> ClusterOutput {
    let pre: Vec<PrecomputedAtom> = inputs
        .into_par_iter()
        .map(|(kind, winding, w, h, outline)| precompute_atom(kind, winding, w, h, outline, quant))
        .collect();

    let mut masters: Vec<PrecomputedAtom> = Vec::new();
    let mut exact_map: HashMap<(u8, u8, u64), usize> = HashMap::new();
    let mut buckets: HashMap<(u8, usize, i32), Vec<usize>> = HashMap::new();
    let mut assignments: Vec<(usize, u16, u16)> = Vec::with_capacity(pre.len());
    let mut exact_hits = 0usize;
    let mut approx_hits = 0usize;
    let mut jbig2_rejects = 0usize;

    for atom in pre {
        let ek = (atom.kind, atom.winding_meta, atom.exact_sig);
        if let Some(&mid) = exact_map.get(&ek) {
            exact_hits += 1;
            assignments.push((mid, 1000, 1000));
            continue;
        }

        let max_delta = if atom.kind == KIND_DOT || atom.kind == KIND_HARAKAT {
            max_scale_mark
        } else {
            max_scale_base
        };
        let eff_tol = if atom.kind == KIND_DOT || atom.kind == KIND_HARAKAT {
            tol_upm.max(upem * 0.003).min(upem * 0.008)
        } else {
            (tol_upm * 0.65).min(upem * 0.0024)
        };

        let mut cand_indices: Vec<(f32, usize)> = Vec::new();
        let bin_span: &[i32] = if atom.kind == KIND_DOT || atom.kind == KIND_HARAKAT {
            &[-3, -2, -1, 0, 1, 2, 3]
        } else {
            &[-1, 0, 1]
        };
        for &db in bin_span {
            if let Some(list) = buckets.get(&(atom.kind, atom.n_contours, atom.aspect_bin + db)) {
                for &mid in list {
                    let m = &masters[mid];
                    if m.outer_loops != atom.outer_loops || m.inner_holes != atom.inner_holes {
                        continue;
                    }
                    let sx = atom.w / m.w;
                    let sy = atom.h / m.h;
                    if (sx - 1.0).abs() > max_delta || (sy - 1.0).abs() > max_delta {
                        continue;
                    }
                    let mut l1 = 0.0f32;
                    for i in 0..16 {
                        l1 += (atom.density[i] - m.density[i]).abs();
                    }
                    if l1 <= 0.42 {
                        cand_indices.push((l1, mid));
                    }
                }
            }
        }
        cand_indices.sort_by(|a, b| a.0.total_cmp(&b.0));
        cand_indices.truncate(max_bucket_scan.max(16));

        let mut matched: Option<(usize, u16, u16)> = None;
        let mut verified = 0usize;
        for (_, mid) in cand_indices {
            if verified >= 6 {
                break;
            }
            let m = &masters[mid];
            verified += 1;
            let dist = fast_seg_hausdorff_upm(&atom.norm_pts, &m.norm_pts, atom.w, atom.h);
            if dist <= eff_tol {
                let sx = atom.w / m.w;
                let sy = atom.h / m.h;
                let scaled_master = m.outline.scale_translated(sx, sy, 0.0, 0.0);
                let bb = [0.0, 0.0, atom.w, atom.h];
                if outlines_raster_equivalent(
                    &[&atom.outline],
                    &[&scaled_master],
                    bb,
                    upem,
                    192.0,
                    14,
                    512,
                    0,
                ) {
                    let sx_pm = ((sx * 1000.0).round() as i32).clamp(250, 4000) as u16;
                    let sy_pm = ((sy * 1000.0).round() as i32).clamp(250, 4000) as u16;
                    matched = Some((mid, sx_pm, sy_pm));
                    break;
                } else {
                    jbig2_rejects += 1;
                }
            }
        }

        if let Some(hit) = matched {
            approx_hits += 1;
            assignments.push(hit);
        } else {
            let mid = masters.len();
            exact_map.insert(ek, mid);
            buckets
                .entry((atom.kind, atom.n_contours, atom.aspect_bin))
                .or_default()
                .push(mid);
            masters.push(atom);
            assignments.push((mid, 1000, 1000));
        }
    }

    ClusterOutput {
        masters,
        assignments,
        exact_hits,
        approx_hits,
        jbig2_rejects,
    }
}
