use crate::outline::FlatOutline;

/// Non-zero winding scanline rasterizer matching `verify_gates.rasterize_nonzero_winding`.
pub fn rasterize_outlines(
    outlines: &[&FlatOutline],
    scale: f64,
    width: usize,
    height: usize,
    origin_x: f64,
    origin_y_down: f64,
    quad_steps: usize,
) -> Vec<u8> {
    let mut union_mask = vec![0u8; width * height];
    if width == 0 || height == 0 {
        return union_mask;
    }
    let mut crossings: Vec<(f64, i32)> = Vec::with_capacity(64);
    for outline in outlines {
        let rings = outline.flatten_rings(scale, 0.0, 0.0, quad_steps);
        if rings.is_empty() {
            continue;
        }
        for yi in 0..height {
            let y = (yi as f64) + origin_y_down + 0.5;
            crossings.clear();
            for ring in &rings {
                if ring.len() < 2 {
                    continue;
                }
                for seg in ring.windows(2) {
                    let y0 = seg[0][1];
                    let y1 = seg[1][1];
                    let up = y0 <= y && y1 > y;
                    let dn = y1 <= y && y0 > y;
                    if !up && !dn {
                        continue;
                    }
                    let x0 = seg[0][0];
                    let x1 = seg[1][0];
                    let x_int = x0 + (y - y0) * (x1 - x0) / (y1 - y0);
                    crossings.push((x_int, if up { 1 } else { -1 }));
                }
            }
            if crossings.is_empty() {
                continue;
            }
            crossings.sort_by(|a, b| a.0.total_cmp(&b.0));
            let row_off = yi * width;
            let mut w = 0i32;
            let mut ci = 0usize;
            for xi in 0..width {
                let x = (xi as f64) + origin_x + 0.5;
                while ci < crossings.len() && crossings[ci].0 < x {
                    w += crossings[ci].1;
                    ci += 1;
                }
                if w != 0 {
                    union_mask[row_off + xi] = 1;
                }
            }
        }
    }
    union_mask
}

/// 3x3 morphological dilation/erosion pixel error matching `verify_gates._core_pixel_diff_pct`.
/// Returns `(hard_error_pixels, ref_ink_pixels, test_ink_pixels)`.
pub fn core_pixel_diff(ref_mask: &[u8], test_mask: &[u8], width: usize, height: usize) -> (usize, usize, usize) {
    if width == 0 || height == 0 || ref_mask.len() != width * height || test_mask.len() != width * height {
        return (usize::MAX, 0, 0);
    }
    let mut hard_err = 0usize;
    let mut ref_ink = 0usize;
    let mut test_ink = 0usize;
    for y in 0..height {
        let y0 = y.saturating_sub(1);
        let y1 = (y + 1).min(height - 1);
        let row = y * width;
        for x in 0..width {
            let rv = ref_mask[row + x] != 0;
            let tv = test_mask[row + x] != 0;
            if rv {
                ref_ink += 1;
            }
            if tv {
                test_ink += 1;
            }
            let x0 = x.saturating_sub(1);
            let x1 = (x + 1).min(width - 1);
            let mut any_on = false;
            let mut all_on = true;
            // On border pixels, padding with 0 in verify_gates.py means ero is false on edges
            if y == 0 || y + 1 == height || x == 0 || x + 1 == width {
                all_on = false;
            }
            for yy in y0..=y1 {
                let r = yy * width;
                for xx in x0..=x1 {
                    let v = ref_mask[r + xx] != 0;
                    any_on |= v;
                    all_on &= v;
                }
            }
            if (!any_on && tv) || (all_on && !tv) {
                hard_err += 1;
            }
        }
    }
    (hard_err, ref_ink, test_ink)
}

/// Zero-tolerance raster equivalence guard used by refit, clustering (anti-Xerox JBIG2), and subword cutting.
pub fn outlines_raster_equivalent(
    ref_outlines: &[&FlatOutline],
    test_outlines: &[&FlatOutline],
    bbox: [f64; 4],
    upem: f64,
    px_per_em: f64,
    min_canvas: usize,
    max_canvas: usize,
    max_hard_err: usize,
) -> bool {
    let bw = (bbox[2] - bbox[0]).max(1e-3);
    let bh = (bbox[3] - bbox[1]).max(1e-3);
    let base_scale = px_per_em / upem.max(1.0);
    let max_dim_px = (bw.max(bh) * base_scale).ceil();
    let mut scale = base_scale;
    if max_dim_px < (min_canvas as f64) {
        scale = (min_canvas as f64) / bw.max(bh);
    } else if max_dim_px > (max_canvas as f64) {
        scale = (max_canvas as f64) / bw.max(bh);
    }
    let w = ((bw * scale).ceil() as usize + 4).clamp(6, max_canvas + 8);
    let h = ((bh * scale).ceil() as usize + 4).clamp(6, max_canvas + 8);
    let ox = bbox[0] * scale - 2.0;
    let oy = bbox[1] * scale - 2.0;
    let rm = rasterize_outlines(ref_outlines, scale, w, h, ox, oy, 12);
    let tm = rasterize_outlines(test_outlines, scale, w, h, ox, oy, 12);
    let (hard_err, ref_ink, test_ink) = core_pixel_diff(&rm, &tm, w, h);
    if hard_err > max_hard_err {
        return false;
    }
    if ref_ink == 0 && test_ink == 0 {
        return true;
    }
    let rel_area_diff = ((ref_ink as f64) - (test_ink as f64)).abs() / (ref_ink.max(1) as f64);
    rel_area_diff <= 0.018
}
