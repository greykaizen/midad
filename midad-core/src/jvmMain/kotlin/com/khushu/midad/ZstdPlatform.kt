package com.khushu.midad

import com.github.luben.zstd.Zstd
import com.github.luben.zstd.ZstdInputStream
import org.brotli.dec.BrotliInputStream
import java.io.ByteArrayInputStream
import java.io.File

actual fun zstdDecompressPlatform(bytes: ByteArray): ByteArray {
    val size = Zstd.getFrameContentSize(bytes)
    if (size > 0 && size <= Int.MAX_VALUE) {
        return Zstd.decompress(bytes, size.toInt())
    }
    return ZstdInputStream(ByteArrayInputStream(bytes)).use { it.readBytes() }
}

actual fun zstdDecompressWithDictPlatform(bytes: ByteArray, dictBytes: ByteArray?): ByteArray {
    if (dictBytes == null || dictBytes.isEmpty()) return zstdDecompressPlatform(bytes)
    val size = Zstd.getFrameContentSize(bytes)
    if (size > 0 && size <= Int.MAX_VALUE) {
        val dst = ByteArray(size.toInt())
        val n = Zstd.decompressUsingDict(dst, 0, bytes, 0, bytes.size, dictBytes)
        return if (n == dst.size.toLong()) dst else dst.copyOf(n.toInt())
    }
    return ZstdInputStream(ByteArrayInputStream(bytes)).apply { setDict(dictBytes) }.use { it.readBytes() }
}

actual fun brotliDecompressPlatform(bytes: ByteArray): ByteArray {
    return BrotliInputStream(ByteArrayInputStream(bytes)).use { it.readBytes() }
}

actual fun loadBundledMst2Platform(scriptCode: String): ByteArray? {
    val direct = File("packs/scripts/$scriptCode.mst2")
    if (direct.isFile) return direct.readBytes()
    val parent = File("../packs/scripts/$scriptCode.mst2")
    if (parent.isFile) return parent.readBytes()
    return null
}
