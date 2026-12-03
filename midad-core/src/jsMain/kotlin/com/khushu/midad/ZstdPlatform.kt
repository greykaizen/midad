package com.khushu.midad

internal object JsZstdRegistry {
    var decoder: ((ByteArray) -> ByteArray)? = null
}

actual fun zstdDecompressPlatform(bytes: ByteArray): ByteArray {
    val dec = JsZstdRegistry.decoder
        ?: error("Zstd decoder not registered in JS. Call MidadJsBridge.registerZstdDecoder(fn) before loading compressed v2 packs.")
    return dec(bytes)
}
