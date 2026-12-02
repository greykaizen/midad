package com.khushu.midad

/**
 * Pure Kotlin binary decoder for MIDAD1 packs (`MAG1`, `MAR1`, `MAP1`, `MAS1`).
 * Zero platform dependencies — runs identically on JVM/Android and JS/Web.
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
    }

    fun decodeMag1(bytes: ByteArray): MidadGlyphTable {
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

    fun decodeMar1(bytes: ByteArray): MidadWordRunPack {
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

    fun decodeMap1(bytes: ByteArray): MidadPage {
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
}
