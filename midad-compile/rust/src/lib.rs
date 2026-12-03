pub mod cluster;
pub mod outline;
pub mod raster;
pub mod refit;
pub mod subword;
pub mod zdict;

use pyo3::prelude::*;
use pyo3::types::PyBytes;
use rayon::prelude::*;

use crate::cluster::cluster_atoms_native;
use crate::outline::FlatOutline;
use crate::raster::{core_pixel_diff, rasterize_outlines};
use crate::refit::refit_batch_parallel;
use crate::subword::try_split_subword_atom;
use crate::zdict::{compress_with_dict_native, decompress_with_dict_native, train_zstd_dict_native};

/// Refit a batch of outlines `[ops_bytes, coords_f64_vec]` in parallel via Rayon + 192px/em guard.
#[pyfunction]
fn fast_refit_batch(
    py: Python<'_>,
    atoms: Vec<(Vec<u8>, Vec<f64>)>,
    err_tol: f64,
    upem: f64,
    quant: f64,
) -> PyResult<Vec<(Vec<u8>, Vec<f64>)>> {
    let inputs: Vec<FlatOutline> = atoms
        .into_iter()
        .map(|(ops, coords)| FlatOutline::new(ops, coords))
        .collect();
    let fitted = py.allow_threads(|| refit_batch_parallel(&inputs, err_tol, upem, quant));
    Ok(fitted.into_iter().map(|o| (o.ops, o.coords)).collect())
}

/// Cluster pre-decomposed atoms using unlimited-scan LSH density buckets + 192 px/em anti-Xerox JBIG2 parity.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn cluster_atoms_batch(
    py: Python<'_>,
    kinds: Vec<u8>,
    windings: Vec<u8>,
    ws: Vec<f64>,
    hs: Vec<f64>,
    ops_list: Vec<Vec<u8>>,
    coords_list: Vec<Vec<f64>>,
    upem: f64,
    quant: f64,
    tol_upm: f64,
    max_scale_base: f64,
    max_scale_mark: f64,
    max_bucket_scan: usize,
) -> PyResult<(
    Vec<u8>,
    Vec<u8>,
    Vec<f64>,
    Vec<f64>,
    Vec<Vec<u8>>,
    Vec<Vec<f64>>,
    Vec<(usize, u16, u16)>,
    usize,
    usize,
    usize,
)> {
    let n = kinds.len();
    let mut inputs = Vec::with_capacity(n);
    for (((((k, wnd), w), h), ops), coords) in kinds
        .into_iter()
        .zip(windings)
        .zip(ws)
        .zip(hs)
        .zip(ops_list)
        .zip(coords_list)
    {
        inputs.push((k, wnd, w, h, FlatOutline::new(ops, coords)));
    }
    let out = py.allow_threads(|| {
        cluster_atoms_native(
            inputs,
            upem,
            quant,
            tol_upm,
            max_scale_base,
            max_scale_mark,
            max_bucket_scan,
        )
    });
    let mut m_kinds = Vec::with_capacity(out.masters.len());
    let mut m_windings = Vec::with_capacity(out.masters.len());
    let mut m_ws = Vec::with_capacity(out.masters.len());
    let mut m_hs = Vec::with_capacity(out.masters.len());
    let mut m_ops = Vec::with_capacity(out.masters.len());
    let mut m_coords = Vec::with_capacity(out.masters.len());
    for m in out.masters {
        m_kinds.push(m.kind);
        m_windings.push(m.winding_meta);
        m_ws.push(m.w);
        m_hs.push(m.h);
        m_ops.push(m.outline.ops);
        m_coords.push(m.outline.coords);
    }
    Ok((
        m_kinds,
        m_windings,
        m_ws,
        m_hs,
        m_ops,
        m_coords,
        out.assignments,
        out.exact_hits,
        out.approx_hits,
        out.jbig2_rejects,
    ))
}

/// Try clean vertical baseline-neck splitting across complex `BASE` atoms (`kind == 0`).
/// Returns `None` per index if not safely split at 192 px/em parity, or `Some(vec of (dx, dy, w, h, ops, coords))`.
#[pyfunction]
fn try_split_subwords_batch(
    py: Python<'_>,
    atoms: Vec<(Vec<u8>, Vec<f64>)>,
    upem: f64,
    quant: f64,
) -> PyResult<Vec<Option<Vec<(f64, f64, f64, f64, Vec<u8>, Vec<f64>)>>>> {
    let inputs: Vec<FlatOutline> = atoms
        .into_iter()
        .map(|(ops, coords)| FlatOutline::new(ops, coords))
        .collect();
    let res = py.allow_threads(|| {
        inputs
            .par_iter()
            .map(|o| {
                try_split_subword_atom(o, upem, quant).map(|pieces| {
                    pieces
                        .into_iter()
                        .map(|p| (p.dx, p.dy, p.w, p.h, p.outline.ops, p.outline.coords))
                        .collect()
                })
            })
            .collect()
    });
    Ok(res)
}

/// Fast batch Gate G10 parity check: each item is `(ref_outlines, test_outlines, bbox, upem)`.
/// Returns `(hard_err_pixels, total_pixels, euler_match)` per item.
#[pyfunction]
fn verify_raster_xor_batch(
    py: Python<'_>,
    items: Vec<(
        Vec<(Vec<u8>, Vec<f64>)>,
        Vec<(Vec<u8>, Vec<f64>)>,
        [f64; 4],
        f64,
    )>,
    px_per_em: f64,
) -> PyResult<Vec<(usize, usize, bool)>> {
    let res = py.allow_threads(|| {
        items
            .par_iter()
            .map(|(ref_list, test_list, bb, upem)| {
                let ref_o: Vec<FlatOutline> = ref_list
                    .iter()
                    .map(|(op, c)| FlatOutline::new(op.clone(), c.clone()))
                    .collect();
                let test_o: Vec<FlatOutline> = test_list
                    .iter()
                    .map(|(op, c)| FlatOutline::new(op.clone(), c.clone()))
                    .collect();
                let ref_refs: Vec<&FlatOutline> = ref_o.iter().collect();
                let test_refs: Vec<&FlatOutline> = test_o.iter().collect();
                let bw = (bb[2] - bb[0]).max(1e-3);
                let bh = (bb[3] - bb[1]).max(1e-3);
                let scale = px_per_em / upem.max(1.0);
                let w = ((bw * scale).ceil() as usize + 4).clamp(6, 512);
                let h = ((bh * scale).ceil() as usize + 4).clamp(6, 512);
                let ox = bb[0] * scale - 2.0;
                let oy = bb[1] * scale - 2.0;
                let rm = rasterize_outlines(&ref_refs, scale, w, h, ox, oy, 14);
                let tm = rasterize_outlines(&test_refs, scale, w, h, ox, oy, 14);
                let (hard_err, _ri, _ti) = core_pixel_diff(&rm, &tm, w, h);
                let r_top: Vec<(usize, usize)> = ref_o
                    .iter()
                    .map(|o| {
                        let (a, b, _) = o.contour_topology_upem(*upem);
                        (a, b)
                    })
                    .collect();
                let t_top: Vec<(usize, usize)> = test_o
                    .iter()
                    .map(|o| {
                        let (a, b, _) = o.contour_topology_upem(*upem);
                        (a, b)
                    })
                    .collect();
                let r_sum = (
                    r_top.iter().map(|x| x.0).sum::<usize>(),
                    r_top.iter().map(|x| x.1).sum::<usize>(),
                );
                let t_sum = (
                    t_top.iter().map(|x| x.0).sum::<usize>(),
                    t_top.iter().map(|x| x.1).sum::<usize>(),
                );
                (hard_err, w * h, r_sum == t_sum)
            })
            .collect()
    });
    Ok(res)
}

#[pyfunction]
fn train_zstd_dict<'py>(
    py: Python<'py>,
    samples: Vec<Vec<u8>>,
    max_dict_bytes: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    let dict = py
        .allow_threads(|| train_zstd_dict_native(&samples, max_dict_bytes))
        .map_err(pyo3::exceptions::PyRuntimeError::new_err)?;
    Ok(PyBytes::new(py, &dict))
}

#[pyfunction]
fn zstd_compress_with_dict<'py>(
    py: Python<'py>,
    data: Vec<u8>,
    dict: Vec<u8>,
    level: i32,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = py
        .allow_threads(|| compress_with_dict_native(&data, &dict, level))
        .map_err(pyo3::exceptions::PyRuntimeError::new_err)?;
    Ok(PyBytes::new(py, &out))
}

#[pyfunction]
fn zstd_decompress_with_dict<'py>(
    py: Python<'py>,
    data: Vec<u8>,
    dict: Vec<u8>,
) -> PyResult<Bound<'py, PyBytes>> {
    let out = py
        .allow_threads(|| decompress_with_dict_native(&data, &dict))
        .map_err(pyo3::exceptions::PyRuntimeError::new_err)?;
    Ok(PyBytes::new(py, &out))
}

#[pymodule]
fn midad_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(fast_refit_batch, m)?)?;
    m.add_function(wrap_pyfunction!(cluster_atoms_batch, m)?)?;
    m.add_function(wrap_pyfunction!(try_split_subwords_batch, m)?)?;
    m.add_function(wrap_pyfunction!(verify_raster_xor_batch, m)?)?;
    m.add_function(wrap_pyfunction!(train_zstd_dict, m)?)?;
    m.add_function(wrap_pyfunction!(zstd_compress_with_dict, m)?)?;
    m.add_function(wrap_pyfunction!(zstd_decompress_with_dict, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::outline::{OP_M, OP_L, OP_Q, OP_Z};

    fn make_rect_outline(x0: f64, y0: f64, x1: f64, y1: f64) -> FlatOutline {
        FlatOutline::new(
            vec![OP_M, OP_L, OP_L, OP_L, OP_Z],
            vec![x0, y0, x1, y0, x1, y1, x0, y1],
        )
    }

    #[test]
    fn test_anti_xerox_jbig2_rejects_baa_vs_taa_dot_swap() {
        // Two single dots spaced horizontally vs shifted vertically -> distinct density & XOR
        // Make two glyphs with DIFFERENT hole counts or single vs double dots
        let single_dot = FlatOutline::new(
            vec![OP_M, OP_Q, OP_Q, OP_Q, OP_Q, OP_Z],
            vec![
                20.0, 0.0, 40.0, 0.0, 40.0, 20.0, 40.0, 40.0, 20.0, 40.0, 0.0, 40.0, 0.0, 20.0,
                0.0, 0.0, 20.0, 0.0,
            ],
        );
        // Almost square outline with a small center notch (same outerbbox 40x40, different silhouette!)
        let notched = FlatOutline::new(
            vec![OP_M, OP_L, OP_L, OP_L, OP_L, OP_L, OP_Z],
            vec![0.0, 0.0, 40.0, 0.0, 40.0, 40.0, 20.0, 14.0, 0.0, 40.0, 0.0, 0.0],
        );
        let out = cluster_atoms_native(
            vec![
                (1, 0x10, 40.0, 40.0, single_dot),
                (1, 0x10, 40.0, 40.0, notched),
            ],
            1000.0,
            4.0,
            0.24,
            0.16,
            0.35,
            64,
        );
        assert_eq!(out.masters.len(), 2, "Must NEVER merge distinct shapes");
    }

    #[test]
    fn test_identical_dot_merges_with_stretch() {
        let dot1 = make_rect_outline(0.0, 0.0, 30.0, 30.0);
        let dot2 = make_rect_outline(0.0, 0.0, 36.0, 27.0); // 20% wide, -10% tall
        let out = cluster_atoms_native(
            vec![
                (1, 0x10, 30.0, 30.0, dot1),
                (1, 0x10, 36.0, 27.0, dot2),
            ],
            1000.0,
            4.0,
            0.24,
            0.16,
            0.35,
            64,
        );
        assert_eq!(out.masters.len(), 1);
        assert_eq!(out.approx_hits, 1);
        assert_eq!(out.assignments[1].1, 1200);
        assert_eq!(out.assignments[1].2, 900);
    }

    #[test]
    fn test_subword_split_neck_preserves_pixel_parity() {
        // Two vertical stems [0..160]x[0..300] and [440..600]x[0..300] connected by a thin baseline [160..440]x[130..170]
        let outline = FlatOutline::new(
            vec![
                OP_M, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L,
                OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L, OP_L,
                OP_L, OP_Z,
            ],
            vec![
                0.0, 0.0, 160.0, 0.0, 160.0, 130.0, 200.0, 130.0, 250.0, 130.0, 300.0, 130.0,
                350.0, 130.0, 400.0, 130.0, 440.0, 130.0, 440.0, 0.0, 600.0, 0.0, 600.0, 100.0,
                600.0, 200.0, 600.0, 300.0, 440.0, 300.0, 440.0, 170.0, 400.0, 170.0, 350.0, 170.0,
                300.0, 170.0, 250.0, 170.0, 200.0, 170.0, 160.0, 170.0, 160.0, 300.0, 0.0, 300.0,
                0.0, 220.0, 0.0, 160.0, 0.0, 100.0, 0.0, 50.0, 0.0, 0.0,
            ],
        );
        let pieces = try_split_subword_atom(&outline, 1000.0, 4.0);
        assert!(pieces.is_some(), "Expected valid baseline neck cut");
        assert_eq!(pieces.unwrap().len(), 2);
    }

    #[test]
    fn test_zstd_dict_roundtrip() {
        let samples: Vec<Vec<u8>> = (0..24)
            .map(|i| format!("MIDAD4_ATOM_HEADER_SAMPLE_DATA_PACK_{i:04}_PATTERN_REPEAT").into_bytes())
            .collect();
        let dict = train_zstd_dict_native(&samples, 1024).unwrap();
        let payload = b"MIDAD4_ATOM_HEADER_SAMPLE_DATA_PACK_0099_PATTERN_REPEAT";
        let comp = compress_with_dict_native(payload, &dict, 12).unwrap();
        let dec = decompress_with_dict_native(&comp, &dict).unwrap();
        assert_eq!(dec.as_slice(), payload);
    }
}
