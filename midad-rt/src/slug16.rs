//! SLG2 Normalized RGBA32UI (16B/curve = 1 texelFetch) + Float SLG1 Slug GPU Band Packer.

use crate::mtx5::{FlatAtomBank, OP_C, OP_L, OP_M, OP_Q, OP_Z};

#[derive(Default)]
pub struct SlugPacked16 {
    pub atom_count: usize,
    pub curve_count: usize,
    /// Packed [p0xy_u32, p1xy_u32, p2xy_u32, 0] per curve (4 u32s = 1 RGBA32UI texel, mapped to [-0.02*dim, 1.02*dim]).
    pub curves_rgba32ui: Vec<u32>,
    /// Unpacked floats [x0, y0, x1, y1, x2, y2] per curve for immediate compatibility or testing.
    pub curve_floats: Vec<f32>,
    /// [start, count] pairs per band (h_bands then v_bands per atom).
    pub band_headers: Vec<u32>,
    pub band_refs: Vec<u32>,
    /// Per atom: [w, h, h_start, h_bands, v_start, v_bands].
    pub atom_widths: Vec<f32>,
    pub atom_heights: Vec<f32>,
    pub atom_h_starts: Vec<u32>,
    pub atom_h_bands: Vec<u32>,
    pub atom_v_starts: Vec<u32>,
    pub atom_v_bands: Vec<u32>,
}

#[inline]
fn quant16_norm(val: f32, dim: f32) -> u32 {
    let lo = -0.02f32 * dim;
    let span = 1.04f32 * dim.max(1e-3);
    let t = ((val - lo) / span).clamp(0.0, 1.0);
    (t * 65535.0 + 0.5).floor().clamp(0.0, 65535.0) as u32
}

pub fn build_slug16_from_bank(bank: &FlatAtomBank, h_bands: usize, v_bands: usize) -> SlugPacked16 {
    let n = bank.count;
    let mut out = SlugPacked16 {
        atom_count: n,
        curve_count: 0,
        curves_rgba32ui: Vec::with_capacity(n * 48),
        curve_floats: Vec::with_capacity(n * 72),
        band_headers: Vec::with_capacity(n * (h_bands + v_bands) * 2),
        band_refs: Vec::with_capacity(n * 24),
        atom_widths: Vec::with_capacity(n),
        atom_heights: Vec::with_capacity(n),
        atom_h_starts: Vec::with_capacity(n),
        atom_h_bands: Vec::with_capacity(n),
        atom_v_starts: Vec::with_capacity(n),
        atom_v_bands: Vec::with_capacity(n),
    };

    let mut scratch: Vec<u32> = Vec::with_capacity(128);
    let mut band_idx = 0u32;

    for ai in 0..n {
        let w = (bank.max_x[ai] - bank.min_x[ai]).max(1e-3);
        let h = (bank.max_y[ai] - bank.min_y[ai]).max(1e-3);
        let first_curve = out.curve_count;

        let os = bank.op_starts[ai] as usize;
        let oc = bank.op_counts[ai] as usize;
        let mut cp = bank.coord_starts[ai] as usize;

        let mut sx = 0f32;
        let mut sy = 0f32;
        let mut px = 0f32;
        let mut py = 0f32;

        let push_quad = |out: &mut SlugPacked16, x0: f32, y0: f32, x1: f32, y1: f32, x2: f32, y2: f32| {
            out.curve_floats.extend_from_slice(&[x0, y0, x1, y1, x2, y2]);
            let p0 = quant16_norm(x0, w) | (quant16_norm(y0, h) << 16);
            let p1 = quant16_norm(x1, w) | (quant16_norm(y1, h) << 16);
            let p2 = quant16_norm(x2, w) | (quant16_norm(y2, h) << 16);
            out.curves_rgba32ui.extend_from_slice(&[p0, p1, p2, 0]);
            out.curve_count += 1;
        };

        for oi in os..os + oc {
            match bank.ops[oi] {
                OP_M => {
                    px = bank.coords[cp];
                    py = bank.coords[cp + 1];
                    sx = px;
                    sy = py;
                    cp += 2;
                }
                OP_L => {
                    let x2 = bank.coords[cp];
                    let y2 = bank.coords[cp + 1];
                    cp += 2;
                    if x2 != px || y2 != py {
                        push_quad(&mut out, px, py, 0.5 * (px + x2), 0.5 * (py + y2), x2, y2);
                        px = x2;
                        py = y2;
                    }
                }
                OP_Q => {
                    let x1 = bank.coords[cp];
                    let y1 = bank.coords[cp + 1];
                    let x2 = bank.coords[cp + 2];
                    let y2 = bank.coords[cp + 3];
                    cp += 4;
                    push_quad(&mut out, px, py, x1, y1, x2, y2);
                    px = x2;
                    py = y2;
                }
                OP_C => {
                    let x1 = bank.coords[cp];
                    let y1 = bank.coords[cp + 1];
                    let x2 = bank.coords[cp + 2];
                    let y2 = bank.coords[cp + 3];
                    let x3 = bank.coords[cp + 4];
                    let y3 = bank.coords[cp + 5];
                    cp += 6;
                    push_quad(&mut out, px, py, 0.5 * (x1 + x2), 0.5 * (y1 + y2), x3, y3);
                    px = x3;
                    py = y3;
                }
                OP_Z => {
                    if px != sx || py != sy {
                        push_quad(&mut out, px, py, 0.5 * (px + sx), 0.5 * (py + sy), sx, sy);
                        px = sx;
                        py = sy;
                    }
                }
                _ => {}
            }
        }

        let end_curve = out.curve_count;
        let h_start = band_idx;
        let inv_h = (h_bands as f32) / h;
        for b in 0..h_bands {
            let y_lo = (b as f32) / inv_h - 1e-3;
            let y_hi = ((b + 1) as f32) / inv_h + 1e-3;
            scratch.clear();
            for ci in first_curve..end_curve {
                let o = ci * 6;
                let y0 = out.curve_floats[o + 1];
                let y1 = out.curve_floats[o + 3];
                let y2 = out.curve_floats[o + 5];
                let cmin = y0.min(y1).min(y2);
                let cmax = y0.max(y1).max(y2);
                if cmax >= y_lo && cmin <= y_hi && (cmax - cmin) > 1e-5 {
                    scratch.push(ci as u32);
                }
            }
            scratch.sort_by(|&a, &b| {
                let oa = (a as usize) * 6;
                let ob = (b as usize) * 6;
                let ma = out.curve_floats[oa].max(out.curve_floats[oa + 2]).max(out.curve_floats[oa + 4]);
                let mb = out.curve_floats[ob].max(out.curve_floats[ob + 2]).max(out.curve_floats[ob + 4]);
                mb.total_cmp(&ma)
            });
            out.band_headers.push(out.band_refs.len() as u32);
            out.band_headers.push(scratch.len() as u32);
            out.band_refs.extend_from_slice(&scratch);
            band_idx += 1;
        }

        let v_start = band_idx;
        let inv_v = (v_bands as f32) / w;
        for b in 0..v_bands {
            let x_lo = (b as f32) / inv_v - 1e-3;
            let x_hi = ((b + 1) as f32) / inv_v + 1e-3;
            scratch.clear();
            for ci in first_curve..end_curve {
                let o = ci * 6;
                let x0 = out.curve_floats[o];
                let x1 = out.curve_floats[o + 2];
                let x2 = out.curve_floats[o + 4];
                let cmin = x0.min(x1).min(x2);
                let cmax = x0.max(x1).max(x2);
                if cmax >= x_lo && cmin <= x_hi && (cmax - cmin) > 1e-5 {
                    scratch.push(ci as u32);
                }
            }
            scratch.sort_by(|&a, &b| {
                let oa = (a as usize) * 6;
                let ob = (b as usize) * 6;
                let ma = out.curve_floats[oa + 1].max(out.curve_floats[oa + 3]).max(out.curve_floats[oa + 5]);
                let mb = out.curve_floats[ob + 1].max(out.curve_floats[ob + 3]).max(out.curve_floats[ob + 5]);
                mb.total_cmp(&ma)
            });
            out.band_headers.push(out.band_refs.len() as u32);
            out.band_headers.push(scratch.len() as u32);
            out.band_refs.extend_from_slice(&scratch);
            band_idx += 1;
        }

        out.atom_widths.push(w);
        out.atom_heights.push(h);
        out.atom_h_starts.push(h_start);
        out.atom_h_bands.push(h_bands as u32);
        out.atom_v_starts.push(v_start);
        out.atom_v_bands.push(v_bands as u32);
    }

    out
}
