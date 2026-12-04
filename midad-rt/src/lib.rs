//! MIDAD Runtime (`midad_rt`) — shared WASM32 + Native C-ABI decoder & Int16 SLG2 GPU packer.

pub mod mblk5;
pub mod mtx5;
pub mod reader;
pub mod slug16;

use std::alloc::{alloc, dealloc, Layout};
use std::cell::RefCell;

use mblk5::{brotli_decompress, decode_mag5_atoms_only, decode_mblk5};
use slug16::{build_slug16_from_bank, SlugPacked16};

struct RtScratch {
    bytes: Vec<u8>,
    slug: SlugPacked16,
    last_mblk_unpacked: Option<mblk5::DecodedMblk5>,
}

impl Default for RtScratch {
    fn default() -> Self {
        Self {
            bytes: Vec::new(),
            slug: SlugPacked16::default(),
            last_mblk_unpacked: None,
        }
    }
}

thread_local! {
    static SCRATCH: RefCell<RtScratch> = RefCell::new(RtScratch::default());
}

#[no_mangle]
pub extern "C" fn rt_alloc(len: usize) -> *mut u8 {
    if len == 0 {
        return std::ptr::null_mut();
    }
    let layout = Layout::from_size_align(len, 8).unwrap();
    unsafe { alloc(layout) }
}

#[no_mangle]
pub extern "C" fn rt_free(ptr: *mut u8, len: usize) {
    if ptr.is_null() || len == 0 {
        return;
    }
    let layout = Layout::from_size_align(len, 8).unwrap();
    unsafe { dealloc(ptr, layout) }
}

/// Decompress Brotli bytes into scratch buffer; returns unpacked byte length (or 0 on error).
#[no_mangle]
pub extern "C" fn rt_brotli_decompress(ptr: *const u8, len: usize) -> usize {
    let slice = unsafe { std::slice::from_raw_parts(ptr, len) };
    match brotli_decompress(slice) {
        Ok(v) => {
            let n = v.len();
            SCRATCH.with(|s| {
                s.borrow_mut().bytes = v;
            });
            n
        }
        Err(_) => 0,
    }
}

#[no_mangle]
pub extern "C" fn rt_bytes_ptr() -> *const u8 {
    SCRATCH.with(|s| s.borrow().bytes.as_ptr())
}

#[no_mangle]
pub extern "C" fn rt_bytes_len() -> usize {
    SCRATCH.with(|s| s.borrow().bytes.len())
}

/// Open an MBLK5 container, decode local FlatAtomBank, and pack SLG2 Int16 GPU buffers in linear memory.
/// Returns number of pages inside the block (or 0 on error).
#[no_mangle]
pub extern "C" fn rt_mblk5_open(ptr: *const u8, len: usize, build_slug: u32) -> usize {
    let slice = unsafe { std::slice::from_raw_parts(ptr, len) };
    match decode_mblk5(slice) {
        Ok(blk) => {
            let pc = blk.pages.len();
            let slug = if build_slug != 0 && blk.local_bank.count > 0 {
                build_slug16_from_bank(&blk.local_bank, 8, 8)
            } else {
                SlugPacked16::default()
            };
            SCRATCH.with(|s| {
                let mut st = s.borrow_mut();
                st.slug = slug;
                st.last_mblk_unpacked = Some(blk);
            });
            pc
        }
        Err(_) => 0,
    }
}

/// Unpack a MAG5 file (e.g. `core_masters_v5.midad`) directly to SLG2 Int16 buffers in linear memory.
#[no_mangle]
pub extern "C" fn rt_mag5_slug(ptr: *const u8, len: usize) -> usize {
    let slice = unsafe { std::slice::from_raw_parts(ptr, len) };
    match decode_mag5_atoms_only(slice) {
        Ok(bank) => {
            let ac = bank.count;
            let slug = build_slug16_from_bank(&bank, 8, 8);
            SCRATCH.with(|s| {
                s.borrow_mut().slug = slug;
            });
            ac
        }
        Err(_) => 0,
    }
}

#[no_mangle]
pub extern "C" fn rt_slug_atom_count() -> usize {
    SCRATCH.with(|s| s.borrow().slug.atom_count)
}
#[no_mangle]
pub extern "C" fn rt_slug_curve_count() -> usize {
    SCRATCH.with(|s| s.borrow().slug.curve_count)
}
#[no_mangle]
pub extern "C" fn rt_slug_curves_u32_ptr() -> *const u32 {
    SCRATCH.with(|s| s.borrow().slug.curves_rgba32ui.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_curves_u32_len() -> usize {
    SCRATCH.with(|s| s.borrow().slug.curves_rgba32ui.len())
}
#[no_mangle]
pub extern "C" fn rt_slug_curve_floats_ptr() -> *const f32 {
    SCRATCH.with(|s| s.borrow().slug.curve_floats.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_curve_floats_len() -> usize {
    SCRATCH.with(|s| s.borrow().slug.curve_floats.len())
}
#[no_mangle]
pub extern "C" fn rt_slug_headers_ptr() -> *const u32 {
    SCRATCH.with(|s| s.borrow().slug.band_headers.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_headers_len() -> usize {
    SCRATCH.with(|s| s.borrow().slug.band_headers.len())
}
#[no_mangle]
pub extern "C" fn rt_slug_refs_ptr() -> *const u32 {
    SCRATCH.with(|s| s.borrow().slug.band_refs.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_refs_len() -> usize {
    SCRATCH.with(|s| s.borrow().slug.band_refs.len())
}
#[no_mangle]
pub extern "C" fn rt_slug_widths_ptr() -> *const f32 {
    SCRATCH.with(|s| s.borrow().slug.atom_widths.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_heights_ptr() -> *const f32 {
    SCRATCH.with(|s| s.borrow().slug.atom_heights.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_h_starts_ptr() -> *const u32 {
    SCRATCH.with(|s| s.borrow().slug.atom_h_starts.as_ptr())
}
#[no_mangle]
pub extern "C" fn rt_slug_v_starts_ptr() -> *const u32 {
    SCRATCH.with(|s| s.borrow().slug.atom_v_starts.as_ptr())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mtx5::{FlatAtomBank, OP_L, OP_M, OP_Q, OP_Z};

    #[test]
    fn slug16_packs_sorted_bands_and_quantizes_cleanly() {
        let bank = FlatAtomBank {
            count: 1,
            kinds: vec![0],
            winds: vec![0],
            min_x: vec![0.0],
            min_y: vec![0.0],
            max_x: vec![100.0],
            max_y: vec![100.0],
            op_starts: vec![0],
            op_counts: vec![5],
            ops: vec![OP_M, OP_L, OP_Q, OP_L, OP_Z],
            coord_starts: vec![0],
            coord_counts: vec![10],
            coords: vec![10.0, 10.0, 90.0, 10.0, 95.0, 50.0, 90.0, 90.0, 10.0, 90.0],
        };
        let packed = build_slug16_from_bank(&bank, 8, 8);
        assert_eq!(packed.atom_count, 1);
        assert_eq!(packed.curve_count, 4);
        assert_eq!(packed.curves_rgba32ui.len(), 16);
        assert_eq!(packed.band_headers.len(), 32);
        // Verify unpacking curve 0 p0=(10, 10) within 0.01 UPM quantization accuracy
        let c0 = packed.curves_rgba32ui[0];
        let x0_u16 = (c0 & 0xFFFF) as f32 / 65535.0;
        let x0_rec = x0_u16 * 104.0 - 2.0;
        assert!((x0_rec - 10.0).abs() < 0.01, "x0_rec={x0_rec}");
    }

    #[test]
    fn brotli_roundtrip_and_mblk5_header_validation() {
        assert!(decode_mblk5(b"BAD!").is_err());
        // Minimal valid Brotli stream for "hi" (RFC 7932)
        let br_hi = [0x8b, 0x00, 0x80, 0x68, 0x69, 0x03];
        assert_eq!(brotli_decompress(&br_hi).unwrap(), b"hi");
    }
}
