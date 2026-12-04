//! MTX5 Split-Stream decoder writing contiguous flat SoA ops & coords (0 heap churn).

use crate::reader::Cursor;

pub const OP_M: u8 = 0;
pub const OP_L: u8 = 1;
pub const OP_Q: u8 = 2;
pub const OP_C: u8 = 3;
pub const OP_Z: u8 = 4;

const MTX_OP_LINE: u8 = 0;
const MTX_OP_QUAD: u8 = 1;
const MTX_OP_QUAD_IMPLIED: u8 = 2;

pub struct FlatAtomBank {
    pub count: usize,
    pub kinds: Vec<u8>,
    pub winds: Vec<u8>,
    pub min_x: Vec<f32>,
    pub min_y: Vec<f32>,
    pub max_x: Vec<f32>,
    pub max_y: Vec<f32>,
    pub op_starts: Vec<u32>,
    pub op_counts: Vec<u32>,
    pub ops: Vec<u8>,
    pub coord_starts: Vec<u32>,
    pub coord_counts: Vec<u32>,
    pub coords: Vec<f32>,
}

pub fn decode_mtx5_into_bank(
    cur: &mut Cursor<'_>,
    count: usize,
    quant: i32,
    kinds: Vec<u8>,
    winds: Vec<u8>,
    min_x: Vec<f32>,
    min_y: Vec<f32>,
    max_x: Vec<f32>,
    max_y: Vec<f32>,
) -> FlatAtomBank {
    if count == 0 {
        return FlatAtomBank {
            count: 0,
            kinds,
            winds,
            min_x,
            min_y,
            max_x,
            max_y,
            op_starts: Vec::new(),
            op_counts: Vec::new(),
            ops: Vec::new(),
            coord_starts: Vec::new(),
            coord_counts: Vec::new(),
            coords: Vec::new(),
        };
    }

    let inv_q = 1.0f32 / (quant as f32);
    let second_order = (cur.u8() & 1) != 0;
    let mut contour_counts = Vec::with_capacity(count);
    let mut tot_contours = 0usize;
    for _ in 0..count {
        let cc = cur.varint();
        tot_contours += cc;
        contour_counts.push(cc);
    }

    let mut op_counts_per_contour = Vec::with_capacity(tot_contours);
    for _ in 0..tot_contours {
        op_counts_per_contour.push(cur.varint());
    }

    let n_ops = cur.varint();
    let op_bytes = cur.slice((n_ops + 3) / 4);
    let n_pts = cur.varint();
    let sign_bytes = cur.slice((n_pts + 3) / 4);

    let dx_len = cur.varint();
    let dx_slice = cur.slice(dx_len);
    let dy_len = cur.varint();
    let dy_slice = cur.slice(dy_len);

    let mut dx_vals = Vec::with_capacity(n_pts);
    let mut c_dx = Cursor::new(dx_slice);
    for i in 0..n_pts {
        let m = c_dx.u255();
        let sv = (sign_bytes[i >> 2] >> ((i & 3) * 2)) & 3;
        dx_vals.push(if (sv & 1) != 0 { -m } else { m });
    }

    let mut dy_vals = Vec::with_capacity(n_pts);
    let mut c_dy = Cursor::new(dy_slice);
    for i in 0..n_pts {
        let m = c_dy.u255();
        let sv = (sign_bytes[i >> 2] >> ((i & 3) * 2)) & 3;
        dy_vals.push(if (sv & 2) != 0 { -m } else { m });
    }

    let mut op_starts = Vec::with_capacity(count);
    let mut op_counts = Vec::with_capacity(count);
    let mut out_ops = Vec::with_capacity(n_ops + tot_contours);
    let mut coord_starts = Vec::with_capacity(count);
    let mut coord_counts = Vec::with_capacity(count);
    let mut out_coords = Vec::with_capacity(n_pts * 2 + tot_contours * 4);

    let mut c_idx = 0usize;
    let mut op_cursor = 0usize;
    let mut pt_cursor = 0usize;
    let mut seg_ops: Vec<u8> = Vec::with_capacity(64);
    let mut seg_ctrls: Vec<(i32, i32)> = Vec::with_capacity(64);
    let mut seg_ends: Vec<(i32, i32)> = Vec::with_capacity(64);

    for ai in 0..count {
        let cc = contour_counts[ai];
        let o_s = out_ops.len() as u32;
        let c_s = out_coords.len() as u32;

        let mut px_prev = 0i32;
        let mut py_prev = 0i32;
        for _ in 0..cc {
            let oc = op_counts_per_contour[c_idx];
            c_idx += 1;
            let sx = px_prev + dx_vals[pt_cursor];
            let sy = py_prev + dy_vals[pt_cursor];
            pt_cursor += 1;
            out_ops.push(OP_M);
            out_coords.push((sx as f32) * inv_q);
            out_coords.push((sy as f32) * inv_q);

            let mut px = sx;
            let mut py = sy;
            let mut vx = 0i32;
            let mut vy = 0i32;
            seg_ops.clear();
            seg_ctrls.clear();
            seg_ends.clear();

            for _ in 0..oc {
                let ov = (op_bytes[op_cursor >> 2] >> ((op_cursor & 3) * 2)) & 3;
                op_cursor += 1;
                seg_ops.push(ov);
                if ov == MTX_OP_LINE || ov == MTX_OP_QUAD_IMPLIED {
                    let dx = dx_vals[pt_cursor];
                    let dy = dy_vals[pt_cursor];
                    pt_cursor += 1;
                    let nx = if second_order { px + vx } else { px } + dx;
                    let ny = if second_order { py + vy } else { py } + dy;
                    vx = nx - px;
                    vy = ny - py;
                    px = nx;
                    py = ny;
                    seg_ctrls.push((px, py));
                    seg_ends.push((0, 0));
                } else if ov == MTX_OP_QUAD {
                    let dx1 = dx_vals[pt_cursor];
                    let dy1 = dy_vals[pt_cursor];
                    pt_cursor += 1;
                    let cx = if second_order { px + vx } else { px } + dx1;
                    let cy = if second_order { py + vy } else { py } + dy1;
                    vx = cx - px;
                    vy = cy - py;
                    px = cx;
                    py = cy;

                    let dx2 = dx_vals[pt_cursor];
                    let dy2 = dy_vals[pt_cursor];
                    pt_cursor += 1;
                    let ex = if second_order { px + vx } else { px } + dx2;
                    let ey = if second_order { py + vy } else { py } + dy2;
                    vx = ex - px;
                    vy = ey - py;
                    px = ex;
                    py = ey;
                    seg_ctrls.push((cx, cy));
                    seg_ends.push((ex, ey));
                } else {
                    seg_ctrls.push((0, 0));
                    seg_ends.push((0, 0));
                }
            }

            for (k, &ov) in seg_ops.iter().enumerate() {
                if ov == MTX_OP_LINE {
                    let (ex, ey) = seg_ctrls[k];
                    out_ops.push(OP_L);
                    out_coords.push((ex as f32) * inv_q);
                    out_coords.push((ey as f32) * inv_q);
                } else if ov == MTX_OP_QUAD_IMPLIED {
                    let (cx, cy) = seg_ctrls[k];
                    let (ncx, ncy) = seg_ctrls[k + 1];
                    let ex = 0.5f32 * ((cx + ncx) as f32) * inv_q;
                    let ey = 0.5f32 * ((cy + ncy) as f32) * inv_q;
                    out_ops.push(OP_Q);
                    out_coords.push((cx as f32) * inv_q);
                    out_coords.push((cy as f32) * inv_q);
                    out_coords.push(ex);
                    out_coords.push(ey);
                } else if ov == MTX_OP_QUAD {
                    let (cx, cy) = seg_ctrls[k];
                    let (ex, ey) = seg_ends[k];
                    out_ops.push(OP_Q);
                    out_coords.push((cx as f32) * inv_q);
                    out_coords.push((cy as f32) * inv_q);
                    out_coords.push((ex as f32) * inv_q);
                    out_coords.push((ey as f32) * inv_q);
                } else {
                    out_ops.push(OP_Z);
                }
            }
            px_prev = px;
            py_prev = py;
        }
        op_starts.push(o_s);
        op_counts.push((out_ops.len() as u32) - o_s);
        coord_starts.push(c_s);
        coord_counts.push((out_coords.len() as u32) - c_s);
    }

    FlatAtomBank {
        count,
        kinds,
        winds,
        min_x,
        min_y,
        max_x,
        max_y,
        op_starts,
        op_counts,
        ops: out_ops,
        coord_starts,
        coord_counts,
        coords: out_coords,
    }
}
