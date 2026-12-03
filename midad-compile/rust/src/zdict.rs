use std::io::Cursor;

pub fn train_zstd_dict_native(samples: &[Vec<u8>], max_dict_bytes: usize) -> Result<Vec<u8>, String> {
    if samples.is_empty() {
        return Err("No training samples provided".to_string());
    }
    let refs: Vec<&[u8]> = samples.iter().map(|s| s.as_slice()).collect();
    zstd::dict::from_samples(&refs, max_dict_bytes.max(1024))
        .map_err(|e| format!("zstd dict training failed: {e}"))
}

pub fn compress_with_dict_native(data: &[u8], dict: &[u8], level: i32) -> Result<Vec<u8>, String> {
    let mut comp = zstd::bulk::Compressor::with_dictionary(level, dict)
        .map_err(|e| format!("zstd compressor init failed: {e}"))?;
    // Allocate ample output headroom
    let bound = zstd::zstd_safe::compress_bound(data.len()) + 64;
    comp.compress(data)
        .or_else(|_| {
            let mut out = Vec::with_capacity(bound);
            let mut enc = zstd::stream::Encoder::with_dictionary(&mut out, level, dict)
                .map_err(|e| format!("zstd stream encoder failed: {e}"))?;
            std::io::copy(&mut Cursor::new(data), &mut enc)
                .map_err(|e| format!("zstd write failed: {e}"))?;
            enc.finish().map_err(|e| format!("zstd finish failed: {e}"))?;
            Ok::<Vec<u8>, String>(out)
        })
}

pub fn decompress_with_dict_native(data: &[u8], dict: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    let mut dec = zstd::stream::Decoder::with_dictionary(Cursor::new(data), dict)
        .map_err(|e| format!("zstd decoder init failed: {e}"))?;
    std::io::copy(&mut dec, &mut out).map_err(|e| format!("zstd decode failed: {e}"))?;
    Ok(out)
}
