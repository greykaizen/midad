package com.khushu.midad

/**
 * Zero-GC Flat Structure-of-Arrays (SoA) atom bank storing MIDAD outlines cleanly in contiguous
 * primitive arrays without per-atom JVM/JS heap objects.
 */
class MidadAtomBank(
    val count: Int,
    val kinds: ByteArray,
    val windingMetas: ByteArray,
    val minX: FloatArray,
    val minY: FloatArray,
    val maxX: FloatArray,
    val maxY: FloatArray,
    val opStarts: IntArray,
    val opCounts: IntArray,
    val ops: ByteArray,
    val coordStarts: IntArray,
    val coordCounts: IntArray,
    val coords: FloatArray,
) {
    fun kindCode(atomIdx: Int): Int =
        if (atomIdx in 0 until count) kinds[atomIdx].toInt() and 0xFF else 0

    fun kind(atomIdx: Int): MidadAtomKind = MidadAtomKind.fromCode(kindCode(atomIdx))

    fun width(atomIdx: Int): Float =
        if (atomIdx in 0 until count) maxX[atomIdx] - minX[atomIdx] else 0f

    fun height(atomIdx: Int): Float =
        if (atomIdx in 0 until count) maxY[atomIdx] - minY[atomIdx] else 0f

    fun pathFor(atomIdx: Int): MidadPathData {
        if (atomIdx !in 0 until count) {
            return MidadPathData(ByteArray(0), FloatArray(0), 0f, 0f, 0f, 0f)
        }
        val os = opStarts[atomIdx]
        val oc = opCounts[atomIdx]
        val cs = coordStarts[atomIdx]
        val cc = coordCounts[atomIdx]
        return MidadPathData(
            ops = ops.copyOfRange(os, os + oc),
            coords = coords.copyOfRange(cs, cs + cc),
            minX = minX[atomIdx],
            minY = minY[atomIdx],
            maxX = maxX[atomIdx],
            maxY = maxY[atomIdx],
        )
    }

    fun atomFor(atomIdx: Int): MidadAtom? {
        if (atomIdx !in 0 until count) return null
        return MidadAtom(kind(atomIdx), windingMetas[atomIdx].toInt() and 0xFF, pathFor(atomIdx))
    }

    fun toAtomList(): List<MidadAtom> =
        ArrayList<MidadAtom>(count).apply {
            for (i in 0 until count) add(MidadAtom(kind(i), windingMetas[i].toInt() and 0xFF, pathFor(i)))
        }

    companion object {
        val EMPTY = MidadAtomBank(
            0, ByteArray(0), ByteArray(0),
            FloatArray(0), FloatArray(0), FloatArray(0), FloatArray(0),
            IntArray(0), IntArray(0), ByteArray(0),
            IntArray(0), IntArray(0), FloatArray(0),
        )
    }
}
