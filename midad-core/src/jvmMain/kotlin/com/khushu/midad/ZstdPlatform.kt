package com.khushu.midad

import com.github.luben.zstd.Zstd
import com.github.luben.zstd.ZstdInputStream
import java.io.ByteArrayInputStream

actual fun zstdDecompressPlatform(bytes: ByteArray): ByteArray {
    val size = Zstd.getFrameContentSize(bytes)
    if (size > 0 && size <= Int.MAX_VALUE) {
        return Zstd.decompress(bytes, size.toInt())
    }
    return ZstdInputStream(ByteArrayInputStream(bytes)).use { it.readBytes() }
}
