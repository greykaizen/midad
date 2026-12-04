//! Brotli + MBLK5/MAG5 block & atom decoder.

use std::io::Read;

use crate::mtx5::{decode_mtx5_into_bank, FlatAtomBank};
use crate::reader::Cursor;

pub fn brotli_decompress(input: &[u8]) -> Result<Vec<u8>, String> {
    let mut reader = brotli_decompressor::Decompressor::new(input, 4096);
    let mut out = Vec::with_capacity(input.len() * 3);
    reader
        .read_to_end(&mut out)
        .map_err(|e| format!("brotli decompress error: {e}"))?;
    Ok(out)
}

pub struct DecodedPageSlice {
    pub page_no: u16,
    pub map_bytes: Vec<u8>,
    pub mag_bytes: Vec<u8>,
    pub qvl_bytes: Vec<u8>,
}

pub struct DecodedMblk5 {
    pub block_idx: u16,
    pub edition_class: u8,
    pub atom_quant: u16,
    pub local_bank: FlatAtomBank,
    pub class_b_glyph_mag: Vec<u8>,
    pub class_b_mar: Vec<u8>,
    pub class_b_spans: Vec<u8>,
    pub pages: Vec<DecodedPageSlice>,
}

fn read_bbox_columns(c: &mut Cursor<'_>, count: usize, inv_q: f32) -> [Vec<f32>; 4] {
    let mut out = [
        Vec::with_capacity(count),
        Vec::with_capacity(count),
        Vec::with_capacity(count),
        Vec::with_capacity(count),
    ];
    for vec in &mut out {
        for _ in 0..count {
            vec.push((c.zigzag() as f32) * inv_q);
        }
    }
    out
}

pub fn decode_mag5_atoms_only(bytes: &[u8]) -> Result<FlatAtomBank, String> {
    let mut r = Cursor::new(bytes);
    if r.magic4() != b"MAG5" {
        return Err("Expected MAG5 magic".to_string());
    }
    let ver = r.u16();
    if ver != 5 {
        return Err(format!("Unsupported MAG5 version {ver}"));
    }
    let flags = r.u16();
    let quant = r.u16() as i32;
    let is_comp = (flags & 2) != 0;
    let raw_storage;
    let mut c = if is_comp {
        let raw_len = r.u32() as usize;
        raw_storage = brotli_decompress(&r.data[r.pos..])?;
        if raw_storage.len() != raw_len {
            return Err("MAG5 raw length mismatch".to_string());
        }
        Cursor::new(&raw_storage)
    } else {
        r
    };

    let _upem = c.f32();
    let _asc = c.f32();
    let _desc = c.f32();
    let atom_cnt = c.u32() as usize;
    let _glyph_cnt = c.u32();
    let _cut_cnt = c.u32();
    if atom_cnt == 0 {
        return Ok(FlatAtomBank {
            count: 0,
            kinds: Vec::new(),
            winds: Vec::new(),
            min_x: Vec::new(),
            min_y: Vec::new(),
            max_x: Vec::new(),
            max_y: Vec::new(),
            op_starts: Vec::new(),
            op_counts: Vec::new(),
            ops: Vec::new(),
            coord_starts: Vec::new(),
            coord_counts: Vec::new(),
            coords: Vec::new(),
        });
    }
    let kinds = c.slice(atom_cnt).to_vec();
    let winds = c.slice(atom_cnt).to_vec();
    let [min_x, min_y, max_x, max_y] = read_bbox_columns(&mut c, atom_cnt, 1.0f32 / (quant as f32));
    Ok(decode_mtx5_into_bank(
        &mut c, atom_cnt, quant, kinds, winds, min_x, min_y, max_x, max_y,
    ))
}

pub fn decode_mblk5(bytes: &[u8]) -> Result<DecodedMblk5, String> {
    let mut r = Cursor::new(bytes);
    if r.magic4() != b"MBLK" {
        return Err("Expected MBLK magic".to_string());
    }
    let ver = r.u16();
    if ver != 5 {
        return Err(format!("Unsupported MBLK version {ver}"));
    }
    let flags = r.u8();
    let raw_len = r.u32() as usize;
    let raw_storage;
    let mut c = if (flags & 1) != 0 {
        raw_storage = brotli_decompress(&r.data[r.pos..])?;
        if raw_storage.len() != raw_len {
            return Err("MBLK5 raw length mismatch".to_string());
        }
        Cursor::new(&raw_storage)
    } else {
        r
    };

    let block_idx = c.u16();
    let edition_class = c.u8();
    let atom_quant = c.u16();
    let inv_q = 1.0f32 / (atom_quant as f32);
    let local_cnt = c.u32() as usize;
    let mut local_bank = if local_cnt > 0 {
        let kinds = c.slice(local_cnt).to_vec();
        let winds = c.slice(local_cnt).to_vec();
        let [min_x, min_y, max_x, max_y] = read_bbox_columns(&mut c, local_cnt, inv_q);
        decode_mtx5_into_bank(
            &mut c,
            local_cnt,
            atom_quant as i32,
            kinds,
            winds,
            min_x,
            min_y,
            max_x,
            max_y,
        )
    } else {
        FlatAtomBank {
            count: 0,
            kinds: Vec::new(),
            winds: Vec::new(),
            min_x: Vec::new(),
            min_y: Vec::new(),
            max_x: Vec::new(),
            max_y: Vec::new(),
            op_starts: Vec::new(),
            op_counts: Vec::new(),
            ops: Vec::new(),
            coord_starts: Vec::new(),
            coord_counts: Vec::new(),
            coords: Vec::new(),
        }
    };

    let gm_len = c.u32() as usize;
    let class_b_glyph_mag = c.slice(gm_len).to_vec();
    if !class_b_glyph_mag.is_empty() && local_bank.count == 0 {
        if let Ok(parsed) = decode_mag5_atoms_only(&class_b_glyph_mag) {
            local_bank = parsed;
        }
    }
    let mar_len = c.u32() as usize;
    let class_b_mar = c.slice(mar_len).to_vec();
    let sp_len = c.u32() as usize;
    let class_b_spans = c.slice(sp_len).to_vec();

    let p_cnt = c.u16() as usize;
    let mut pnos = Vec::with_capacity(p_cnt);
    for _ in 0..p_cnt {
        pnos.push(c.u16());
    }
    let mut lens = Vec::with_capacity(p_cnt);
    for _ in 0..p_cnt {
        lens.push((c.u32() as usize, c.u32() as usize, c.u32() as usize));
    }
    let mut pages = Vec::with_capacity(p_cnt);
    for i in 0..p_cnt {
        let (ml, gl, ql) = lens[i];
        let mp = c.slice(ml).to_vec();
        let mg = c.slice(gl).to_vec();
        let qv = c.slice(ql).to_vec();
        pages.push(DecodedPageSlice {
            page_no: pnos[i],
            map_bytes: mp,
            mag_bytes: mg,
            qvl_bytes: qv,
        });
    }

    Ok(DecodedMblk5 {
        block_idx,
        edition_class,
        atom_quant,
        local_bank,
        class_b_glyph_mag,
        class_b_mar,
        class_b_spans,
        pages,
    })
}
