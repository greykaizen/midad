package com.khushu.midad

internal object JsZstdRegistry {
    var decoder: ((ByteArray) -> ByteArray)? = null
    val mst2BytesByScript = HashMap<String, ByteArray>()
}

actual fun zstdDecompressPlatform(bytes: ByteArray): ByteArray {
    val dec = JsZstdRegistry.decoder
        ?: error("Zstd decoder not registered in JS. Call MidadJsBridge.registerZstdDecoder(fn) before loading compressed v2 packs.")
    return dec(bytes)
}

actual fun loadBundledMst2Platform(scriptCode: String): ByteArray? =
    JsZstdRegistry.mst2BytesByScript[scriptCode]
