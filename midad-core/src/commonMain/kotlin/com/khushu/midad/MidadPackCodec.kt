package com.khushu.midad

import kotlin.math.max
import kotlin.math.min

/**
 * Pure Kotlin binary decoder for MIDAD1 & MIDAD2 packs
 * (`MAG1`/`MAG2`, `MAR1`/`MAR2`, `MAP1`/`MAP2`, `MAS1`, `MST1`, `QVO2`, `MAT1`, `MRM1`, `SLG1`).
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

        fun rest(): ByteArray = data.copyOfRange(pos, data.size)
    }

    private fun shiftPath(src: MidadPathData, dx: Float, dy: Float): MidadPathData {
        if (dx == 0f && dy == 0f) return src
        val nc = FloatArray(src.coords.size)
        var i = 0
        while (i + 1 < nc.size) {
            nc[i] = src.coords[i] + dx
            nc[i + 1] = src.coords[i + 1] + dy
            i += 2
        }
        return MidadPathData(src.ops, nc, src.minX + dx, src.minY + dy, src.maxX + dx, src.maxY + dy)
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
            return shiftPath(a.path, refs[0].offsetX, refs[0].offsetY)
        }
        var totOps = 0
        var totCoords = 0
        for (r in refs) {
            val a = if (r.isShared && sharedAtoms != null) sharedAtoms[r.atomIdx] else atoms[r.atomIdx]
            totOps += a.path.ops.size
            totCoords += a.path.coords.size
        }
        val ops = ByteArray(totOps)
        val coords = FloatArray(totCoords)
        var opP = 0
        var cP = 0
        for (r in refs) {
            val a = if (r.isShared && sharedAtoms != null) sharedAtoms[r.atomIdx] else atoms[r.atomIdx]
            a.path.ops.copyInto(ops, opP)
            opP += a.path.ops.size
            val sc = a.path.coords
            var k = 0
            while (k + 1 < sc.size) {
                coords[cP++] = sc[k] + r.offsetX
                coords[cP++] = sc[k + 1] + r.offsetY
                k += 2
            }
        }
        return MidadPathData(ops, coords, bbX0, bbY0, bbX1, bbY1)
    }

    fun decodeMag1(bytes: ByteArray): MidadGlyphTable {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '2'.code.toByte()) {
            return decodeMag2(bytes)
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

        return MidadGlyphTable(quant, upem, ascender, descender, glyphs, cutLigatures, atoms)
    }

    fun decodeMar1(bytes: ByteArray): MidadWordRunPack {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '2'.code.toByte()) {
            return decodeMar2(bytes)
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

    fun decodeMar2(bytes: ByteArray, sharedStrings: List<String>? = null): MidadWordRunPack {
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

    fun decodeMap1(bytes: ByteArray): MidadPage {
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '2'.code.toByte()) {
            return decodeMap2(bytes, null)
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
}
