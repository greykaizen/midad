package com.khushu.midad

import com.github.luben.zstd.Zstd
import com.github.luben.zstd.ZstdInputStream
import java.io.ByteArrayInputStream
import java.io.File

actual fun zstdDecompressPlatform(bytes: ByteArray): ByteArray {
    val size = Zstd.getFrameContentSize(bytes)
    if (size > 0 && size <= Int.MAX_VALUE) {
        return Zstd.decompress(bytes, size.toInt())
    }
    return ZstdInputStream(ByteArrayInputStream(bytes)).use { it.readBytes() }
}

actual fun loadBundledMst2Platform(scriptCode: String): ByteArray? {
    val direct = File("packs/scripts/$scriptCode.mst2")
    if (direct.isFile) return direct.readBytes()
    val parent = File("../packs/scripts/$scriptCode.mst2")
    if (parent.isFile) return parent.readBytes()
    return null
}
