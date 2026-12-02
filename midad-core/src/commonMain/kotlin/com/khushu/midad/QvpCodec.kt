package com.khushu.midad

/**
 * Direct pure-Kotlin decoder for quran.ws `QVP1` page payloads.
 * Produces standard [MidadGlyphTable] + [MidadPage] models so Class A CDN artwork
 * shares 100% of [MidadLayoutEngine] and platform renderers with compiled MIDAD1 packs.
 */
object QvpCodec {

    data class DecodedQvpPage(
        val glyphs: MidadGlyphTable,
        val page: MidadPage,
    )

    private class Cursor(private val data: ByteArray, var pos: Int = 0) {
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

        fun opt(): Int {
            val v = varint()
            return if (v == 0) -1 else v - 1
        }
    }

    private data class QLine(val lineNumber: Int, val firstWord: Int, val wordCount: Int)
    private data class QWord(
        val surah: Int,
        val ayah: Int,
        val word: Int,
        val lineIndex: Int,
        val fragmentIndex: Int,
        val firstPath: Int,
        val pathCount: Int,
        val text: String?,
    )

    private data class QDec(
        val kind: Int,
        val surah: Int,
        val ayah: Int,
        val firstPath: Int,
        val pathCount: Int,
        val lineIndex: Int?,
        val text: String?,
    )

    private class QInst(
        val glyphIndex: Int,
        val a: Float,
        val b: Float,
        val c: Float,
        val d: Float,
        val e: Float,
        val f: Float,
    )

    private class RunDecodeState(
        val opcodes: ByteArray,
        val closeSet: Set<Int>,
        val xs: IntArray,
        val ys: IntArray,
        val invQ: Float,
    ) {
        var opIdx: Int = 0
        var ptIdx: Int = 0
        var prevX: Int = 0
        var prevY: Int = 0

        fun decodeRun(runLen: Int, resetPrev: Boolean = false): MidadPathData {
            if (resetPrev) {
                prevX = 0
                prevY = 0
            }
            val ops = ByteArray(runLen * 2) // room for interleaved Z
            val coords = FloatArray(runLen * 6)
            var outOp = 0
            var outCoord = 0
            var minX = Float.POSITIVE_INFINITY
            var minY = Float.POSITIVE_INFINITY
            var maxX = Float.NEGATIVE_INFINITY
            var maxY = Float.NEGATIVE_INFINITY

            fun nextPt(): Pair<Float, Float> {
                prevX += xs[ptIdx]
                prevY += ys[ptIdx]
                ptIdx++
                val px = prevX * invQ
                val py = prevY * invQ
                if (px < minX) minX = px
                if (px > maxX) maxX = px
                if (py < minY) minY = py
                if (py > maxY) maxY = py
                return px to py
            }

            for (local in 0 until runLen) {
                val gOp = opIdx + local
                val code = ((opcodes[gOp ushr 2].toInt() and 0xFF) ushr ((gOp and 3) * 2)) and 0x3
                ops[outOp++] = code.toByte()
                when (code) {
                    0, 1 -> {
                        val (x, y) = nextPt()
                        coords[outCoord++] = x
                        coords[outCoord++] = y
                    }
                    2 -> {
                        val (cx, cy) = nextPt()
                        val (x, y) = nextPt()
                        coords[outCoord++] = cx
                        coords[outCoord++] = cy
                        coords[outCoord++] = x
                        coords[outCoord++] = y
                    }
                    3 -> {
                        val (c1x, c1y) = nextPt()
                        val (c2x, c2y) = nextPt()
                        val (x, y) = nextPt()
                        coords[outCoord++] = c1x
                        coords[outCoord++] = c1y
                        coords[outCoord++] = c2x
                        coords[outCoord++] = c2y
                        coords[outCoord++] = x
                        coords[outCoord++] = y
                    }
                }
                if ((gOp + 1) in closeSet) {
                    ops[outOp++] = 4
                }
            }
            opIdx += runLen
            if (minX.isInfinite()) {
                minX = 0f; minY = 0f; maxX = 0f; maxY = 0f
            }
            return MidadPathData(
                ops = ops.copyOf(outOp),
                coords = coords.copyOf(outCoord),
                minX = minX,
                minY = minY,
                maxX = maxX,
                maxY = maxY,
            )
        }
    }

    fun decode(bytes: ByteArray): DecodedQvpPage {
        val header = Cursor(bytes, 0)
        val magic = bytes.decodeToString(0, 4)
        require(magic == "QVP1") { "Expected QVP1, got $magic" }
        header.pos = 4
        val version = header.u16()
        require(version == 1) { "Unsupported QVP version $version" }
        val quant = header.u16()
        val pageNo = header.u16()
        header.u16() // flags
        val pageW = header.f32()
        val pageH = header.f32()
        val nLines = header.u16()
        val nFrags = header.u16()
        val nWords = header.u16()
        val nDecs = header.u16()
        val nPaths = header.u32()
        val nStrings = header.u16()
        val nGlyphOutlines = header.u16()
        val nGlyphInstances = header.u16()
        header.u16() // pad

        val secLens = IntArray(6) { header.u32() }
        var off = 64
        val sTables = bytes.copyOfRange(off, off + secLens[0]); off += secLens[0]
        val sOpcodes = bytes.copyOfRange(off, off + secLens[1]); off += secLens[1]
        val sCloses = bytes.copyOfRange(off, off + secLens[2]); off += secLens[2]
        val sXs = bytes.copyOfRange(off, off + secLens[3]); off += secLens[3]
        val sYs = bytes.copyOfRange(off, off + secLens[4]); off += secLens[4]
        val sStrings = bytes.copyOfRange(off, off + secLens[5])

        val strCursor = Cursor(sStrings)
        val strings = ArrayList<String>(nStrings)
        for (i in 0 until nStrings) {
            val len = strCursor.varint()
            val s = sStrings.decodeToString(strCursor.pos, strCursor.pos + len)
            strCursor.pos += len
            strings.add(s)
        }

        val t = Cursor(sTables)
        val qLines = ArrayList<QLine>(nLines)
        var runningW = 0
        for (i in 0 until nLines) {
            val lno = t.u8()
            val wc = t.varint()
            qLines.add(QLine(lno, runningW, wc))
            runningW += wc
        }

        for (i in 0 until nFrags) {
            t.zigzag(); t.zigzag()
            t.pos += 3
            t.varint(); t.opt(); t.varint()
        }

        val qWords = ArrayList<QWord>(nWords)
        var prevEndPath = 0
        var ps = 0; var pa = 0; var pw = 0; var pl = 0; var pf = 0
        for (i in 0 until nWords) {
            val firstPath = prevEndPath + t.zigzag()
            ps += t.zigzag(); pa += t.zigzag(); pw += t.zigzag(); pl += t.zigzag(); pf += t.zigzag()
            val tIdx = t.opt()
            repeat(4) { t.opt() }
            val pcnt = t.varint()
            prevEndPath = firstPath + pcnt
            qWords.add(QWord(ps, pa, pw, pl, pf, firstPath, pcnt, if (tIdx >= 0) strings[tIdx] else null))
        }

        val kinds = IntArray(nPaths) { t.u8() }
        val marks = IntArray(nPaths) { t.u8() }
        val families = IntArray(nPaths) { t.u8() }
        val pathFlags = IntArray(nPaths) { t.u8() }
        val runOrInst = IntArray(nPaths) { t.varint() }
        for (i in 0 until nPaths) {
            if ((pathFlags[i] and 0x10) != 0) {
                repeat(4) { t.zigzag() }
            }
        }

        val decs = ArrayList<QDec>(nDecs)
        var prevDecEnd = 0
        var dsCur = 0
        for (i in 0 until nDecs) {
            val fp = prevDecEnd + t.zigzag()
            val dkind = t.u8()
            dsCur += t.zigzag()
            val dayah = t.varint()
            val dtIdx = t.opt()
            val dpcnt = t.varint()
            val dline = t.opt()
            prevDecEnd = fp + dpcnt
            decs.add(
                QDec(
                    kind = dkind,
                    surah = dsCur,
                    ayah = dayah,
                    firstPath = fp,
                    pathCount = dpcnt,
                    lineIndex = if (dline >= 0) dline else null,
                    text = if (dtIdx >= 0) strings[dtIdx] else null,
                )
            )
        }

        val outlineLens = IntArray(nGlyphOutlines) {
            val rl = t.varint()
            repeat(4) { t.zigzag() }
            rl
        }

        val instances = ArrayList<QInst>(nGlyphInstances)
        for (i in 0 until nGlyphInstances) {
            val gIdx = t.u16()
            instances.add(QInst(gIdx, t.f32(), t.f32(), t.f32(), t.f32(), t.f32(), t.f32()))
        }

        val clC = Cursor(sCloses)
        val nCloses = clC.varint()
        val closeSet = HashSet<Int>(nCloses)
        var curC = 0
        for (i in 0 until nCloses) {
            curC += clC.varint()
            closeSet.add(curC)
        }

        val xs = decodeDeltaArray(sXs)
        val ys = decodeDeltaArray(sYs)
        val runState = RunDecodeState(sOpcodes, closeSet, xs, ys, 1f / quant)

        val directPaths = ArrayList<MidadPathData?>(nPaths)
        for (i in 0 until nPaths) {
            if ((pathFlags[i] and 0x10) != 0) {
                directPaths.add(null)
            } else {
                directPaths.add(runState.decodeRun(runOrInst[i], resetPrev = false))
            }
        }
        val baseOutlines = ArrayList<MidadPathData>(nGlyphOutlines)
        for (rl in outlineLens) {
            baseOutlines.add(runState.decodeRun(rl, resetPrev = false))
        }

        val magGlyphs = ArrayList<MidadGlyph>(nPaths)
        fun resolvePath(pIdx: Int): MidadPathData {
            return if ((pathFlags[pIdx] and 0x10) != 0) {
                val inst = instances[runOrInst[pIdx]]
                transformPath(baseOutlines[inst.glyphIndex], inst.a, inst.b, inst.c, inst.d, inst.e, inst.f)
            } else {
                directPaths[pIdx]!!
            }
        }

        fun internNormalizedPath(path: MidadPathData): Pair<Int, MidadPathData> {
            val shifted = translatePath(path, -path.minX, -path.minY)
            val idx = magGlyphs.size
            magGlyphs.add(MidadGlyph(idx, 100, shifted))
            return idx to path
        }

        val mapLines = ArrayList<MidadPageLine>(qLines.size)
        val mapWords = ArrayList<MidadPageWord>(qWords.size + decs.size)
        val mapGlyphs = ArrayList<MidadPlacedGlyph>(nPaths)

        val decByLine = HashMap<Int, MutableList<QDec>>()
        val decByAyah = HashMap<Int, MutableList<QDec>>()
        for (dec in decs) {
            if (dec.kind == 0) {
                decByAyah.getOrPut(dec.surah * 1000 + dec.ayah) { ArrayList() }.add(dec)
            } else {
                decByLine.getOrPut(dec.lineIndex ?: 0) { ArrayList() }.add(dec)
            }
        }

        val emittedMarkers = HashSet<Int>()
        for ((lIdx, ql) in qLines.withIndex()) {
            val lineWords = qWords.subList(ql.firstWord, ql.firstWord + ql.wordCount)
            val firstW = mapWords.size
            var lTop = Float.POSITIVE_INFINITY
            var lBot = Float.NEGATIVE_INFINITY
            var lLeft = Float.POSITIVE_INFINITY
            var lRight = Float.NEGATIVE_INFINITY

            fun emitToken(surah: Int, ayah: Int, wordPos: Int, tokenType: MidadTokenType, text: String, firstP: Int, pCnt: Int) {
                val fg = mapGlyphs.size
                var wMinX = Float.POSITIVE_INFINITY
                var wMinY = Float.POSITIVE_INFINITY
                var wMaxX = Float.NEGATIVE_INFINITY
                var wMaxY = Float.NEGATIVE_INFINITY
                for (pOff in 0 until pCnt) {
                    val pIdx = firstP + pOff
                    val resolved = resolvePath(pIdx)
                    val (gIdx, orig) = internNormalizedPath(resolved)
                    if (orig.maxX > orig.minX && orig.maxY > orig.minY) {
                        if (orig.minX < wMinX) wMinX = orig.minX
                        if (orig.minY < wMinY) wMinY = orig.minY
                        if (orig.maxX > wMaxX) wMaxX = orig.maxX
                        if (orig.maxY > wMaxY) wMaxY = orig.maxY
                    }
                    mapGlyphs.add(
                        MidadPlacedGlyph(
                            glyphIdx = gIdx,
                            x = orig.minX,
                            y = orig.minY,
                            charStart = 0,
                            charEnd = text.length,
                            flags = if (kinds[pIdx] == 1) 1 else 0,
                            clusterLetterCount = 1,
                        )
                    )
                }
                if (wMinX.isInfinite()) {
                    wMinX = 0f; wMinY = 0f; wMaxX = 0f; wMaxY = 0f
                }
                if (wMinY < lTop) lTop = wMinY
                if (wMaxY > lBot) lBot = wMaxY
                if (wMinX < lLeft) lLeft = wMinX
                if (wMaxX > lRight) lRight = wMaxX
                mapWords.add(
                    MidadPageWord(
                        surahNo = surah,
                        ayahNo = ayah,
                        wordPos = wordPos,
                        tokenType = tokenType,
                        text = text,
                        x = wMinX,
                        y = wMaxY,
                        advance = wMaxX - wMinX,
                        minX = wMinX,
                        minY = wMinY,
                        maxX = wMaxX,
                        maxY = wMaxY,
                        firstGlyphIdx = fg,
                        glyphCount = mapGlyphs.size - fg,
                    )
                )
            }

            for (i in lineWords.indices) {
                val qw = lineWords[i]
                emitToken(qw.surah, qw.ayah, qw.word, MidadTokenType.WORD, qw.text ?: "", qw.firstPath, qw.pathCount)
                val key = qw.surah * 1000 + qw.ayah
                val isLastOnLine = i + 1 == lineWords.size ||
                    lineWords[i + 1].surah != qw.surah ||
                    lineWords[i + 1].ayah != qw.ayah
                if (isLastOnLine && key !in emittedMarkers) {
                    val mList = decByAyah[key]
                    if (!mList.isNullOrEmpty()) {
                        val dec = mList.first()
                        emittedMarkers.add(key)
                        emitToken(dec.surah, dec.ayah, qw.word + 1, MidadTokenType.AYAH_MARKER, dec.ayah.toString(), dec.firstPath, dec.pathCount)
                    }
                }
            }

            val lineDecs = decByLine[lIdx].orEmpty()
            var lType = MidadLineType.AYAH
            var surahNo = lineWords.firstOrNull()?.surah ?: 0
            for (dec in lineDecs) {
                when (dec.kind) {
                    1 -> { lType = MidadLineType.SURAH_NAME; surahNo = dec.surah }
                    2 -> if (lType == MidadLineType.AYAH) { lType = MidadLineType.BASMALLAH; surahNo = dec.surah }
                }
                val tok = if (dec.kind == 3) MidadTokenType.RUB_EL_HIZB else MidadTokenType.WORD
                emitToken(dec.surah, dec.ayah, 0, tok, dec.text ?: "", dec.firstPath, dec.pathCount)
            }
            if (lTop.isInfinite()) {
                lTop = lIdx * 30f; lBot = lTop + 25f; lLeft = 20f; lRight = pageW - 20f
            }
            mapLines.add(
                MidadPageLine(
                    lineNumber = ql.lineNumber + 1,
                    lineType = lType,
                    isCentered = pageNo <= 2 || lType != MidadLineType.AYAH,
                    surahNo = surahNo,
                    juzNo = 0,
                    hizbNo = 0,
                    inkTop = lTop,
                    inkBottom = lBot,
                    contentLeft = lLeft,
                    contentRight = lRight,
                    firstWordIdx = firstW,
                    wordCount = mapWords.size - firstW,
                )
            )
        }

        return DecodedQvpPage(
            glyphs = MidadGlyphTable(quant, 32f, 26f, -10f, magGlyphs, emptyMap()),
            page = MidadPage(quant, pageNo, pageW, pageH, mapLines, mapWords, mapGlyphs),
        )
    }

    private fun decodeDeltaArray(bytes: ByteArray): IntArray {
        val c = Cursor(bytes)
        val out = IntArray(bytes.size)
        var n = 0
        while (c.pos < bytes.size) {
            out[n++] = c.zigzag()
        }
        return out.copyOf(n)
    }

    private fun transformPath(
        src: MidadPathData,
        a: Float,
        b: Float,
        c: Float,
        d: Float,
        e: Float,
        f: Float,
    ): MidadPathData {
        val ops = src.ops.copyOf()
        val coords = FloatArray(src.coords.size)
        var minX = Float.POSITIVE_INFINITY
        var minY = Float.POSITIVE_INFINITY
        var maxX = Float.NEGATIVE_INFINITY
        var maxY = Float.NEGATIVE_INFINITY
        var i = 0
        while (i < src.coords.size) {
            val sx = src.coords[i]
            val sy = src.coords[i + 1]
            val nx = a * sx + c * sy + e
            val ny = b * sx + d * sy + f
            coords[i] = nx
            coords[i + 1] = ny
            if (nx < minX) minX = nx
            if (nx > maxX) maxX = nx
            if (ny < minY) minY = ny
            if (ny > maxY) maxY = ny
            i += 2
        }
        if (minX.isInfinite()) {
            minX = 0f; minY = 0f; maxX = 0f; maxY = 0f
        }
        return MidadPathData(ops, coords, minX, minY, maxX, maxY)
    }

    private fun translatePath(src: MidadPathData, dx: Float, dy: Float): MidadPathData =
        transformPath(src, 1f, 0f, 0f, 1f, dx, dy)
}
