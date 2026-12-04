package com.khushu.midad

expect fun zstdDecompressPlatform(bytes: ByteArray): ByteArray

expect fun zstdDecompressWithDictPlatform(bytes: ByteArray, dictBytes: ByteArray?): ByteArray

expect fun brotliDecompressPlatform(bytes: ByteArray): ByteArray

expect fun loadBundledMst2Platform(scriptCode: String): ByteArray?
