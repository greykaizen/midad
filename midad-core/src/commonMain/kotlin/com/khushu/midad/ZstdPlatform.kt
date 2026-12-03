package com.khushu.midad

expect fun zstdDecompressPlatform(bytes: ByteArray): ByteArray

expect fun loadBundledMst2Platform(scriptCode: String): ByteArray?
