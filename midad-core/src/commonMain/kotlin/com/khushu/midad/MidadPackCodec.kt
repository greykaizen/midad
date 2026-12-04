package com.khushu.midad

import kotlin.math.max
import kotlin.math.min

/**
 * Pure Kotlin binary decoder for MIDAD1, MIDAD2 & MIDAD3 packs
 * (`MAG1`/`MAG2`/`MAG3`, `MAR1`/`MAR2`/`MAR3`, `MAP1`/`MAP2`/`MAP3`, `MAS1`, `MST1`/`MST2`, `MJUZ`, `QVO2`, `MAT1`, `MRM1`, `SLG1`).
 */
object MidadPackCodec {

    private class Cursor(private val data: ByteArray) {
        var pos: Int = 0

        fun magic(): String {
            val s = data.decodeToString(pos, pos + 4)
            pos += 4
            return s
        }

        fun u8(): Int = data[pos++].toInt() and 0xFF

        fun u16(): Int {
            val b0 = data[pos++].toInt() and 0xFF
            val b1 = data[pos++].toInt() and 0xFF
            return b0 or (b1 shl 8)
        }

        fun u32(): Int {
            val b0 = data[pos++].toInt() and 0xFF
            val b1 = data[pos++].toInt() and 0xFF
            val b2 = data[pos++].toInt() and 0xFF
            val b3 = data[pos++].toInt() and 0xFF
            return b0 or (b1 shl 8) or (b2 shl 16) or (b3 shl 24)
        }

        fun f32(): Float = Float.fromBits(u32())

        fun varint(): Int {
            var res = 0
            var shift = 0
            while (true) {
                val b = data[pos++].toInt() and 0xFF
                res = res or ((b and 0x7F) shl shift)
                if ((b and 0x80) == 0) return res
                shift += 7
            }
        }

        fun zigzag(): Int {
            val v = varint()
            return (v ushr 1) xor -(v and 1)
        }

        fun u255(): Int {
            val b0 = u8()
            return when {
                b0 < 253 -> b0
                b0 == 253 -> 253 + u8()
                b0 == 254 -> 509 + u8()
                else -> varint()
            }
        }

        fun str(): String {
            val len = varint()
            val s = data.decodeToString(pos, pos + len)
            pos += len
            return s
        }

        fun readPath(quant: Int, boxMinX: Float, boxMinY: Float, boxMaxX: Float, boxMaxY: Float): MidadPathData {
            val cmdCount = varint()
            val invQ = 1f / quant
            val ops = ByteArray(cmdCount)
            // Worst case 6 floats per command (C); trim to exact size at end
            val rawCoords = FloatArray(cmdCount * 6)
            var cIdx = 0
            var curX = 0
            var curY = 0

            for (i in 0 until cmdCount) {
                val op = u8()
                ops[i] = op.toByte()
                val ptCount = when (op) {
                    0, 1 -> 1
                    2 -> 2
                    3 -> 3
                    else -> 0
                }
                for (p in 0 until ptCount) {
                    curX += zigzag()
                    curY += zigzag()
                    rawCoords[cIdx++] = curX * invQ
                    rawCoords[cIdx++] = curY * invQ
                }
            }
            return MidadPathData(
                ops = ops,
                coords = rawCoords.copyOf(cIdx),
                minX = boxMinX,
                minY = boxMinY,
                maxX = boxMaxX,
                maxY = boxMaxY,
            )
        }

        fun readMtxPath(quant: Int, boxMinX: Float, boxMinY: Float, boxMaxX: Float, boxMaxY: Float): MidadPathData {
            val contourCnt = varint()
            val invQ = 1f / quant
            var opsOut = ByteArray(contourCnt * 8 + 8)
            var coordsOut = FloatArray(contourCnt * 24 + 16)
            var opOutPos = 0
            var cOutPos = 0

            fun ensureOpCap(need: Int) {
                if (opOutPos + need > opsOut.size) opsOut = opsOut.copyOf(max(opsOut.size * 2, opOutPos + need))
            }
            fun ensureCoordCap(need: Int) {
                if (cOutPos + need > coordsOut.size) coordsOut = coordsOut.copyOf(max(coordsOut.size * 2, cOutPos + need))
            }

            for (cIdx in 0 until contourCnt) {
                val opCnt = varint()
                val nOpBytes = (opCnt + 3) / 4
                val opBase = pos
                pos += nOpBytes

                val ops = IntArray(opCnt)
                var nPts = 1
                val ptStartForOp = IntArray(opCnt)
                for (i in 0 until opCnt) {
                    val ov = ((data[opBase + (i ushr 2)].toInt() and 0xFF) ushr ((i and 3) * 2)) and 3
                    ops[i] = ov
                    ptStartForOp[i] = nPts
                    when (ov) {
                        0, 2 -> nPts += 1
                        1 -> nPts += 2
                    }
                }

                val xsQ = IntArray(nPts)
                val ysQ = IntArray(nPts)
                var accX = 0
                for (p in 0 until nPts) {
                    accX += zigzag()
                    xsQ[p] = accX
                }
                var accY = 0
                for (p in 0 until nPts) {
                    accY += zigzag()
                    ysQ[p] = accY
                }

                ensureOpCap(opCnt + 1)
                ensureCoordCap(nPts * 4 + 2)
                opsOut[opOutPos++] = 0 // M
                coordsOut[cOutPos++] = xsQ[0] * invQ
                coordsOut[cOutPos++] = ysQ[0] * invQ

                for (i in 0 until opCnt) {
                    val ov = ops[i]
                    val pi = ptStartForOp[i]
                    when (ov) {
                        0 -> {
                            opsOut[opOutPos++] = 1 // L
                            coordsOut[cOutPos++] = xsQ[pi] * invQ
                            coordsOut[cOutPos++] = ysQ[pi] * invQ
                        }
                        1 -> {
                            opsOut[opOutPos++] = 2 // Q
                            coordsOut[cOutPos++] = xsQ[pi] * invQ
                            coordsOut[cOutPos++] = ysQ[pi] * invQ
                            coordsOut[cOutPos++] = xsQ[pi + 1] * invQ
                            coordsOut[cOutPos++] = ysQ[pi + 1] * invQ
                        }
                        2 -> {
                            opsOut[opOutPos++] = 2 // Q implied midpoint
                            val cxQ = xsQ[pi]
                            val cyQ = ysQ[pi]
                            val exF: Float
                            val eyF: Float
                            if (i + 1 < opCnt) {
                                val npi = ptStartForOp[i + 1]
                                exF = 0.5f * (cxQ + xsQ[npi]) * invQ
                                eyF = 0.5f * (cyQ + ysQ[npi]) * invQ
                            } else {
                                exF = xsQ[0] * invQ
                                eyF = ysQ[0] * invQ
                            }
                            coordsOut[cOutPos++] = cxQ * invQ
                            coordsOut[cOutPos++] = cyQ * invQ
                            coordsOut[cOutPos++] = exF
                            coordsOut[cOutPos++] = eyF
                        }
                        else -> opsOut[opOutPos++] = 4 // Z
                    }
                }
            }

            return MidadPathData(
                ops = opsOut.copyOf(opOutPos),
                coords = coordsOut.copyOf(cOutPos),
                minX = boxMinX,
                minY = boxMinY,
                maxX = boxMaxX,
                maxY = boxMaxY,
            )
        }

        fun readMtx3Plane(count: Int, quant: Int, bbs: Array<FloatArray>): Array<MidadPathData> {
            val invQ = 1f / quant
            val contourCounts = IntArray(count) { varint() }
            var totContours = 0
            for (c in contourCounts) totContours += c
            val opCounts = IntArray(totContours) { varint() }
            val nOpBytes = varint()
            val opBaseAll = pos
            pos += nOpBytes

            val sxAll = IntArray(totContours)
            var curX = 0
            for (c in 0 until totContours) {
                curX += zigzag()
                sxAll[c] = curX
            }
            val syAll = IntArray(totContours)
            var curY = 0
            for (c in 0 until totContours) {
                curY += zigzag()
                syAll[c] = curY
            }

            val nPts = varint()
            val rxAll = IntArray(nPts) { zigzag() }
            val ryAll = IntArray(nPts) { zigzag() }

            val out = Array(count) { i ->
                val bb = bbs[i]
                MidadPathData(ByteArray(0), FloatArray(0), bb[0], bb[1], bb[2], bb[3])
            }
            var cIdx = 0
            var opByteCursor = 0
            var ptCursor = 0

            for (itemIdx in 0 until count) {
                val cc = contourCounts[itemIdx]
                if (cc == 0) continue
                var estOps = cc
                for (k in 0 until cc) estOps += opCounts[cIdx + k]
                var opsOut = ByteArray(max(8, estOps))
                var coordsOut = FloatArray(max(16, estOps * 4))
                var opOutPos = 0
                var cOutPos = 0

                for (localC in 0 until cc) {
                    val oc = opCounts[cIdx]
                    val nOb = (oc + 3) / 4
                    val cObBase = opBaseAll + opByteCursor
                    opByteCursor += nOb
                    val sx = sxAll[cIdx]
                    val sy = syAll[cIdx]
                    cIdx++

                    val ops = IntArray(oc)
                    val ptStart = IntArray(oc)
                    var nPairs = 0
                    for (oi in 0 until oc) {
                        val ov = ((data[cObBase + (oi ushr 2)].toInt() and 0xFF) ushr ((oi and 3) * 2)) and 3
                        ops[oi] = ov
                        ptStart[oi] = nPairs
                        when (ov) {
                            0, 2 -> nPairs += 1
                            1 -> nPairs += 2
                        }
                    }

                    val ptsX = IntArray(nPairs)
                    val ptsY = IntArray(nPairs)
                    var px = sx
                    var py = sy
                    var vx = 0
                    var vy = 0
                    for (k in 0 until nPairs) {
                        val ptX = px + vx + rxAll[ptCursor + k]
                        val ptY = py + vy + ryAll[ptCursor + k]
                        ptsX[k] = ptX
                        ptsY[k] = ptY
                        vx = ptX - px
                        vy = ptY - py
                        px = ptX
                        py = ptY
                    }
                    ptCursor += nPairs

                    val needOps = oc + 1
                    if (opOutPos + needOps > opsOut.size) opsOut = opsOut.copyOf(max(opsOut.size * 2, opOutPos + needOps))
                    val needCoords = 2 + nPairs * 4
                    if (cOutPos + needCoords > coordsOut.size) coordsOut = coordsOut.copyOf(max(coordsOut.size * 2, cOutPos + needCoords))

                    opsOut[opOutPos++] = 0 // M
                    coordsOut[cOutPos++] = sx * invQ
                    coordsOut[cOutPos++] = sy * invQ

                    for (oi in 0 until oc) {
                        val ov = ops[oi]
                        val pi = ptStart[oi]
                        when (ov) {
                            0 -> {
                                opsOut[opOutPos++] = 1 // L
                                coordsOut[cOutPos++] = ptsX[pi] * invQ
                                coordsOut[cOutPos++] = ptsY[pi] * invQ
                            }
                            1 -> {
                                opsOut[opOutPos++] = 2 // Q
                                coordsOut[cOutPos++] = ptsX[pi] * invQ
                                coordsOut[cOutPos++] = ptsY[pi] * invQ
                                coordsOut[cOutPos++] = ptsX[pi + 1] * invQ
                                coordsOut[cOutPos++] = ptsY[pi + 1] * invQ
                            }
                            2 -> {
                                opsOut[opOutPos++] = 2 // Q implied midpoint
                                val cxQ = ptsX[pi]
                                val cyQ = ptsY[pi]
                                val exF: Float
                                val eyF: Float
                                if (oi + 1 < oc && (ops[oi + 1] == 1 || ops[oi + 1] == 2)) {
                                    val npi = ptStart[oi + 1]
                                    exF = 0.5f * (cxQ + ptsX[npi]) * invQ
                                    eyF = 0.5f * (cyQ + ptsY[npi]) * invQ
                                } else {
                                    exF = sx * invQ
                                    eyF = sy * invQ
                                }
                                coordsOut[cOutPos++] = cxQ * invQ
                                coordsOut[cOutPos++] = cyQ * invQ
                                coordsOut[cOutPos++] = exF
                                coordsOut[cOutPos++] = eyF
                            }
                            else -> opsOut[opOutPos++] = 4 // Z
                        }
                    }
                }

                val bb = bbs[itemIdx]
                out[itemIdx] = MidadPathData(
                    ops = opsOut.copyOf(opOutPos),
                    coords = coordsOut.copyOf(cOutPos),
                    minX = bb[0],
                    minY = bb[1],
                    maxX = bb[2],
                    maxY = bb[3],
                )
            }
            return out
        }

        /** Zero-GC direct decoder into contiguous flat SoA [MidadAtomBank]. */
        fun readMtx3AtomBank(
            count: Int,
            quant: Int,
            kinds: ByteArray,
            winds: ByteArray,
            minX: FloatArray,
            minY: FloatArray,
            maxX: FloatArray,
            maxY: FloatArray,
        ): MidadAtomBank {
            if (count == 0) return MidadAtomBank.EMPTY
            val invQ = 1f / quant
            val contourCounts = IntArray(count) { varint() }
            var totContours = 0
            for (cc in contourCounts) totContours += cc
            val opCounts = IntArray(totContours) { varint() }
            val nOpBytes = varint()
            val opBaseAll = pos
            pos += nOpBytes

            val sxAll = IntArray(totContours)
            var curX = 0
            for (c in 0 until totContours) {
                curX += zigzag()
                sxAll[c] = curX
            }
            val syAll = IntArray(totContours)
            var curY = 0
            for (c in 0 until totContours) {
                curY += zigzag()
                syAll[c] = curY
            }
            val nPts = varint()
            val rxAll = IntArray(nPts) { zigzag() }
            val ryAll = IntArray(nPts) { zigzag() }

            var estTotalOps = totContours
            for (oc in opCounts) estTotalOps += oc
            var opsOut = ByteArray(max(64, estTotalOps))
            var coordsOut = FloatArray(max(128, (totContours + nPts * 2) * 2))
            val opStarts = IntArray(count)
            val opCntOut = IntArray(count)
            val coordStarts = IntArray(count)
            val coordCntOut = IntArray(count)

            var opOutPos = 0
            var cOutPos = 0
            var cIdx = 0
            var opByteCursor = 0
            var ptCursor = 0

            for (itemIdx in 0 until count) {
                opStarts[itemIdx] = opOutPos
                coordStarts[itemIdx] = cOutPos
                val cc = contourCounts[itemIdx]
                for (localC in 0 until cc) {
                    val oc = opCounts[cIdx]
                    val nOb = (oc + 3) / 4
                    val cObBase = opBaseAll + opByteCursor
                    opByteCursor += nOb
                    val sx = sxAll[cIdx]
                    val sy = syAll[cIdx]
                    cIdx++

                    val opsLocal = IntArray(oc)
                    val ptStart = IntArray(oc)
                    var nPairs = 0
                    for (oi in 0 until oc) {
                        val ov = ((data[cObBase + (oi ushr 2)].toInt() and 0xFF) ushr ((oi and 3) * 2)) and 3
                        opsLocal[oi] = ov
                        ptStart[oi] = nPairs
                        when (ov) {
                            0, 2 -> nPairs += 1
                            1 -> nPairs += 2
                        }
                    }

                    val ptsX = IntArray(nPairs)
                    val ptsY = IntArray(nPairs)
                    var px = sx
                    var py = sy
                    var vx = 0
                    var vy = 0
                    for (k in 0 until nPairs) {
                        val ptX = px + vx + rxAll[ptCursor + k]
                        val ptY = py + vy + ryAll[ptCursor + k]
                        ptsX[k] = ptX
                        ptsY[k] = ptY
                        vx = ptX - px
                        vy = ptY - py
                        px = ptX
                        py = ptY
                    }
                    ptCursor += nPairs

                    val needOps = oc + 1
                    if (opOutPos + needOps > opsOut.size) opsOut = opsOut.copyOf(max(opsOut.size * 2, opOutPos + needOps))
                    val needCoords = 2 + nPairs * 4
                    if (cOutPos + needCoords > coordsOut.size) coordsOut = coordsOut.copyOf(max(coordsOut.size * 2, cOutPos + needCoords))

                    opsOut[opOutPos++] = 0
                    coordsOut[cOutPos++] = sx * invQ
                    coordsOut[cOutPos++] = sy * invQ
                    for (oi in 0 until oc) {
                        val ov = opsLocal[oi]
                        val pi = ptStart[oi]
                        when (ov) {
                            0 -> {
                                opsOut[opOutPos++] = 1
                                coordsOut[cOutPos++] = ptsX[pi] * invQ
                                coordsOut[cOutPos++] = ptsY[pi] * invQ
                            }
                            1 -> {
                                opsOut[opOutPos++] = 2
                                coordsOut[cOutPos++] = ptsX[pi] * invQ
                                coordsOut[cOutPos++] = ptsY[pi] * invQ
                                coordsOut[cOutPos++] = ptsX[pi + 1] * invQ
                                coordsOut[cOutPos++] = ptsY[pi + 1] * invQ
                            }
                            2 -> {
                                opsOut[opOutPos++] = 2
                                val cxQ = ptsX[pi]
                                val cyQ = ptsY[pi]
                                val exF: Float
                                val eyF: Float
                                if (oi + 1 < oc && (opsLocal[oi + 1] == 1 || opsLocal[oi + 1] == 2)) {
                                    val npi = ptStart[oi + 1]
                                    exF = 0.5f * (cxQ + ptsX[npi]) * invQ
                                    eyF = 0.5f * (cyQ + ptsY[npi]) * invQ
                                } else {
                                    exF = sx * invQ
                                    eyF = sy * invQ
                                }
                                coordsOut[cOutPos++] = cxQ * invQ
                                coordsOut[cOutPos++] = cyQ * invQ
                                coordsOut[cOutPos++] = exF
                                coordsOut[cOutPos++] = eyF
                            }
                            else -> opsOut[opOutPos++] = 4
                        }
                    }
                }
                opCntOut[itemIdx] = opOutPos - opStarts[itemIdx]
                coordCntOut[itemIdx] = cOutPos - coordStarts[itemIdx]
            }
            return MidadAtomBank(
                count = count,
                kinds = kinds,
                windingMetas = winds,
                minX = minX,
                minY = minY,
                maxX = maxX,
                maxY = maxY,
                opStarts = opStarts,
                opCounts = opCntOut,
                ops = opsOut.copyOf(opOutPos),
                coordStarts = coordStarts,
                coordCounts = coordCntOut,
                coords = coordsOut.copyOf(cOutPos),
            )
        }

        fun slice(len: Int): ByteArray {
            if (len <= 0) return ByteArray(0)
            val s = data.copyOfRange(pos, pos + len)
            pos += len
            return s
        }

        fun rest(): ByteArray = data.copyOfRange(pos, data.size)

        fun readMtx5AtomBank(
            count: Int,
            quant: Int,
            kinds: ByteArray,
            winds: ByteArray,
            minX: FloatArray,
            minY: FloatArray,
            maxX: FloatArray,
            maxY: FloatArray,
        ): MidadAtomBank {
            if (count == 0) return MidadAtomBank.EMPTY
            val invQ = 1f / quant
            val secondOrder = (u8() and 1) != 0
            val contourCounts = IntArray(count) { varint() }
            var totContours = 0
            for (cc in contourCounts) totContours += cc
            val opCounts = IntArray(totContours) { varint() }
            val nOps = varint()
            val opBase = pos
            pos += (nOps + 3) / 4
            val nPts = varint()
            val signBase = pos
            pos += (nPts + 3) / 4
            val dxLen = varint()
            val dxStart = pos
            pos += dxLen
            val dyLen = varint()
            val dyStart = pos
            pos += dyLen

            val dxVals = IntArray(nPts)
            val dyVals = IntArray(nPts)
            val savedPos = pos
            pos = dxStart
            for (i in 0 until nPts) {
                val mag = u255()
                val sv = ((data[signBase + (i ushr 2)].toInt() and 0xFF) ushr ((i and 3) * 2)) and 3
                dxVals[i] = if ((sv and 1) != 0) -mag else mag
            }
            pos = dyStart
            for (i in 0 until nPts) {
                val mag = u255()
                val sv = ((data[signBase + (i ushr 2)].toInt() and 0xFF) ushr ((i and 3) * 2)) and 3
                dyVals[i] = if ((sv and 2) != 0) -mag else mag
            }
            pos = savedPos

            var opsOut = ByteArray(max(64, nOps + totContours))
            var coordsOut = FloatArray(max(128, (totContours + nPts * 2) * 2))
            val opStarts = IntArray(count)
            val opCntOut = IntArray(count)
            val coordStarts = IntArray(count)
            val coordCntOut = IntArray(count)
            var opOutPos = 0
            var cOutPos = 0
            var cIdx = 0
            var opCursor = 0
            var ptCursor = 0
            var segOps = IntArray(64)
            var segCtrlX = IntArray(64)
            var segCtrlY = IntArray(64)
            var segEndX = IntArray(64)
            var segEndY = IntArray(64)

            for (itemIdx in 0 until count) {
                opStarts[itemIdx] = opOutPos
                coordStarts[itemIdx] = cOutPos
                val cc = contourCounts[itemIdx]
                var pxPrev = 0
                var pyPrev = 0
                for (lc in 0 until cc) {
                    val oc = opCounts[cIdx++]
                    if (oc > segOps.size) {
                        val next = max(segOps.size * 2, oc + 8)
                        segOps = IntArray(next)
                        segCtrlX = IntArray(next)
                        segCtrlY = IntArray(next)
                        segEndX = IntArray(next)
                        segEndY = IntArray(next)
                    }
                    val sx = pxPrev + dxVals[ptCursor]
                    val sy = pyPrev + dyVals[ptCursor]
                    ptCursor++
                    var px = sx
                    var py = sy
                    var vx = 0
                    var vy = 0
                    for (k in 0 until oc) {
                        val ov = ((data[opBase + (opCursor ushr 2)].toInt() and 0xFF) ushr ((opCursor and 3) * 2)) and 3
                        opCursor++
                        segOps[k] = ov
                        when (ov) {
                            0, 2 -> {
                                val nx = (if (secondOrder) px + vx else px) + dxVals[ptCursor]
                                val ny = (if (secondOrder) py + vy else py) + dyVals[ptCursor]
                                ptCursor++
                                vx = nx - px
                                vy = ny - py
                                px = nx
                                py = ny
                                segCtrlX[k] = px
                                segCtrlY[k] = py
                            }
                            1 -> {
                                val cx = (if (secondOrder) px + vx else px) + dxVals[ptCursor]
                                val cy = (if (secondOrder) py + vy else py) + dyVals[ptCursor]
                                ptCursor++
                                vx = cx - px
                                vy = cy - py
                                px = cx
                                py = cy
                                val ex = (if (secondOrder) px + vx else px) + dxVals[ptCursor]
                                val ey = (if (secondOrder) py + vy else py) + dyVals[ptCursor]
                                ptCursor++
                                vx = ex - px
                                vy = ey - py
                                px = ex
                                py = ey
                                segCtrlX[k] = cx
                                segCtrlY[k] = cy
                                segEndX[k] = ex
                                segEndY[k] = ey
                            }
                        }
                    }

                    val needOps = oc + 1
                    if (opOutPos + needOps > opsOut.size) opsOut = opsOut.copyOf(max(opsOut.size * 2, opOutPos + needOps))
                    val needCoords = 2 + oc * 4
                    if (cOutPos + needCoords > coordsOut.size) coordsOut = coordsOut.copyOf(max(coordsOut.size * 2, cOutPos + needCoords))

                    opsOut[opOutPos++] = 0
                    coordsOut[cOutPos++] = sx * invQ
                    coordsOut[cOutPos++] = sy * invQ
                    for (k in 0 until oc) {
                        when (segOps[k]) {
                            0 -> {
                                opsOut[opOutPos++] = 1
                                coordsOut[cOutPos++] = segCtrlX[k] * invQ
                                coordsOut[cOutPos++] = segCtrlY[k] * invQ
                            }
                            1 -> {
                                opsOut[opOutPos++] = 2
                                coordsOut[cOutPos++] = segCtrlX[k] * invQ
                                coordsOut[cOutPos++] = segCtrlY[k] * invQ
                                coordsOut[cOutPos++] = segEndX[k] * invQ
                                coordsOut[cOutPos++] = segEndY[k] * invQ
                            }
                            2 -> {
                                opsOut[opOutPos++] = 2
                                val cxQ = segCtrlX[k]
                                val cyQ = segCtrlY[k]
                                val ncx = segCtrlX[k + 1]
                                val ncy = segCtrlY[k + 1]
                                coordsOut[cOutPos++] = cxQ * invQ
                                coordsOut[cOutPos++] = cyQ * invQ
                                coordsOut[cOutPos++] = 0.5f * (cxQ + ncx) * invQ
                                coordsOut[cOutPos++] = 0.5f * (cyQ + ncy) * invQ
                            }
                            else -> opsOut[opOutPos++] = 4
                        }
                    }
                    pxPrev = px
                    pyPrev = py
                }
                opCntOut[itemIdx] = opOutPos - opStarts[itemIdx]
                coordCntOut[itemIdx] = cOutPos - coordStarts[itemIdx]
            }

            return MidadAtomBank(
                count = count,
                kinds = kinds,
                windingMetas = winds,
                minX = minX,
                minY = minY,
                maxX = maxX,
                maxY = maxY,
                opStarts = opStarts,
                opCounts = opCntOut,
                ops = opsOut.copyOf(opOutPos),
                coordStarts = coordStarts,
                coordCounts = coordCntOut,
                coords = coordsOut.copyOf(cOutPos),
            )
        }

        fun readMtx5Plane(count: Int, quant: Int, bbs: Array<FloatArray>): Array<MidadPathData> {
            if (count == 0) return emptyArray()
            val zeros = ByteArray(count)
            val emptyF = FloatArray(count)
            val bank = readMtx5AtomBank(count, quant, zeros, zeros, emptyF, emptyF, emptyF, emptyF)
            return Array(count) { i ->
                val p = bank.pathFor(i)
                val bb = bbs[i]
                MidadPathData(p.ops, p.coords, bb[0], bb[1], bb[2], bb[3])
            }
        }
    }

    private fun shiftAndScalePath(src: MidadPathData, dx: Float, dy: Float, sx: Float = 1f, sy: Float = 1f): MidadPathData {
        if (dx == 0f && dy == 0f && sx == 1f && sy == 1f) return src
        val nc = FloatArray(src.coords.size)
        var i = 0
        while (i + 1 < nc.size) {
            nc[i] = src.coords[i] * sx + dx
            nc[i + 1] = src.coords[i + 1] * sy + dy
            i += 2
        }
        return MidadPathData(
            src.ops,
            nc,
            src.minX * sx + dx,
            src.minY * sy + dy,
            src.maxX * sx + dx,
            src.maxY * sy + dy,
        )
    }

    private fun combineAtomPaths(
        refs: List<MidadAtomRef>,
        atoms: List<MidadAtom>,
        sharedAtoms: List<MidadAtom>?,
        bbX0: Float,
        bbY0: Float,
        bbX1: Float,
        bbY1: Float,
    ): MidadPathData {
        if (refs.isEmpty()) return MidadPathData(ByteArray(0), FloatArray(0), bbX0, bbY0, bbX1, bbY1)
        if (refs.size == 1 && !refs[0].isShared) {
            val a = atoms[refs[0].atomIdx]
            return shiftAndScalePath(a.path, refs[0].offsetX, refs[0].offsetY, refs[0].scaleX, refs[0].scaleY)
        }
        var totOps = 0
        var totCoords = 0
        for (r in refs) {
            val a = if (r.isShared && sharedAtoms != null && r.atomIdx < sharedAtoms.size) {
                sharedAtoms[r.atomIdx]
            } else if (r.atomIdx < atoms.size) {
                atoms[r.atomIdx]
            } else {
                continue
            }
            totOps += a.path.ops.size
            totCoords += a.path.coords.size
        }
        val ops = ByteArray(totOps)
        val coords = FloatArray(totCoords)
        var opP = 0
        var cP = 0
        for (r in refs) {
            val a = if (r.isShared && sharedAtoms != null && r.atomIdx < sharedAtoms.size) {
                sharedAtoms[r.atomIdx]
            } else if (r.atomIdx < atoms.size) {
                atoms[r.atomIdx]
            } else {
                continue
            }
            a.path.ops.copyInto(ops, opP)
            opP += a.path.ops.size
            val sc = a.path.coords
            val sx = r.scaleX
            val sy = r.scaleY
            var k = 0
            while (k + 1 < sc.size) {
                coords[cP++] = sc[k] * sx + r.offsetX
                coords[cP++] = sc[k + 1] * sy + r.offsetY
                k += 2
            }
        }
        return MidadPathData(ops, coords, bbX0, bbY0, bbX1, bbY1)
    }

    private fun combineAtomPathsFromBanks(
        refs: List<MidadAtomRef>,
        localBank: MidadAtomBank?,
        sharedBank: MidadAtomBank?,
        localAtoms: List<MidadAtom>?,
        sharedAtoms: List<MidadAtom>?,
        bbX0: Float,
        bbY0: Float,
        bbX1: Float,
        bbY1: Float,
    ): MidadPathData {
        if (refs.isEmpty()) return MidadPathData(ByteArray(0), FloatArray(0), bbX0, bbY0, bbX1, bbY1)
        var totOps = 0
        var totCoords = 0
        for (r in refs) {
            if (r.isShared) {
                val sb = sharedBank
                if (sb != null && r.atomIdx in 0 until sb.count) {
                    totOps += sb.opCounts[r.atomIdx]
                    totCoords += sb.coordCounts[r.atomIdx]
                } else if (sharedAtoms != null && r.atomIdx < sharedAtoms.size) {
                    val p = sharedAtoms[r.atomIdx].path
                    totOps += p.ops.size; totCoords += p.coords.size
                }
            } else {
                val lb = localBank
                if (lb != null && r.atomIdx in 0 until lb.count) {
                    totOps += lb.opCounts[r.atomIdx]
                    totCoords += lb.coordCounts[r.atomIdx]
                } else if (localAtoms != null && r.atomIdx < localAtoms.size) {
                    val p = localAtoms[r.atomIdx].path
                    totOps += p.ops.size; totCoords += p.coords.size
                }
            }
        }
        val ops = ByteArray(totOps)
        val coords = FloatArray(totCoords)
        var opP = 0
        var cP = 0
        for (r in refs) {
            val sx = r.scaleX
            val sy = r.scaleY
            val ox = r.offsetX
            val oy = r.offsetY
            if (r.isShared) {
                val sb = sharedBank
                if (sb != null && r.atomIdx in 0 until sb.count) {
                    val os = sb.opStarts[r.atomIdx]; val oc = sb.opCounts[r.atomIdx]
                    sb.ops.copyInto(ops, opP, os, os + oc)
                    opP += oc
                    val cs = sb.coordStarts[r.atomIdx]; val cc = sb.coordCounts[r.atomIdx]
                    var k = 0
                    while (k + 1 < cc) {
                        coords[cP++] = sb.coords[cs + k] * sx + ox
                        coords[cP++] = sb.coords[cs + k + 1] * sy + oy
                        k += 2
                    }
                    continue
                }
            } else {
                val lb = localBank
                if (lb != null && r.atomIdx in 0 until lb.count) {
                    val os = lb.opStarts[r.atomIdx]; val oc = lb.opCounts[r.atomIdx]
                    lb.ops.copyInto(ops, opP, os, os + oc)
                    opP += oc
                    val cs = lb.coordStarts[r.atomIdx]; val cc = lb.coordCounts[r.atomIdx]
                    var k = 0
                    while (k + 1 < cc) {
                        coords[cP++] = lb.coords[cs + k] * sx + ox
                        coords[cP++] = lb.coords[cs + k + 1] * sy + oy
                        k += 2
                    }
                    continue
                }
            }
            val a = if (r.isShared) sharedAtoms?.getOrNull(r.atomIdx) else localAtoms?.getOrNull(r.atomIdx)
            if (a != null) {
                a.path.ops.copyInto(ops, opP); opP += a.path.ops.size
                val sc = a.path.coords
                var k = 0
                while (k + 1 < sc.size) {
                    coords[cP++] = sc[k] * sx + ox
                    coords[cP++] = sc[k + 1] * sy + oy
                    k += 2
                }
            }
        }
        return MidadPathData(ops, coords, bbX0, bbY0, bbX1, bbY1)
    }

    fun decodeMag1(bytes: ByteArray): MidadGlyphTable {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[1] == 'A'.code.toByte() && bytes[2] == 'G'.code.toByte()) {
            when (bytes[3].toInt().toChar()) {
                '5' -> return decodeMag5(bytes)
                '4' -> return decodeMag4(bytes)
                '3' -> return decodeMag3(bytes)
                '2' -> return decodeMag2(bytes)
            }
        }
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "MAG1") { "Expected MAG1, got $magic" }
        val version = c.u16()
        require(version == 1) { "Unsupported MAG1 version $version" }
        val quant = c.u16()
        val invQ = 1f / quant
        val upem = c.f32()
        val ascender = c.f32()
        val descender = c.f32()
        val glyphCount = c.u32()
        val cutCount = c.u32()

        val glyphs = ArrayList<MidadGlyph>(glyphCount)
        for (i in 0 until glyphCount) {
            val nativeGid = c.u32()
            val variantTag = c.u16()
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            val path = c.readPath(quant, x0, y0, x1, y1)
            glyphs.add(MidadGlyph(nativeGid, variantTag, path))
        }

        val cutLigatures = HashMap<Long, List<MidadPathData>>(cutCount)
        for (i in 0 until cutCount) {
            val gIdx = c.varint()
            val pieceCount = c.u8()
            val pieces = ArrayList<MidadPathData>(pieceCount)
            for (p in 0 until pieceCount) {
                val x0 = c.zigzag() * invQ
                val y0 = c.zigzag() * invQ
                val x1 = c.zigzag() * invQ
                val y1 = c.zigzag() * invQ
                pieces.add(c.readPath(quant, x0, y0, x1, y1))
            }
            cutLigatures[MidadGlyphTable.cutKey(gIdx, pieceCount)] = pieces
        }

        return MidadGlyphTable(quant, upem, ascender, descender, glyphs, cutLigatures)
    }

    fun decodeMag2(bytes: ByteArray, sharedAtoms: List<MidadAtom>? = null): MidadGlyphTable {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[1] == 'A'.code.toByte() && bytes[2] == 'G'.code.toByte()) {
            when (bytes[3].toInt().toChar()) {
                '5' -> return decodeMag5(bytes, sharedAtoms = sharedAtoms)
                '4' -> return decodeMag4(bytes, sharedAtoms = sharedAtoms)
                '3' -> return decodeMag3(bytes, sharedAtoms)
            }
        }
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAG2") { "Expected MAG2, got $magic" }
        val version = hdr.u16()
        require(version == 2) { "Unsupported MAG2 version $version" }
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val c = if ((flags and 2) != 0) {
            hdr.u32() // dictId
            Cursor(zstdDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }

        val upem = c.f32()
        val ascender = c.f32()
        val descender = c.f32()
        val atomCount = c.u32()
        val glyphCount = c.u32()
        val cutCount = c.u32()

        val atoms = ArrayList<MidadAtom>(atomCount)
        for (i in 0 until atomCount) {
            val kind = MidadAtomKind.fromCode(c.u8())
            val wmeta = c.u8()
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            atoms.add(MidadAtom(kind, wmeta, c.readMtxPath(quant, x0, y0, x1, y1)))
        }

        val glyphs = ArrayList<MidadGlyph>(glyphCount)
        for (i in 0 until glyphCount) {
            val gid = c.u32()
            val vtag = c.u16()
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            val refCount = c.varint()
            val refs = ArrayList<MidadAtomRef>(refCount)
            for (r in 0 until refCount) {
                val rv = c.varint()
                val isShared = (rv and 1) != 0
                val aIdx = rv ushr 1
                val ox = c.zigzag() * invQ
                val oy = c.zigzag() * invQ
                refs.add(MidadAtomRef(aIdx, ox, oy, isShared))
            }
            val sflag = c.u8()
            val sclxDelta = if (sflag == 1) {
                val a50 = c.zigzag() * invQ
                val a100 = c.zigzag() * invQ
                val a200 = c.zigzag() * invQ
                val nPts = c.varint()
                val d50 = FloatArray(nPts * 2)
                for (k in 0 until nPts * 2) d50[k] = c.zigzag() * invQ
                val d200 = FloatArray(nPts * 2)
                for (k in 0 until nPts * 2) d200[k] = c.zigzag() * invQ
                MidadSclxDeltas(a50, a100, a200, d50, d200)
            } else {
                null
            }
            val combined = combineAtomPaths(refs, atoms, sharedAtoms, x0, y0, x1, y1)
            glyphs.add(MidadGlyph(gid, vtag, combined, refs, sclxDelta))
        }

        val cutLigatures = HashMap<Long, List<MidadPathData>>(cutCount)
        for (i in 0 until cutCount) {
            val gIdx = c.varint()
            val pCnt = c.u8()
            val pieces = ArrayList<MidadPathData>(pCnt)
            for (p in 0 until pCnt) {
                val x0 = c.zigzag() * invQ
                val y0 = c.zigzag() * invQ
                val x1 = c.zigzag() * invQ
                val y1 = c.zigzag() * invQ
                pieces.add(c.readMtxPath(quant, x0, y0, x1, y1))
            }
            cutLigatures[MidadGlyphTable.cutKey(gIdx, pCnt)] = pieces
        }

        return MidadGlyphTable(quant, upem, ascender, descender, glyphs, cutLigatures, atoms, sharedAtoms.orEmpty())
    }

    fun decodeMag3(
        bytes: ByteArray,
        sharedAtoms: List<MidadAtom>? = null,
        eagerReconstruct: Boolean = false,
    ): MidadGlyphTable {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAG3") { "Expected MAG3, got $magic" }
        val version = hdr.u16()
        require(version == 3) { "Unsupported MAG3 version $version" }
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val hasSclx = (flags and 1) != 0
        val isComp = (flags and 2) != 0
        val hasAffine = (flags and 8) != 0
        val c = if (isComp) {
            hdr.u32()
            Cursor(zstdDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }

        val upem = c.f32()
        val ascender = c.f32()
        val descender = c.f32()
        val atomCnt = c.u32()
        val glyphCnt = c.u32()
        val cutCnt = c.u32()

        val aKinds = IntArray(atomCnt) { c.u8() }
        val aWinds = IntArray(atomCnt) { c.u8() }
        val aBbs = Array(atomCnt) { FloatArray(4) }
        for (bi in 0 until 4) {
            for (i in 0 until atomCnt) aBbs[i][bi] = c.zigzag() * invQ
        }
        val aPaths = c.readMtx3Plane(atomCnt, quant, aBbs)
        val atoms = ArrayList<MidadAtom>(atomCnt)
        for (i in 0 until atomCnt) {
            atoms.add(MidadAtom(MidadAtomKind.fromCode(aKinds[i]), aWinds[i], aPaths[i]))
        }

        val gids = IntArray(glyphCnt)
        var curGid = 0
        for (i in 0 until glyphCnt) {
            curGid += c.zigzag()
            gids[i] = curGid
        }
        val vtags = IntArray(glyphCnt) { c.u16() }
        val gBbs = Array(glyphCnt) { FloatArray(4) }
        for (bi in 0 until 4) {
            for (i in 0 until glyphCnt) gBbs[i][bi] = c.zigzag() * invQ
        }

        val refCounts = IntArray(glyphCnt) { c.varint() }
        var totRefs = 0
        for (rc in refCounts) totRefs += rc
        val rawIds = IntArray(totRefs) { c.varint() }
        val rawOx = FloatArray(totRefs) { c.zigzag() * invQ }
        val rawOy = FloatArray(totRefs) { c.zigzag() * invQ }
        val rawSx = if (hasAffine) FloatArray(totRefs) { (1000 + c.zigzag()) / 1000f } else FloatArray(totRefs) { 1f }
        val rawSy = if (hasAffine) FloatArray(totRefs) { (1000 + c.zigzag()) / 1000f } else FloatArray(totRefs) { 1f }

        val sclxDeltas = arrayOfNulls<MidadSclxDeltas>(glyphCnt)
        if (hasSclx) {
            val sflags = IntArray(glyphCnt) { c.u8() }
            for (i in 0 until glyphCnt) {
                if (sflags[i] != 0) {
                    val a50 = c.zigzag() * invQ
                    val a100 = c.zigzag() * invQ
                    val a200 = c.zigzag() * invQ
                    val nPts = c.varint()
                    val d50 = FloatArray(nPts * 2) { c.zigzag() * invQ }
                    val d200 = FloatArray(nPts * 2) { c.zigzag() * invQ }
                    sclxDeltas[i] = MidadSclxDeltas(a50, a100, a200, d50, d200)
                }
            }
        }

        val glyphs = ArrayList<MidadGlyph>(glyphCnt)
        var refCur = 0
        for (i in 0 until glyphCnt) {
            val rc = refCounts[i]
            val refs = ArrayList<MidadAtomRef>(rc)
            for (r in 0 until rc) {
                val rv = rawIds[refCur]
                refs.add(MidadAtomRef(rv ushr 1, rawOx[refCur], rawOy[refCur], (rv and 1) != 0, rawSx[refCur], rawSy[refCur]))
                refCur++
            }
            val bb = gBbs[i]
            val sd = sclxDeltas[i]
            val needEager = eagerReconstruct || sd != null
            if (needEager) {
                val combined = combineAtomPaths(refs, atoms, sharedAtoms, bb[0], bb[1], bb[2], bb[3])
                glyphs.add(MidadGlyph(gids[i], vtags[i], combined, refs, sd, bb[0], bb[1], bb[2], bb[3]))
            } else {
                glyphs.add(
                    MidadGlyph(
                        nativeGid = gids[i],
                        variantTag = vtags[i],
                        initialPath = null,
                        atomRefs = refs,
                        sclxDeltas = null,
                        minX = bb[0],
                        minY = bb[1],
                        maxX = bb[2],
                        maxY = bb[3],
                        lazyPathBuilder = { combineAtomPaths(refs, atoms, sharedAtoms, bb[0], bb[1], bb[2], bb[3]) },
                    )
                )
            }
        }

        val cutLigatures = HashMap<Long, List<MidadPathData>>(cutCnt)
        if (cutCnt > 0) {
            val cgIdxs = IntArray(cutCnt) { c.varint() }
            val pCnts = IntArray(cutCnt) { c.u8() }
            var totP = 0
            for (pc in pCnts) totP += pc
            val pBbs = Array(totP) { FloatArray(4) }
            for (bi in 0 until 4) {
                for (i in 0 until totP) pBbs[i][bi] = c.zigzag() * invQ
            }
            val pPaths = c.readMtx3Plane(totP, quant, pBbs)
            var pCur = 0
            for (ci in 0 until cutCnt) {
                val pc = pCnts[ci]
                val list = ArrayList<MidadPathData>(pc)
                for (k in 0 until pc) list.add(pPaths[pCur++])
                cutLigatures[MidadGlyphTable.cutKey(cgIdxs[ci], pc)] = list
            }
        }

        return MidadGlyphTable(quant, upem, ascender, descender, glyphs, cutLigatures, atoms, sharedAtoms.orEmpty())
    }

    fun decodeMag4(
        bytes: ByteArray,
        sharedAtoms: List<MidadAtom>? = null,
        sharedBank: MidadAtomBank? = null,
        localBank: MidadAtomBank? = null,
        dictBytes: ByteArray? = null,
        eagerReconstruct: Boolean = false,
    ): MidadGlyphTable {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAG4") { "Expected MAG4, got $magic" }
        val version = hdr.u16()
        require(version == 4) { "Unsupported MAG4 version $version" }
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val hasSclx = (flags and 1) != 0
        val isComp = (flags and 2) != 0
        val hasAffine = (flags and 8) != 0
        val usesDict = (flags and 16) != 0
        val c = if (isComp) {
            hdr.u32() // raw length
            Cursor(zstdDecompressWithDictPlatform(hdr.rest(), if (usesDict) dictBytes else null))
        } else {
            hdr
        }

        val upem = c.f32()
        val ascender = c.f32()
        val descender = c.f32()
        val atomCnt = c.u32()
        val glyphCnt = c.u32()
        val cutCnt = c.u32()

        val activeLocalBank: MidadAtomBank? = if (atomCnt > 0) {
            val aKinds = ByteArray(atomCnt) { c.u8().toByte() }
            val aWinds = ByteArray(atomCnt) { c.u8().toByte() }
            val minX = FloatArray(atomCnt)
            val minY = FloatArray(atomCnt)
            val maxX = FloatArray(atomCnt)
            val maxY = FloatArray(atomCnt)
            for (i in 0 until atomCnt) minX[i] = c.zigzag() * invQ
            for (i in 0 until atomCnt) minY[i] = c.zigzag() * invQ
            for (i in 0 until atomCnt) maxX[i] = c.zigzag() * invQ
            for (i in 0 until atomCnt) maxY[i] = c.zigzag() * invQ
            c.readMtx3AtomBank(atomCnt, quant, aKinds, aWinds, minX, minY, maxX, maxY)
        } else {
            localBank
        }

        val glyphs = ArrayList<MidadGlyph>(glyphCnt)
        if (glyphCnt > 0) {
            val gids = IntArray(glyphCnt)
            var curGid = 0
            for (i in 0 until glyphCnt) {
                curGid += c.zigzag()
                gids[i] = curGid
            }
            val vtags = IntArray(glyphCnt) { c.u16() }
            val gBbs = Array(glyphCnt) { FloatArray(4) }
            for (bi in 0 until 4) {
                for (i in 0 until glyphCnt) gBbs[i][bi] = c.zigzag() * invQ
            }

            val refCounts = IntArray(glyphCnt) { c.varint() }
            var totRefs = 0
            for (rc in refCounts) totRefs += rc
            val rawIds = IntArray(totRefs) { c.varint() }
            val rawOx = FloatArray(totRefs) { c.zigzag() * invQ }
            val rawOy = FloatArray(totRefs) { c.zigzag() * invQ }
            val rawSx = if (hasAffine) FloatArray(totRefs) { (1000 + c.zigzag()) / 1000f } else FloatArray(totRefs) { 1f }
            val rawSy = if (hasAffine) FloatArray(totRefs) { (1000 + c.zigzag()) / 1000f } else FloatArray(totRefs) { 1f }

            val sclxDeltas = arrayOfNulls<MidadSclxDeltas>(glyphCnt)
            if (hasSclx) {
                val sflags = IntArray(glyphCnt) { c.u8() }
                for (i in 0 until glyphCnt) {
                    if (sflags[i] != 0) {
                        val a50 = c.zigzag() * invQ
                        val a100 = c.zigzag() * invQ
                        val a200 = c.zigzag() * invQ
                        val nPts = c.varint()
                        val d50 = FloatArray(nPts * 2) { c.zigzag() * invQ }
                        val d200 = FloatArray(nPts * 2) { c.zigzag() * invQ }
                        sclxDeltas[i] = MidadSclxDeltas(a50, a100, a200, d50, d200)
                    }
                }
            }

            var refCur = 0
            for (i in 0 until glyphCnt) {
                val rc = refCounts[i]
                val refs = ArrayList<MidadAtomRef>(rc)
                for (r in 0 until rc) {
                    val rv = rawIds[refCur]
                    refs.add(MidadAtomRef(rv ushr 1, rawOx[refCur], rawOy[refCur], (rv and 1) != 0, rawSx[refCur], rawSy[refCur]))
                    refCur++
                }
                val bb = gBbs[i]
                val sd = sclxDeltas[i]
                val needEager = eagerReconstruct || sd != null
                if (needEager) {
                    val combined = combineAtomPathsFromBanks(
                        refs, activeLocalBank, sharedBank, null, sharedAtoms, bb[0], bb[1], bb[2], bb[3]
                    )
                    glyphs.add(MidadGlyph(gids[i], vtags[i], combined, refs, sd, bb[0], bb[1], bb[2], bb[3]))
                } else {
                    glyphs.add(
                        MidadGlyph(
                            nativeGid = gids[i],
                            variantTag = vtags[i],
                            initialPath = null,
                            atomRefs = refs,
                            sclxDeltas = null,
                            minX = bb[0],
                            minY = bb[1],
                            maxX = bb[2],
                            maxY = bb[3],
                            lazyPathBuilder = {
                                combineAtomPathsFromBanks(
                                    refs, activeLocalBank, sharedBank, null, sharedAtoms, bb[0], bb[1], bb[2], bb[3]
                                )
                            },
                        )
                    )
                }
            }
        }

        val cutLigatures = HashMap<Long, List<MidadPathData>>(cutCnt)
        if (cutCnt > 0) {
            val cgIdxs = IntArray(cutCnt) { c.varint() }
            val pCnts = IntArray(cutCnt) { c.u8() }
            var totP = 0
            for (pc in pCnts) totP += pc
            val pBbs = Array(totP) { FloatArray(4) }
            for (bi in 0 until 4) {
                for (i in 0 until totP) pBbs[i][bi] = c.zigzag() * invQ
            }
            val pPaths = c.readMtx3Plane(totP, quant, pBbs)
            var pCur = 0
            for (ci in 0 until cutCnt) {
                val pc = pCnts[ci]
                val list = ArrayList<MidadPathData>(pc)
                for (k in 0 until pc) list.add(pPaths[pCur++])
                cutLigatures[MidadGlyphTable.cutKey(cgIdxs[ci], pc)] = list
            }
        }

        return MidadGlyphTable(
            quant = quant,
            unitsPerEm = upem,
            ascender = ascender,
            descender = descender,
            glyphs = glyphs,
            cutLigatures = cutLigatures,
            atoms = emptyList(),
            sharedAtoms = sharedAtoms.orEmpty(),
            atomBank = activeLocalBank,
            sharedAtomBank = sharedBank,
        )
    }

    fun decodeMar1(
        bytes: ByteArray,
        mst2Resolver: ((String) -> MidadScriptTable?)? = null,
    ): MidadWordRunPack {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[1] == 'A'.code.toByte() && bytes[2] == 'R'.code.toByte()) {
            when (bytes[3].toInt().toChar()) {
                '3' -> return decodeMar3(bytes, mst2Resolver = mst2Resolver)
                '2' -> return decodeMar2(bytes)
            }
        }
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "MAR1") { "Expected MAR1, got $magic" }
        val version = c.u16()
        require(version == 1) { "Unsupported MAR1 version $version" }
        val quant = c.u16()
        val invQ = 1f / quant
        val fontId = c.str()
        val scriptCode = c.str()
        val sha = c.str()
        val uniqCount = c.u32()
        val ayahCount = c.u32()

        val uniqueWords = ArrayList<MidadUniqueWord>(uniqCount)
        for (i in 0 until uniqCount) {
            val text = c.str()
            val adv = c.zigzag() * invQ
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            val stepCount = c.varint()
            val steps = ArrayList<MidadGlyphStep>(stepCount)
            for (s in 0 until stepCount) {
                val gIdx = c.varint()
                val xa = c.zigzag() * invQ
                val xo = c.zigzag() * invQ
                val yo = c.zigzag() * invQ
                val cs = c.varint()
                val ce = c.varint()
                val flags = c.u8()
                val letters = c.u8()
                steps.add(MidadGlyphStep(gIdx, xa, xo, yo, cs, ce, flags, letters))
            }
            uniqueWords.add(MidadUniqueWord(text, adv, x0, y0, x1, y1, steps))
        }

        val ayahs = ArrayList<MidadAyahRun>(ayahCount)
        for (i in 0 until ayahCount) {
            val surah = c.u16()
            val ayah = c.u16()
            val tokCount = c.varint()
            val tokens = ArrayList<MidadAyahToken>(tokCount)
            for (t in 0 until tokCount) {
                val uIdx = c.varint()
                val ttype = MidadTokenType.fromCode(c.u8())
                tokens.add(MidadAyahToken(uIdx, ttype))
            }
            ayahs.add(MidadAyahRun(surah, ayah, tokens))
        }

        return MidadWordRunPack(quant, fontId, scriptCode, sha, uniqueWords, ayahs)
    }

    fun decodeMst1(bytes: ByteArray): List<String> {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '2'.code.toByte()) {
            return decodeMst2(bytes).strings
        }
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MST1") { "Expected MST1, got $magic" }
        hdr.u16()
        val flags = hdr.u16()
        val c = if ((flags and 2) != 0) Cursor(zstdDecompressPlatform(hdr.rest())) else hdr
        c.str() // scriptCode
        c.str() // textSha256
        val cnt = c.u32()
        return ArrayList<String>(cnt).apply {
            for (i in 0 until cnt) add(c.str())
        }
    }

    fun decodeMst2(bytes: ByteArray): MidadScriptTable {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '1'.code.toByte()) {
            return MidadScriptTable("", "", decodeMst1(bytes), null)
        }
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MST2") { "Expected MST2, got $magic" }
        hdr.u16()
        val flags = hdr.u16()
        val hasSkel = (flags and 1) != 0
        val c = if ((flags and 2) != 0) Cursor(zstdDecompressPlatform(hdr.rest())) else hdr
        val sc = c.str()
        val sha = c.str()
        val cnt = c.u32()
        val strings = ArrayList<String>(cnt)
        for (i in 0 until cnt) strings.add(c.str())
        val skel = if (hasSkel) {
            val acnt = c.u32()
            val surahs = IntArray(acnt)
            val ayahs = IntArray(acnt)
            for (i in 0 until acnt) {
                surahs[i] = c.u16()
                ayahs[i] = c.u16()
            }
            val tcnts = IntArray(acnt) { c.varint() }
            ArrayList<MidadSkeletonAyah>(acnt).apply {
                for (i in 0 until acnt) {
                    val tc = tcnts[i]
                    val toks = ArrayList<MidadSkeletonToken>(tc)
                    for (t in 0 until tc) {
                        val si = c.varint()
                        val tm = c.u8()
                        toks.add(MidadSkeletonToken(si, MidadTokenType.fromCode(tm and 7), (tm ushr 3) and 0x1F))
                    }
                    add(MidadSkeletonAyah(surahs[i], ayahs[i], toks))
                }
            }
        } else {
            null
        }
        return MidadScriptTable(sc, sha, strings, skel)
    }

    fun decodeMar2(bytes: ByteArray, sharedStrings: List<String>? = null): MidadWordRunPack {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '3'.code.toByte()) {
            return decodeMar3(bytes, sharedStrings, null)
        }
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAR2") { "Expected MAR2, got $magic" }
        val version = hdr.u16()
        require(version == 2) { "Unsupported MAR2 version $version" }
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val c = if ((flags and 2) != 0) {
            hdr.u32()
            Cursor(zstdDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }
        val useShared = (flags and 1) != 0
        val hasElast = (flags and 4) != 0

        val fontId = c.str()
        val scriptCode = c.str()
        val sha = c.str()
        val uniqCount = c.u32()
        val ayahCount = c.u32()

        val uniqueWords = ArrayList<MidadUniqueWord>(uniqCount)
        for (i in 0 until uniqCount) {
            val text = if (useShared) {
                val sIdx = c.varint()
                sharedStrings?.getOrNull(sIdx) ?: ""
            } else {
                c.str()
            }
            val adv = c.zigzag() * invQ
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            val elast = if (hasElast) c.u8() else 0
            val ss01Alt = if (hasElast) c.varint() else 0
            val stepCount = c.varint()
            val steps = ArrayList<MidadGlyphStep>(stepCount)
            for (s in 0 until stepCount) {
                steps.add(
                    MidadGlyphStep(
                        c.varint(),
                        c.zigzag() * invQ,
                        c.zigzag() * invQ,
                        c.zigzag() * invQ,
                        c.varint(),
                        c.varint(),
                        c.u8(),
                        c.u8(),
                    )
                )
            }
            uniqueWords.add(MidadUniqueWord(text, adv, x0, y0, x1, y1, steps, elast, ss01Alt))
        }

        val ayahs = ArrayList<MidadAyahRun>(ayahCount)
        for (i in 0 until ayahCount) {
            val surah = c.u16()
            val ayah = c.u16()
            val tokCount = c.varint()
            val tokens = ArrayList<MidadAyahToken>(tokCount)
            for (t in 0 until tokCount) {
                val uIdx = c.varint()
                val tm = c.u8()
                tokens.add(MidadAyahToken(uIdx, MidadTokenType.fromCode(tm and 7), (tm ushr 3) and 0x1F))
            }
            ayahs.add(MidadAyahRun(surah, ayah, tokens))
        }
        return MidadWordRunPack(quant, fontId, scriptCode, sha, uniqueWords, ayahs)
    }

    fun decodeMar3(
        bytes: ByteArray,
        sharedStrings: List<String>? = null,
        mst2: MidadScriptTable? = null,
        mst2Resolver: ((String) -> MidadScriptTable?)? = null,
    ): MidadWordRunPack {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAR3") { "Expected MAR3, got $magic" }
        val version = hdr.u16()
        require(version == 3) { "Unsupported MAR3 version $version" }
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val useShared = (flags and 1) != 0
        val isComp = (flags and 2) != 0
        val hasElast = (flags and 4) != 0
        val omitToks = (flags and 8) != 0
        val c = if (isComp) {
            hdr.u32()
            Cursor(zstdDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }

        val fontId = c.str()
        val scriptCode = c.str()
        val sha = c.str()
        val uniqCnt = c.u32()
        val ayahCnt = c.u32()

        val resolvedMst2 = mst2 ?: if ((useShared || omitToks) && sharedStrings == null) {
            mst2Resolver?.invoke(scriptCode)
                ?: loadBundledMst2Platform(scriptCode)?.let { decodeMst2(it) }
        } else {
            null
        }
        val strs = sharedStrings ?: resolvedMst2?.strings
        val sIdxs = if (useShared) IntArray(uniqCnt) { c.varint() } else null
        val texts = if (useShared) {
            Array(uniqCnt) { i -> strs?.getOrNull(sIdxs!![i]) ?: "" }
        } else {
            Array(uniqCnt) { c.str() }
        }

        val advs = FloatArray(uniqCnt) { c.zigzag() * invQ }
        val bbs = Array(uniqCnt) { FloatArray(4) }
        for (bi in 0 until 4) {
            for (i in 0 until uniqCnt) bbs[i][bi] = c.zigzag() * invQ
        }
        val elasts = if (hasElast) IntArray(uniqCnt) { c.u8() } else IntArray(uniqCnt)
        val ss01s = if (hasElast) IntArray(uniqCnt) { c.varint() } else IntArray(uniqCnt)

        val uniqueWords = ArrayList<MidadUniqueWord>(uniqCnt)
        val idxByStr = if (omitToks) HashMap<Int, Int>(uniqCnt) else null
        for (i in 0 until uniqCnt) {
            val sc = c.varint()
            val steps = ArrayList<MidadGlyphStep>(sc)
            for (s in 0 until sc) {
                val gid = c.varint()
                val m = c.u8()
                val xa = if ((m and 1) != 0) c.zigzag() * invQ else 0f
                val xo = if ((m and 2) != 0) c.zigzag() * invQ else 0f
                val yo = if ((m and 4) != 0) c.zigzag() * invQ else 0f
                val cs = c.varint()
                val clen = c.varint()
                val clc = c.u8()
                steps.add(MidadGlyphStep(gid, xa, xo, yo, cs, cs + clen, (m ushr 3) and 0x1F, clc))
            }
            if (idxByStr != null && sIdxs != null) {
                val si = sIdxs[i]
                if (si >= 0 && !idxByStr.containsKey(si)) idxByStr[si] = i
            }
            val bb = bbs[i]
            uniqueWords.add(MidadUniqueWord(texts[i], advs[i], bb[0], bb[1], bb[2], bb[3], steps, elasts[i], ss01s[i]))
        }

        val ayahs = ArrayList<MidadAyahRun>(ayahCnt)
        if (!omitToks) {
            for (i in 0 until ayahCnt) {
                val sNo = c.u16()
                val aNo = c.u16()
                val tc = c.varint()
                val tokens = ArrayList<MidadAyahToken>(tc)
                for (t in 0 until tc) {
                    val ui = c.varint()
                    val tm = c.u8()
                    tokens.add(MidadAyahToken(ui, MidadTokenType.fromCode(tm and 7), (tm ushr 3) and 0x1F))
                }
                ayahs.add(MidadAyahRun(sNo, aNo, tokens))
            }
        } else if (resolvedMst2?.skeleton != null && idxByStr != null) {
            for (sk in resolvedMst2.skeleton) {
                val tokens = ArrayList<MidadAyahToken>(sk.tokens.size)
                for (st in sk.tokens) {
                    tokens.add(MidadAyahToken(idxByStr[st.stringIdx] ?: 0, st.tokenType, st.waqfCode))
                }
                ayahs.add(MidadAyahRun(sk.surah, sk.ayah, tokens))
            }
        }

        return MidadWordRunPack(quant, fontId, scriptCode, sha, uniqueWords, ayahs)
    }

    fun decodeMap1(bytes: ByteArray): MidadPage {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[1] == 'A'.code.toByte() && bytes[2] == 'P'.code.toByte()) {
            when (bytes[3].toInt().toChar()) {
                '3' -> return decodeMap3(bytes, null)
                '2' -> return decodeMap2(bytes, null)
            }
        }
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "MAP1") { "Expected MAP1, got $magic" }
        val version = c.u16()
        require(version == 1) { "Unsupported MAP1 version $version" }
        val quant = c.u16()
        val invQ = 1f / quant
        val pageNo = c.u16()
        val pageW = c.f32()
        val pageH = c.f32()
        val lineCount = c.u16()
        val wordCount = c.u16()
        val glyphCount = c.u32()

        val lines = ArrayList<MidadPageLine>(lineCount)
        for (i in 0 until lineCount) {
            val lno = c.u8()
            val ltype = MidadLineType.fromCode(c.u8())
            val centered = c.u8() != 0
            val surah = c.u16()
            val juz = c.u8()
            val hizb = c.u8()
            val inkTop = c.zigzag() * invQ
            val inkBottom = c.zigzag() * invQ
            val cLeft = c.zigzag() * invQ
            val cRight = c.zigzag() * invQ
            val fw = c.varint()
            val wc = c.varint()
            lines.add(MidadPageLine(lno, ltype, centered, surah, juz, hizb, inkTop, inkBottom, cLeft, cRight, fw, wc))
        }

        val words = ArrayList<MidadPageWord>(wordCount)
        for (i in 0 until wordCount) {
            val surah = c.u16()
            val ayah = c.u16()
            val wp = c.u16()
            val tt = MidadTokenType.fromCode(c.u8())
            val text = c.str()
            val x = c.zigzag() * invQ
            val y = c.zigzag() * invQ
            val adv = c.zigzag() * invQ
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            val fg = c.varint()
            val gc = c.varint()
            words.add(MidadPageWord(surah, ayah, wp, tt, text, x, y, adv, x0, y0, x1, y1, fg, gc))
        }

        val glyphs = ArrayList<MidadPlacedGlyph>(glyphCount)
        for (i in 0 until glyphCount) {
            val gIdx = c.varint()
            val x = c.zigzag() * invQ
            val y = c.zigzag() * invQ
            val cs = c.varint()
            val ce = c.varint()
            val flags = c.u8()
            val letters = c.u8()
            glyphs.add(MidadPlacedGlyph(gIdx, x, y, cs, ce, flags, letters))
        }

        return MidadPage(quant, pageNo, pageW, pageH, lines, words, glyphs)
    }

    fun decodeMap2(bytes: ByteArray, runs: MidadWordRunPack? = null): MidadPage {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '3'.code.toByte()) {
            return decodeMap3(bytes, runs)
        }
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAP2") { "Expected MAP2, got $magic" }
        val version = hdr.u16()
        require(version == 2) { "Unsupported MAP2 version $version" }
        val quant = hdr.u16()
        val invQ = 1f / quant
        val pageNo = hdr.u16()
        val flags = hdr.u16()
        val wordRefMode = (flags and 1) != 0
        val hasMarg = (flags and 2) != 0
        val c = if ((flags and 4) != 0) {
            hdr.u32()
            Cursor(zstdDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }

        val pageW = c.f32()
        val pageH = c.f32()
        val lineCount = c.u16()
        val wordCount = c.u32()
        val glyphCount = c.u32()
        val margCount = c.u16()

        val lines = ArrayList<MidadPageLine>(lineCount)
        for (i in 0 until lineCount) {
            val lno = c.u8()
            val ltype = MidadLineType.fromCode(c.u8())
            val centered = c.u8() != 0
            val surah = c.u16()
            val juz = c.u8()
            val hizb = c.u8()
            val inkTop = c.zigzag() * invQ
            val inkBottom = c.zigzag() * invQ
            val cLeft = c.zigzag() * invQ
            val cRight = c.zigzag() * invQ
            val fw = c.varint()
            val wc = c.varint()
            val topSky = FloatArray(16) { inkTop + c.zigzag() * invQ }
            val botSky = FloatArray(16) { inkBottom + c.zigzag() * invQ }
            lines.add(MidadPageLine(lno, ltype, centered, surah, juz, hizb, inkTop, inkBottom, cLeft, cRight, fw, wc, topSky, botSky))
        }

        val words = ArrayList<MidadPageWord>(wordCount)
        val glyphs = ArrayList<MidadPlacedGlyph>(if (wordRefMode) wordCount * 6 else glyphCount)
        val uwords = runs?.uniqueWords

        for (i in 0 until wordCount) {
            val surah = c.u16()
            val ayah = c.u16()
            val wp = c.u16()
            val tmeta = c.u8()
            val tt = MidadTokenType.fromCode(tmeta and 7)
            val waqf = (tmeta ushr 3) and 0x1F
            val wx = c.zigzag() * invQ
            val wy = c.zigzag() * invQ

            if (wordRefMode) {
                val vIdx = c.varint()
                val sx = c.u16() / 1000f
                val uw = uwords?.getOrNull(vIdx)
                if (uw != null) {
                    val fg = glyphs.size
                    var penX = wx
                    for (st in uw.steps) {
                        glyphs.add(
                            MidadPlacedGlyph(
                                st.glyphIdx,
                                penX + st.xOffset * sx,
                                wy - st.yOffset,
                                st.charStart,
                                st.charEnd,
                                st.flags,
                                st.clusterLetterCount,
                            )
                        )
                        penX += st.xAdvance * sx
                    }
                    words.add(
                        MidadPageWord(
                            surah, ayah, wp, tt, uw.text, wx, wy, uw.advance * sx,
                            wx + uw.minX * sx, wy + uw.minY, wx + uw.maxX * sx, wy + uw.maxY,
                            fg, glyphs.size - fg, waqf,
                        )
                    )
                } else {
                    words.add(MidadPageWord(surah, ayah, wp, tt, "", wx, wy, 0f, wx, wy, wx, wy, 0, 0, waqf))
                }
            } else {
                val text = c.str()
                val adv = c.zigzag() * invQ
                val x0 = c.zigzag() * invQ
                val y0 = c.zigzag() * invQ
                val x1 = c.zigzag() * invQ
                val y1 = c.zigzag() * invQ
                val fg = c.varint()
                val gc = c.varint()
                words.add(MidadPageWord(surah, ayah, wp, tt, text, wx, wy, adv, x0, y0, x1, y1, fg, gc, waqf))
            }
        }

        if (!wordRefMode) {
            for (i in 0 until glyphCount) {
                glyphs.add(
                    MidadPlacedGlyph(
                        c.varint(),
                        c.zigzag() * invQ,
                        c.zigzag() * invQ,
                        c.varint(),
                        c.varint(),
                        c.u8(),
                        c.u8(),
                    )
                )
            }
        }

        val marginalia = if (hasMarg || margCount > 0) {
            ArrayList<MidadMarginalia>(margCount).apply {
                for (i in 0 until margCount) {
                    add(MidadMarginalia(c.u8(), c.u16(), c.u8(), c.u8(), c.u16(), c.u16()))
                }
            }
        } else {
            emptyList()
        }

        return MidadPage(quant, pageNo, pageW, pageH, lines, words, glyphs, marginalia)
    }

    fun decodeMap3(bytes: ByteArray, runs: MidadWordRunPack? = null): MidadPage {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAP3") { "Expected MAP3, got $magic" }
        val version = hdr.u16()
        require(version == 3) { "Unsupported MAP3 version $version" }
        val quant = hdr.u16()
        val invQ = 1f / quant
        val pageNo = hdr.u16()
        val flags = hdr.u16()
        val wordRefMode = (flags and 1) != 0
        val hasMarg = (flags and 2) != 0
        val c = if ((flags and 4) != 0) {
            hdr.u32()
            Cursor(zstdDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }

        val pageW = c.f32()
        val pageH = c.f32()
        val lcnt = c.u16()
        val wcnt = c.u32()
        val gcnt = c.u32()
        val mcnt = c.u16()

        val lNos = IntArray(lcnt) { c.u8() }
        val lTypes = IntArray(lcnt) { c.u8() }
        val lCents = BooleanArray(lcnt) { c.u8() != 0 }
        val lSnos = IntArray(lcnt) { c.u16() }
        val lJuz = IntArray(lcnt) { c.u8() }
        val lHzb = IntArray(lcnt) { c.u8() }
        val lIts = FloatArray(lcnt) { c.zigzag() * invQ }
        val lIbs = FloatArray(lcnt) { c.zigzag() * invQ }
        val lCls = FloatArray(lcnt) { c.zigzag() * invQ }
        val lCrs = FloatArray(lcnt) { c.zigzag() * invQ }
        val lWcs = IntArray(lcnt) { c.varint() }
        val lTops = Array(lcnt) { i -> FloatArray(16) { lIts[i] + c.zigzag() * invQ } }
        val lBots = Array(lcnt) { i -> FloatArray(16) { lIbs[i] + c.zigzag() * invQ } }

        val lines = ArrayList<MidadPageLine>(lcnt)
        var fwCur = 0
        for (i in 0 until lcnt) {
            lines.add(
                MidadPageLine(
                    lNos[i], MidadLineType.fromCode(lTypes[i]), lCents[i],
                    lSnos[i], lJuz[i], lHzb[i], lIts[i], lIbs[i], lCls[i], lCrs[i],
                    fwCur, lWcs[i], lTops[i], lBots[i],
                )
            )
            fwCur += lWcs[i]
        }

        val aids = IntArray(wcnt)
        var curAid = 0
        for (i in 0 until wcnt) {
            curAid += c.zigzag()
            aids[i] = curAid
        }
        val wPos = IntArray(wcnt) { c.u16() }
        val wMeta = IntArray(wcnt) { c.u8() }
        val wXs = FloatArray(wcnt)
        var curQ = 0
        for (i in 0 until wcnt) {
            curQ += c.zigzag()
            wXs[i] = curQ * invQ
        }
        val wYs = FloatArray(wcnt)
        curQ = 0
        for (i in 0 until wcnt) {
            curQ += c.zigzag()
            wYs[i] = curQ * invQ
        }

        val words = ArrayList<MidadPageWord>(wcnt)
        val glyphs = ArrayList<MidadPlacedGlyph>(if (wordRefMode) wcnt * 6 else gcnt)
        val uwords = if (wordRefMode) runs?.uniqueWords else null

        if (wordRefMode) {
            val vidxs = IntArray(wcnt) { c.varint() }
            val sxs = FloatArray(wcnt) { (1000 + c.zigzag()) / 1000f }
            for (i in 0 until wcnt) {
                val aid = aids[i]
                val sNo = aid / 1000
                val aNo = aid % 1000
                val wp = wPos[i]
                val tm = wMeta[i]
                val tt = MidadTokenType.fromCode(tm and 7)
                val waqf = (tm ushr 3) and 0x1F
                val wx = wXs[i]
                val wy = wYs[i]
                val uw = uwords?.getOrNull(vidxs[i])
                if (uw != null) {
                    val sx = sxs[i]
                    val fg = glyphs.size
                    var penX = wx
                    for (st in uw.steps) {
                        glyphs.add(
                            MidadPlacedGlyph(
                                st.glyphIdx,
                                penX + st.xOffset * sx,
                                wy - st.yOffset,
                                st.charStart,
                                st.charEnd,
                                st.flags,
                                st.clusterLetterCount,
                            )
                        )
                        penX += st.xAdvance * sx
                    }
                    words.add(
                        MidadPageWord(
                            sNo, aNo, wp, tt, uw.text, wx, wy, uw.advance * sx,
                            wx + uw.minX * sx, wy + uw.minY, wx + uw.maxX * sx, wy + uw.maxY,
                            fg, glyphs.size - fg, waqf,
                        )
                    )
                } else {
                    words.add(MidadPageWord(sNo, aNo, wp, tt, "", wx, wy, 0f, wx, wy, wx, wy, 0, 0, waqf))
                }
            }
        } else {
            val texts = Array(wcnt) { c.str() }
            val advs = FloatArray(wcnt) { c.zigzag() * invQ }
            val wbbs = Array(wcnt) { FloatArray(4) }
            for (bi in 0 until 4) {
                for (i in 0 until wcnt) wbbs[i][bi] = c.zigzag() * invQ
            }
            val gcs = IntArray(wcnt) { c.varint() }
            var fgC = 0
            for (i in 0 until wcnt) {
                val aid = aids[i]
                val tm = wMeta[i]
                val bb = wbbs[i]
                words.add(
                    MidadPageWord(
                        aid / 1000, aid % 1000, wPos[i], MidadTokenType.fromCode(tm and 7),
                        texts[i], wXs[i], wYs[i], advs[i], bb[0], bb[1], bb[2], bb[3],
                        fgC, gcs[i], (tm ushr 3) and 0x1F,
                    )
                )
                fgC += gcs[i]
            }
            val ggids = IntArray(gcnt) { c.varint() }
            val gxs = FloatArray(gcnt)
            curQ = 0
            for (i in 0 until gcnt) {
                curQ += c.zigzag()
                gxs[i] = curQ * invQ
            }
            val gys = FloatArray(gcnt)
            curQ = 0
            for (i in 0 until gcnt) {
                curQ += c.zigzag()
                gys[i] = curQ * invQ
            }
            val gcss = IntArray(gcnt) { c.varint() }
            val gclens = IntArray(gcnt) { c.varint() }
            val gflags = IntArray(gcnt) { c.u8() }
            val gclcs = IntArray(gcnt) { c.u8() }
            for (k in 0 until gcnt) {
                glyphs.add(MidadPlacedGlyph(ggids[k], gxs[k], gys[k], gcss[k], gcss[k] + gclens[k], gflags[k], gclcs[k]))
            }
        }

        val marginalia = if (hasMarg || mcnt > 0) {
            ArrayList<MidadMarginalia>(mcnt).apply {
                for (i in 0 until mcnt) {
                    add(MidadMarginalia(c.u8(), c.u16(), c.u8(), c.u8(), c.u16(), c.u16()))
                }
            }
        } else {
            emptyList()
        }
        return MidadPage(quant, pageNo, pageW, pageH, lines, words, glyphs, marginalia)
    }

    fun decodeMjuz(bytes: ByteArray, dictBytes: ByteArray? = null): MidadJuzArchive {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MJUZ") { "Expected MJUZ, got $magic" }
        val ver = hdr.u16()
        if (ver == 4) {
            val flags = hdr.u8()
            hdr.u32() // rawLen
            val usesDict = (flags and 1) != 0
            val br = Cursor(zstdDecompressWithDictPlatform(hdr.rest(), if (usesDict) dictBytes else null))
            val juzNo = br.u16()
            val atomQuant = br.u16()
            val invQ = 1f / atomQuant
            val localCnt = br.u32()
            val localBank = if (localCnt > 0) {
                val kinds = ByteArray(localCnt) { br.u8().toByte() }
                val winds = ByteArray(localCnt) { br.u8().toByte() }
                val minX = FloatArray(localCnt)
                val minY = FloatArray(localCnt)
                val maxX = FloatArray(localCnt)
                val maxY = FloatArray(localCnt)
                for (i in 0 until localCnt) minX[i] = br.zigzag() * invQ
                for (i in 0 until localCnt) minY[i] = br.zigzag() * invQ
                for (i in 0 until localCnt) maxX[i] = br.zigzag() * invQ
                for (i in 0 until localCnt) maxY[i] = br.zigzag() * invQ
                br.readMtx3AtomBank(localCnt, atomQuant, kinds, winds, minX, minY, maxX, maxY)
            } else {
                MidadAtomBank.EMPTY
            }
            val cnt = br.u16()
            val pnos = IntArray(cnt) { br.u16() }
            val mpLens = IntArray(cnt)
            val mgLens = IntArray(cnt)
            val qvlLens = IntArray(cnt)
            for (i in 0 until cnt) {
                mpLens[i] = br.u32()
                mgLens[i] = br.u32()
                qvlLens[i] = br.u32()
            }
            val pages = HashMap<Int, Pair<ByteArray, ByteArray>>(cnt)
            val qvlPages = HashMap<Int, ByteArray>(cnt)
            val rawBuf = br.rest()
            var off = 0
            for (i in 0 until cnt) {
                val ml = mpLens[i]
                val gl = mgLens[i]
                val ql = qvlLens[i]
                val mpBytes = rawBuf.copyOfRange(off, off + ml); off += ml
                val mgBytes = rawBuf.copyOfRange(off, off + gl); off += gl
                pages[pnos[i]] = mpBytes to mgBytes
                if (ql > 0) {
                    qvlPages[pnos[i]] = rawBuf.copyOfRange(off, off + ql)
                    off += ql
                }
            }
            return MidadJuzArchive(juzNo, pages, qvlPages, localBank)
        }

        val br = Cursor(zstdDecompressPlatform(hdr.rest()))
        val juzNo = br.u16()
        val cnt = br.u16()
        val pnos = IntArray(cnt) { br.u16() }
        val mpLens = IntArray(cnt)
        val mgLens = IntArray(cnt)
        for (i in 0 until cnt) {
            mpLens[i] = br.u32()
            mgLens[i] = br.u32()
        }
        val pages = HashMap<Int, Pair<ByteArray, ByteArray>>(cnt)
        val rawBuf = br.rest()
        var off = 0
        for (i in 0 until cnt) {
            val ml = mpLens[i]
            val gl = mgLens[i]
            val mpBytes = rawBuf.copyOfRange(off, off + ml)
            off += ml
            val mgBytes = rawBuf.copyOfRange(off, off + gl)
            off += gl
            pages[pnos[i]] = mpBytes to mgBytes
        }
        return MidadJuzArchive(juzNo, pages)
    }

    fun decodeMas1(bytes: ByteArray): MidadTajweedPack {
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "MAS1") { "Expected MAS1, got $magic" }
        val version = c.u16()
        require(version == 1) { "Unsupported MAS1 version $version" }
        val scriptCode = c.str()
        val sha = c.str()
        val count = c.u32()
        val map = HashMap<WordKeyPacked, List<MidadTajweedSpan>>(count)
        for (i in 0 until count) {
            val surah = c.u16()
            val ayah = c.u16()
            val wp = c.u16()
            val sc = c.u8()
            val list = ArrayList<MidadTajweedSpan>(sc)
            for (j in 0 until sc) {
                val cs = c.varint()
                val ce = c.varint()
                val rid = c.u8()
                list.add(MidadTajweedSpan(cs, ce, rid))
            }
            map[WordKeyPacked.of(surah, ayah, wp)] = list
        }
        return MidadTajweedPack(scriptCode, sha, map)
    }

    fun decodeQvo2(bytes: ByteArray): MidadChromePack {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "QVO2") { "Expected QVO2, got $magic" }
        hdr.u16()
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val c = if ((flags and 2) != 0) Cursor(zstdDecompressPlatform(hdr.rest())) else hdr
        val cnt = c.u32()
        val items = ArrayList<MidadChromeItem>(cnt)
        for (i in 0 until cnt) {
            val key = c.str()
            val kind = c.u8()
            val x0 = c.zigzag() * invQ
            val y0 = c.zigzag() * invQ
            val x1 = c.zigzag() * invQ
            val y1 = c.zigzag() * invQ
            items.add(MidadChromeItem(key, kind, c.readMtxPath(quant, x0, y0, x1, y1)))
        }
        return MidadChromePack(quant, items)
    }

    fun decodeMat1(bytes: ByteArray): MidadAudioTimingsPack {
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "MAT1") { "Expected MAT1, got $magic" }
        c.u16()
        val reciter = c.str()
        val nVerses = c.u32()
        val verses = ArrayList<MidadVerseTiming>(nVerses)
        for (i in 0 until nVerses) {
            val s = c.u16()
            val a = c.u16()
            val vStart = c.varint()
            val vEnd = vStart + c.varint()
            val nSegs = c.varint()
            val segs = ArrayList<MidadWordTimingSegment>(nSegs)
            var prev = vStart
            for (k in 0 until nSegs) {
                val wp = c.varint()
                val ss = prev + c.zigzag()
                val ee = ss + c.varint()
                segs.add(MidadWordTimingSegment(wp, ss, ee))
                prev = ee
            }
            verses.add(MidadVerseTiming(s, a, vStart, vEnd, segs))
        }
        return MidadAudioTimingsPack(reciter, verses)
    }

    fun decodeMrm1(bytes: ByteArray): MidadStudyPack {
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "MRM1") { "Expected MRM1, got $magic" }
        c.u16()
        val nRoots = c.u32()
        val roots = ArrayList<String>(nRoots)
        for (i in 0 until nRoots) roots.add(c.str())

        val nWordRoots = c.u32()
        val wordRoots = HashMap<Long, Int>(nWordRoots)
        var prevAid = 0
        for (i in 0 until nWordRoots) {
            val aid = prevAid + c.zigzag()
            prevAid = aid
            val wp = c.u16()
            val ridx = c.varint()
            wordRoots[WordKeyPacked.of(aid / 1000, aid % 1000, wp).packed] = ridx
        }

        val nMut = c.u32()
        val mut = ArrayList<MidadMutashabihatGroup>(nMut)
        for (i in 0 until nMut) {
            val pid = c.varint()
            val ans = c.u16()
            val ana = c.u16()
            val noccs = c.varint()
            val occs = ArrayList<MidadMutashabihatOcc>(noccs)
            for (k in 0 until noccs) {
                occs.add(MidadMutashabihatOcc(c.u16(), c.u16(), c.u16(), c.u16()))
            }
            mut.add(MidadMutashabihatGroup(pid, ans, ana, occs))
        }

        val nRiw = c.u16()
        val diffs = HashMap<String, Map<Long, Int>>(nRiw)
        for (r in 0 until nRiw) {
            val rc = c.str()
            val nd = c.u32()
            val mapR = HashMap<Long, Int>(nd)
            for (k in 0 until nd) {
                val s = c.u16()
                val a = c.u16()
                val wp = c.u16()
                val dk = c.u8()
                mapR[WordKeyPacked.of(s, a, wp).packed] = dk
            }
            diffs[rc] = mapR
        }

        return MidadStudyPack(roots, wordRoots, mut, diffs)
    }

    fun decodeSlg1(bytes: ByteArray): MidadSlugBuffer {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "SLG1") { "Expected SLG1, got $magic" }
        hdr.u16()
        val flags = hdr.u16()
        val c = if ((flags and 2) != 0) Cursor(zstdDecompressPlatform(hdr.rest())) else hdr

        val nAtoms = c.u32()
        val nCurves = c.u32()
        val nBands = c.u32()
        val nRefs = c.u32()

        val atoms = ArrayList<MidadSlugAtomDesc>(nAtoms)
        for (i in 0 until nAtoms) {
            atoms.add(MidadSlugAtomDesc(c.f32(), c.f32(), c.u8(), c.u8(), c.u32(), c.u32()))
        }
        val bStarts = IntArray(nBands)
        val bCounts = IntArray(nBands)
        for (i in 0 until nBands) {
            bStarts[i] = c.u32()
            bCounts[i] = c.u16()
        }
        val curveFloats = FloatArray(nCurves * 6)
        for (i in curveFloats.indices) curveFloats[i] = c.f32()
        val refs = IntArray(nRefs) { c.u32() }

        return MidadSlugBuffer(atoms, bStarts, bCounts, curveFloats, refs)
    }

    fun decodeQvl4(bytes: ByteArray): List<MidadQvlLetter> {
        val c = Cursor(bytes)
        val magic = c.magic()
        require(magic == "QVL4") { "Expected QVL4, got $magic" }
        val ver = c.u16()
        require(ver == 1) { "Unsupported QVL4 version $ver" }
        val quant = c.u16()
        val invQ = 1f / quant
        c.u16() // pageNo
        val n = c.u32()
        if (n == 0) return emptyList()
        val widxs = IntArray(n)
        var cw = 0
        for (i in 0 until n) {
            cw += c.zigzag()
            widxs[i] = cw
        }
        val css = IntArray(n) { c.u8() }
        val cls = IntArray(n) { c.u8() }
        val cps = IntArray(n) { c.u16() }
        val x0s = FloatArray(n)
        var cx = 0
        for (i in 0 until n) {
            cx += c.zigzag()
            x0s[i] = cx * invQ
        }
        val y0s = FloatArray(n)
        var cy = 0
        for (i in 0 until n) {
            cy += c.zigzag()
            y0s[i] = cy * invQ
        }
        val ws = FloatArray(n) { c.zigzag() * invQ }
        val hs = FloatArray(n) { c.zigzag() * invQ }
        return ArrayList<MidadQvlLetter>(n).apply {
            for (i in 0 until n) {
                add(MidadQvlLetter(widxs[i], css[i], cls[i], cps[i], x0s[i], y0s[i], x0s[i] + ws[i], y0s[i] + hs[i]))
            }
        }
    }

    fun decodeMatx(bytes: ByteArray): MidadSearchIndex {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MATX") { "Expected MATX, got $magic" }
        require(hdr.u16() == 1) { "Unsupported MATX version" }
        hdr.u32() // rawLen
        val c = Cursor(zstdDecompressPlatform(hdr.rest()))
        val n = c.u16()
        val surahs = IntArray(n)
        val ayahs = IntArray(n)
        val pages = IntArray(n)
        val wcs = IntArray(n)
        for (i in 0 until n) {
            surahs[i] = c.u16()
            ayahs[i] = c.u16()
            pages[i] = c.u16()
            wcs[i] = c.u16()
        }
        val texts = Array(n) { c.str() }
        val nRoots = c.u32()
        val roots = HashMap<String, IntArray>(nRoots)
        for (r in 0 until nRoots) {
            val rStr = c.str()
            val cnt = c.varint()
            val postings = IntArray(cnt)
            var prev = 0
            for (k in 0 until cnt) {
                prev += c.varint()
                postings[k] = prev
            }
            roots[rStr] = postings
        }
        return MidadSearchIndex(surahs, ayahs, pages, wcs, texts, roots)
    }

    fun decodeMwbw(bytes: ByteArray): MidadWordByWordPack {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MWBW") { "Expected MWBW, got $magic" }
        require(hdr.u16() == 1) { "Unsupported MWBW version" }
        hdr.u32() // rawLen
        val c = Cursor(zstdDecompressPlatform(hdr.rest()))
        val lang = c.str()
        val ng = c.varint()
        val glosses = Array(ng) { c.str() }
        val nt = c.varint()
        val translits = Array(nt) { c.str() }
        val na = c.u16()
        val aids = IntArray(na)
        val starts = IntArray(na)
        val counts = IntArray(na)
        var prevAid = 0
        var totWords = 0
        for (i in 0 until na) {
            prevAid += c.zigzag()
            aids[i] = prevAid
            starts[i] = totWords
            val wc = c.u16()
            counts[i] = wc
            totWords += wc
        }
        val wG = IntArray(totWords)
        val wT = IntArray(totWords)
        for (k in 0 until totWords) {
            wG[k] = c.varint()
            wT[k] = c.varint()
        }
        return MidadWordByWordPack(lang, glosses, translits, aids, starts, counts, wG, wT)
    }

    fun decodeMag5(
        bytes: ByteArray,
        sharedAtoms: List<MidadAtom>? = null,
        sharedBank: MidadAtomBank? = null,
        localBank: MidadAtomBank? = null,
        eagerReconstruct: Boolean = false,
    ): MidadGlyphTable {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MAG5") { "Expected MAG5, got $magic" }
        val version = hdr.u16()
        require(version == 5) { "Unsupported MAG5 version $version" }
        val flags = hdr.u16()
        val quant = hdr.u16()
        val invQ = 1f / quant
        val hasSclx = (flags and 1) != 0
        val isComp = (flags and 2) != 0
        val hasAffine = (flags and 8) != 0
        val c = if (isComp) {
            hdr.u32()
            Cursor(brotliDecompressPlatform(hdr.rest()))
        } else {
            hdr
        }

        val upem = c.f32()
        val ascender = c.f32()
        val descender = c.f32()
        val atomCnt = c.u32()
        val glyphCnt = c.u32()
        val cutCnt = c.u32()

        val activeLocalBank: MidadAtomBank? = if (atomCnt > 0) {
            val aKinds = ByteArray(atomCnt) { c.u8().toByte() }
            val aWinds = ByteArray(atomCnt) { c.u8().toByte() }
            val minX = FloatArray(atomCnt)
            val minY = FloatArray(atomCnt)
            val maxX = FloatArray(atomCnt)
            val maxY = FloatArray(atomCnt)
            for (i in 0 until atomCnt) minX[i] = c.zigzag() * invQ
            for (i in 0 until atomCnt) minY[i] = c.zigzag() * invQ
            for (i in 0 until atomCnt) maxX[i] = c.zigzag() * invQ
            for (i in 0 until atomCnt) maxY[i] = c.zigzag() * invQ
            c.readMtx5AtomBank(atomCnt, quant, aKinds, aWinds, minX, minY, maxX, maxY)
        } else {
            localBank
        }

        val glyphs = ArrayList<MidadGlyph>(glyphCnt)
        if (glyphCnt > 0) {
            val gids = IntArray(glyphCnt)
            var curGid = 0
            for (i in 0 until glyphCnt) {
                curGid += c.zigzag()
                gids[i] = curGid
            }
            val vtags = IntArray(glyphCnt) { c.u16() }
            val gBbs = Array(glyphCnt) { FloatArray(4) }
            for (bi in 0 until 4) {
                for (i in 0 until glyphCnt) gBbs[i][bi] = c.zigzag() * invQ
            }

            val refCounts = IntArray(glyphCnt) { c.varint() }
            var totRefs = 0
            for (rc in refCounts) totRefs += rc
            val rawIds = IntArray(totRefs) { c.varint() }
            val rawOx = FloatArray(totRefs) { c.zigzag() * invQ }
            val rawOy = FloatArray(totRefs) { c.zigzag() * invQ }
            val rawSx = if (hasAffine) FloatArray(totRefs) { (1000 + c.zigzag()) / 1000f } else FloatArray(totRefs) { 1f }
            val rawSy = if (hasAffine) FloatArray(totRefs) { (1000 + c.zigzag()) / 1000f } else FloatArray(totRefs) { 1f }

            val sclxDeltas = arrayOfNulls<MidadSclxDeltas>(glyphCnt)
            if (hasSclx) {
                val sflags = IntArray(glyphCnt) { c.u8() }
                for (i in 0 until glyphCnt) {
                    if (sflags[i] != 0) {
                        val a50 = c.zigzag() * invQ
                        val a100 = c.zigzag() * invQ
                        val a200 = c.zigzag() * invQ
                        val nPts = c.varint()
                        val d50 = FloatArray(nPts * 2) { c.zigzag() * invQ }
                        val d200 = FloatArray(nPts * 2) { c.zigzag() * invQ }
                        sclxDeltas[i] = MidadSclxDeltas(a50, a100, a200, d50, d200)
                    }
                }
            }

            var refCur = 0
            for (i in 0 until glyphCnt) {
                val rc = refCounts[i]
                val refs = ArrayList<MidadAtomRef>(rc)
                for (r in 0 until rc) {
                    val rv = rawIds[refCur]
                    refs.add(MidadAtomRef(rv ushr 1, rawOx[refCur], rawOy[refCur], (rv and 1) != 0, rawSx[refCur], rawSy[refCur]))
                    refCur++
                }
                val bb = gBbs[i]
                val sd = sclxDeltas[i]
                if (eagerReconstruct || sd != null) {
                    val combined = combineAtomPathsFromBanks(refs, activeLocalBank, sharedBank, null, sharedAtoms, bb[0], bb[1], bb[2], bb[3])
                    glyphs.add(MidadGlyph(gids[i], vtags[i], combined, refs, sd, bb[0], bb[1], bb[2], bb[3]))
                } else {
                    glyphs.add(
                        MidadGlyph(
                            nativeGid = gids[i],
                            variantTag = vtags[i],
                            initialPath = null,
                            atomRefs = refs,
                            sclxDeltas = null,
                            minX = bb[0],
                            minY = bb[1],
                            maxX = bb[2],
                            maxY = bb[3],
                            lazyPathBuilder = {
                                combineAtomPathsFromBanks(refs, activeLocalBank, sharedBank, null, sharedAtoms, bb[0], bb[1], bb[2], bb[3])
                            },
                        )
                    )
                }
            }
        }

        val cutLigatures = HashMap<Long, List<MidadPathData>>(cutCnt)
        if (cutCnt > 0) {
            val cgIdxs = IntArray(cutCnt) { c.varint() }
            val pCnts = IntArray(cutCnt) { c.u8() }
            var totP = 0
            for (pc in pCnts) totP += pc
            val pBbs = Array(totP) { FloatArray(4) }
            for (bi in 0 until 4) {
                for (i in 0 until totP) pBbs[i][bi] = c.zigzag() * invQ
            }
            val pPaths = c.readMtx5Plane(totP, quant, pBbs)
            var pCur = 0
            for (ci in 0 until cutCnt) {
                val pc = pCnts[ci]
                val list = ArrayList<MidadPathData>(pc)
                for (k in 0 until pc) list.add(pPaths[pCur++])
                cutLigatures[MidadGlyphTable.cutKey(cgIdxs[ci], pc)] = list
            }
        }

        return MidadGlyphTable(
            quant = quant,
            unitsPerEm = upem,
            ascender = ascender,
            descender = descender,
            glyphs = glyphs,
            cutLigatures = cutLigatures,
            atoms = emptyList(),
            sharedAtoms = sharedAtoms.orEmpty(),
            atomBank = activeLocalBank,
            sharedAtomBank = sharedBank,
        )
    }

    private fun decodeMarSliceUncompressed(bytes: ByteArray): MidadWordRunPack {
        val c = Cursor(bytes)
        val quant = c.u16()
        val invQ = 1f / quant
        val uniqCnt = c.u32()
        val texts = Array(uniqCnt) { c.str() }
        val uMinX = FloatArray(uniqCnt) { c.zigzag() * invQ }
        val uMinY = FloatArray(uniqCnt) { c.zigzag() * invQ }
        val uMaxX = FloatArray(uniqCnt) { c.zigzag() * invQ }
        val uMaxY = FloatArray(uniqCnt) { c.zigzag() * invQ }
        val advs = FloatArray(uniqCnt) { c.zigzag() * invQ }
        val elasts = IntArray(uniqCnt) { c.u8() }
        val stepCnts = IntArray(uniqCnt) { c.varint() }
        var totSteps = 0
        for (sc in stepCnts) totSteps += sc
        val masks = IntArray(totSteps) { c.u8() }
        val gids = IntArray(totSteps)
        var pgid = 0
        for (k in 0 until totSteps) {
            pgid += c.zigzag()
            gids[k] = pgid
        }
        val xAdvs = FloatArray(totSteps)
        for (k in 0 until totSteps) if ((masks[k] and 1) != 0) xAdvs[k] = c.zigzag() * invQ
        val xOffs = FloatArray(totSteps)
        for (k in 0 until totSteps) if ((masks[k] and 2) != 0) xOffs[k] = c.zigzag() * invQ
        val yOffs = FloatArray(totSteps)
        for (k in 0 until totSteps) if ((masks[k] and 4) != 0) yOffs[k] = c.zigzag() * invQ
        val cStarts = IntArray(totSteps) { c.u8() }
        val cLens = IntArray(totSteps) { c.u8() }
        val clCounts = IntArray(totSteps) { c.u8() }

        val uwords = ArrayList<MidadUniqueWord>(uniqCnt)
        var sCur = 0
        for (i in 0 until uniqCnt) {
            val sc = stepCnts[i]
            val steps = ArrayList<MidadGlyphStep>(sc)
            for (k in 0 until sc) {
                val flags = (masks[sCur] ushr 3) and 0x1F
                steps.add(
                    MidadGlyphStep(
                        glyphIdx = gids[sCur],
                        xAdvance = xAdvs[sCur],
                        xOffset = xOffs[sCur],
                        yOffset = yOffs[sCur],
                        charStart = cStarts[sCur],
                        charEnd = cStarts[sCur] + cLens[sCur],
                        flags = flags,
                        clusterLetterCount = clCounts[sCur],
                    )
                )
                sCur++
            }
            uwords.add(
                MidadUniqueWord(
                    text = texts[i],
                    advance = advs[i],
                    minX = uMinX[i],
                    minY = uMinY[i],
                    maxX = uMaxX[i],
                    maxY = uMaxY[i],
                    steps = steps,
                    elasticity = elasts[i],
                )
            )
        }
        return MidadWordRunPack(quant, "", "", "", uwords, emptyList())
    }

    private fun decodeMasSliceUncompressed(bytes: ByteArray): MidadTajweedPack {
        val c = Cursor(bytes)
        val n = c.u32()
        val map = HashMap<WordKeyPacked, MutableList<MidadTajweedSpan>>(max(16, n / 2))
        for (i in 0 until n) {
            val s = c.u16()
            val a = c.u16()
            val wp = c.u8()
            val cs = c.u8()
            val ce = c.u8()
            val rid = c.u8()
            val wk = WordKeyPacked.of(s, a, wp)
            map.getOrPut(wk) { ArrayList(2) }.add(MidadTajweedSpan(cs, ce, rid))
        }
        return MidadTajweedPack("", "", map)
    }

    fun decodeMblk5(bytes: ByteArray): MidadBlockArchive {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MBLK") { "Expected MBLK, got $magic" }
        val ver = hdr.u16()
        require(ver == 5) { "Unsupported MBLK version $ver" }
        val flags = hdr.u8()
        hdr.u32() // rawLen
        val c = if ((flags and 1) != 0) Cursor(brotliDecompressPlatform(hdr.rest())) else hdr

        val blockIdx = c.u16()
        val editionClass = c.u8()
        val atomQuant = c.u16()
        val invQ = 1f / atomQuant
        val localCnt = c.u32()
        val localBank = if (localCnt > 0) {
            val kinds = ByteArray(localCnt) { c.u8().toByte() }
            val winds = ByteArray(localCnt) { c.u8().toByte() }
            val minX = FloatArray(localCnt)
            val minY = FloatArray(localCnt)
            val maxX = FloatArray(localCnt)
            val maxY = FloatArray(localCnt)
            for (i in 0 until localCnt) minX[i] = c.zigzag() * invQ
            for (i in 0 until localCnt) minY[i] = c.zigzag() * invQ
            for (i in 0 until localCnt) maxX[i] = c.zigzag() * invQ
            for (i in 0 until localCnt) maxY[i] = c.zigzag() * invQ
            c.readMtx5AtomBank(localCnt, atomQuant, kinds, winds, minX, minY, maxX, maxY)
        } else {
            null
        }

        val gmLen = c.u32()
        val gmBytes = c.slice(gmLen)
        val marLen = c.u32()
        val marBytes = c.slice(marLen)
        val spLen = c.u32()
        val spBytes = c.slice(spLen)

        val localGlyphTable = if (gmBytes.isNotEmpty()) decodeMag5(gmBytes, localBank = localBank) else null
        val localRuns = if (marBytes.isNotEmpty()) decodeMarSliceUncompressed(marBytes) else null
        val localSpans = if (spBytes.isNotEmpty()) decodeMasSliceUncompressed(spBytes) else null

        val pCnt = c.u16()
        val pnos = IntArray(pCnt) { c.u16() }
        val mpLens = IntArray(pCnt)
        val mgLens = IntArray(pCnt)
        val qvLens = IntArray(pCnt)
        for (i in 0 until pCnt) {
            mpLens[i] = c.u32()
            mgLens[i] = c.u32()
            qvLens[i] = c.u32()
        }
        val pages = HashMap<Int, Triple<ByteArray, ByteArray, ByteArray>>(pCnt)
        for (i in 0 until pCnt) {
            val mpB = c.slice(mpLens[i])
            val mgB = c.slice(mgLens[i])
            val qvB = c.slice(qvLens[i])
            pages[pnos[i]] = Triple(mpB, mgB, qvB)
        }

        return MidadBlockArchive(
            blockIdx = blockIdx,
            editionClass = editionClass,
            localAtomBank = localGlyphTable?.atomBank ?: localBank,
            localGlyphTable = localGlyphTable,
            localRuns = localRuns,
            localSpans = localSpans,
            pages = pages,
        )
    }

    fun decodeMmor(bytes: ByteArray): MidadMorphPack {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MMOR") { "Expected MMOR, got $magic" }
        require(hdr.u16() == 1) { "Unsupported MMOR version" }
        hdr.u32()
        val c = Cursor(brotliDecompressPlatform(hdr.rest()))
        val ns = c.u32()
        val pool = Array(ns) { c.str() }
        val nr = c.u32()
        val keys = LongArray(nr)
        var pk = 0L
        for (i in 0 until nr) {
            pk += c.varint().toLong()
            val s = (pk ushr 16).toInt()
            val a = ((pk ushr 7) and 0x1FFL).toInt()
            val wp = (pk and 0x7FL).toInt()
            keys[i] = WordKeyPacked.of(s, a, wp).packed
        }
        val tags = IntArray(nr) { c.varint() }
        val roots = IntArray(nr) { c.varint() }
        val lems = IntArray(nr) { c.varint() }
        val feats = IntArray(nr) { c.varint() }
        val entries = HashMap<Long, MidadMorphEntry>(nr)
        for (i in 0 until nr) {
            entries[keys[i]] = MidadMorphEntry(pool[tags[i]], pool[roots[i]], pool[lems[i]], pool[feats[i]])
        }
        return MidadMorphPack(entries)
    }

    fun decodeMtrf(bytes: ByteArray): MidadTafsirPack {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MTRF") { "Expected MTRF, got $magic" }
        require(hdr.u16() == 1) { "Unsupported MTRF version" }
        hdr.u32()
        val c = Cursor(brotliDecompressPlatform(hdr.rest()))
        val slug = c.str()
        val nt = c.u32()
        val texts = Array(nt) { c.str() }
        val nr = c.u32()
        val entries = HashMap<Int, String>(nr)
        for (i in 0 until nr) {
            val s = c.u16()
            val a = c.u16()
            val ti = c.varint()
            entries[s * 1000 + a] = texts[ti]
        }
        return MidadTafsirPack(slug, entries)
    }

    /** Decode feather-light `specimens.mspec` (`MSPC` v1) universal font + Mushaf specimen bundle. */
    fun decodeSpecimens(bytes: ByteArray): MidadSpecimensPack {
        val hdr = Cursor(bytes)
        val magic = hdr.magic()
        require(magic == "MSPC") { "Expected MSPC, got $magic" }
        val ver = hdr.u16()
        require(ver == 1) { "Unsupported MSPC version $ver" }
        val flags = hdr.u8()
        hdr.u32() // rawLen
        val c = if ((flags and 1) != 0) Cursor(brotliDecompressPlatform(hdr.rest())) else hdr

        val count = c.u16()
        val entries = ArrayList<MidadSpecimenEntry>(count)
        for (i in 0 until count) {
            val kind = c.u8()
            val id = c.str()
            val scriptCode = c.str()
            val mapLen = c.u32()
            val mapBytes = c.slice(mapLen)
            val magLen = c.u32()
            val magBytes = c.slice(magLen)
            val page = decodeMap3(mapBytes, runs = null)
            val table = decodeMag5(magBytes)
            entries.add(MidadSpecimenEntry(kind, id, scriptCode, page, table))
        }

        val tajCount = c.u16()
        val tajMap = HashMap<String, MidadTajweedPack>(tajCount)
        for (i in 0 until tajCount) {
            val sc = c.str()
            val tLen = c.u32()
            val masBytes = c.slice(tLen)
            tajMap[sc] = decodeMas1(masBytes)
        }
        return MidadSpecimensPack(ver, entries, tajMap)
    }
}
