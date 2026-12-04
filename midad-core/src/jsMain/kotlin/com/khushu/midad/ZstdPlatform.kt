package com.khushu.midad

internal object JsZstdRegistry {
    var decoder: ((ByteArray) -> ByteArray)? = null
    var dictDecoder: ((ByteArray, ByteArray) -> ByteArray)? = null
    var brotliDecoder: ((ByteArray) -> ByteArray)? = null
    val mst2BytesByScript = HashMap<String, ByteArray>()
}

actual fun zstdDecompressPlatform(bytes: ByteArray): ByteArray {
    val dec = JsZstdRegistry.decoder
        ?: error("Zstd decoder not registered in JS. Call MidadJsBridge.registerZstdDecoder(fn) before loading compressed v2 packs.")
    return dec(bytes)
}

actual fun zstdDecompressWithDictPlatform(bytes: ByteArray, dictBytes: ByteArray?): ByteArray {
    if (dictBytes == null || dictBytes.isEmpty()) return zstdDecompressPlatform(bytes)
    val dd = JsZstdRegistry.dictDecoder
        ?: error("Zstd dictionary decoder not registered in JS. Call MidadJsBridge.registerZstdDictDecoder(fn) before loading MIDAD4 dictionary packs.")
    return dd(bytes, dictBytes)
}

actual fun brotliDecompressPlatform(bytes: ByteArray): ByteArray {
    val bd = JsZstdRegistry.brotliDecoder
        ?: error("Brotli decoder not registered in JS. Call MidadJsBridge.registerBrotliDecoder(fn) before loading MIDAD5 packs.")
    return bd(bytes)
}

actual fun loadBundledMst2Platform(scriptCode: String): ByteArray? =
    JsZstdRegistry.mst2BytesByScript[scriptCode]
