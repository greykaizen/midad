@file:OptIn(kotlin.js.ExperimentalJsExport::class)

package com.khushu.midad

import kotlin.js.JsExport

/**
 * Clean JS/TypeScript interop bridge for `midad-workbench` (Bun/Browser Canvas2D + SVG).
 * Exposes flat primitive/JSON payloads so ES module consumers pay zero heavy allocation overhead.
 */
@JsExport
class MidadJsGlyphTableHandle(internal val table: MidadGlyphTable) {
    val unitsPerEm: Float get() = table.unitsPerEm
    val ascender: Float get() = table.ascender
    val descender: Float get() = table.descender
    val glyphCount: Int get() = table.glyphs.size
    val atomCount: Int get() = table.atomBank?.count ?: table.atoms.size
    val sharedAtomCount: Int get() = table.sharedAtomBank?.count ?: table.sharedAtoms.size
    val effectiveAtomCount: Int get() = if (atomCount > 0) atomCount else sharedAtomCount
    val cutLigatureCount: Int get() = table.cutLigatures.size

    private val fullPathCache = HashMap<Int, String>()
    private val atomPathCache = HashMap<Int, String>()
    private val cutPathCache = HashMap<Long, String>()

    fun glyphMinX(glyphIdx: Int): Float = table.glyphs.getOrNull(glyphIdx)?.minX ?: 0f
    fun glyphMinY(glyphIdx: Int): Float = table.glyphs.getOrNull(glyphIdx)?.minY ?: 0f
    fun glyphMaxX(glyphIdx: Int): Float = table.glyphs.getOrNull(glyphIdx)?.maxX ?: 0f
    fun glyphMaxY(glyphIdx: Int): Float = table.glyphs.getOrNull(glyphIdx)?.maxY ?: 0f

    fun glyphOps(glyphIdx: Int): ByteArray = table.glyphs.getOrNull(glyphIdx)?.path?.ops ?: ByteArray(0)
    fun glyphCoords(glyphIdx: Int): FloatArray = table.glyphs.getOrNull(glyphIdx)?.path?.coords ?: FloatArray(0)
    fun glyphVariantCoords(glyphIdx: Int, sclx: Float): FloatArray =
        table.glyphs.getOrNull(glyphIdx)?.interpolatePath(sclx)?.coords ?: FloatArray(0)

    private fun resolveEffectiveAtom(atomIdx: Int): MidadAtom? =
        if (atomCount > 0) table.resolveAtom(atomIdx, false) else table.resolveAtom(atomIdx, true)

    fun atomOps(atomIdx: Int): ByteArray = resolveEffectiveAtom(atomIdx)?.path?.ops ?: ByteArray(0)
    fun atomCoords(atomIdx: Int): FloatArray = resolveEffectiveAtom(atomIdx)?.path?.coords ?: FloatArray(0)
    fun atomMinX(atomIdx: Int): Float =
        if (atomCount > 0) table.atomBank?.minX?.getOrNull(atomIdx) ?: table.atoms.getOrNull(atomIdx)?.path?.minX ?: 0f
        else table.sharedAtomBank?.minX?.getOrNull(atomIdx) ?: table.sharedAtoms.getOrNull(atomIdx)?.path?.minX ?: 0f
    fun atomMinY(atomIdx: Int): Float =
        if (atomCount > 0) table.atomBank?.minY?.getOrNull(atomIdx) ?: table.atoms.getOrNull(atomIdx)?.path?.minY ?: 0f
        else table.sharedAtomBank?.minY?.getOrNull(atomIdx) ?: table.sharedAtoms.getOrNull(atomIdx)?.path?.minY ?: 0f
    fun atomMaxX(atomIdx: Int): Float =
        if (atomCount > 0) table.atomBank?.maxX?.getOrNull(atomIdx) ?: table.atoms.getOrNull(atomIdx)?.path?.maxX ?: 0f
        else table.sharedAtomBank?.maxX?.getOrNull(atomIdx) ?: table.sharedAtoms.getOrNull(atomIdx)?.path?.maxX ?: 0f
    fun atomMaxY(atomIdx: Int): Float =
        if (atomCount > 0) table.atomBank?.maxY?.getOrNull(atomIdx) ?: table.atoms.getOrNull(atomIdx)?.path?.maxY ?: 0f
        else table.sharedAtomBank?.maxY?.getOrNull(atomIdx) ?: table.sharedAtoms.getOrNull(atomIdx)?.path?.maxY ?: 0f

    fun cutPieceOps(glyphIdx: Int, letterCount: Int, pieceIdx: Int): ByteArray {
        val piece = table.cutPieces(glyphIdx, letterCount)?.getOrNull(pieceIdx) ?: table.glyphs.getOrNull(glyphIdx)?.path
        return piece?.ops ?: ByteArray(0)
    }

    fun cutPieceCoords(glyphIdx: Int, letterCount: Int, pieceIdx: Int): FloatArray {
        val piece = table.cutPieces(glyphIdx, letterCount)?.getOrNull(pieceIdx) ?: table.glyphs.getOrNull(glyphIdx)?.path
        return piece?.coords ?: FloatArray(0)
    }

    fun glyphSvgPath(glyphIdx: Int): String =
        fullPathCache.getOrPut(glyphIdx) { MidadSvgExporter.pathToSvgD(table.glyphs[glyphIdx].path) }

    fun glyphVariantSvgPath(glyphIdx: Int, sclx: Float): String {
        val g = table.glyphs.getOrNull(glyphIdx) ?: return ""
        return MidadSvgExporter.pathToSvgD(g.interpolatePath(sclx))
    }

    fun atomSvgPath(atomIdx: Int): String =
        atomPathCache.getOrPut(atomIdx) {
            val a = resolveEffectiveAtom(atomIdx) ?: return@getOrPut ""
            MidadSvgExporter.pathToSvgD(a.path)
        }

    fun sameTable(other: MidadJsGlyphTableHandle?): Boolean = other != null && table === other.table

    fun cutPieceSvgPath(glyphIdx: Int, letterCount: Int, pieceIdx: Int): String {
        val ck = (MidadGlyphTable.cutKey(glyphIdx, letterCount) shl 8) or (pieceIdx.toLong() and 0xFFL)
        return cutPathCache.getOrPut(ck) {
            val piece = table.cutPieces(glyphIdx, letterCount)?.getOrNull(pieceIdx)
                ?: table.glyphs[glyphIdx].path
            MidadSvgExporter.pathToSvgD(piece)
        }
    }
}

@JsExport
class MidadJsWordRunHandle(internal val pack: MidadWordRunPack) {
    val fontId: String get() = pack.fontId
    val scriptCode: String get() = pack.scriptCode
    val ayahCount: Int get() = pack.ayahs.size
    val uniqueWordCount: Int get() = pack.uniqueWords.size

    fun ayahCountInSurah(surahNo: Int): Int = pack.surah(surahNo).size
}

@JsExport
class MidadJsPageHandle(internal val page: MidadPage) {
    val pageNumber: Int get() = page.pageNumber
    val pageWidth: Float get() = page.pageWidth
    val pageHeight: Float get() = page.pageHeight
    val lineCount: Int get() = page.lines.size
    val wordCount: Int get() = page.words.size
    val qvlLetterCount: Int get() = page.qvlLetters.size

    fun ayahNormalizedText(surahNo: Int, ayahNo: Int): String {
        val sb = StringBuilder()
        for (w in page.words) {
            if (w.surahNo == surahNo && w.ayahNo == ayahNo && w.tokenType == MidadTokenType.WORD && w.text.isNotEmpty()) {
                if (sb.isNotEmpty()) sb.append(' ')
                sb.append(w.text)
            }
        }
        return MidadSearchIndex.normalizeArabic(sb.toString())
    }
}

@JsExport
class MidadJsSearchHandle(internal val index: MidadSearchIndex) {
    val ayahCount: Int get() = index.ayahCount
    val rootCount: Int get() = index.rootCount

    fun searchJson(query: String, limit: Int): String {
        val hits = index.search(query, limit)
        val sb = StringBuilder(hits.size * 72 + 4)
        sb.append('[')
        for (i in hits.indices) {
            if (i > 0) sb.append(',')
            val h = hits[i]
            val esc = h.snippet.replace("\\", "\\\\").replace("\"", "\\\"")
            sb.append("{\"surah\":${h.surah},\"ayah\":${h.ayah},\"page\":${h.pageNumber},\"wordPos\":${h.wordPos},\"isRoot\":${h.isRootMatch},\"snippet\":\"$esc\"}")
        }
        sb.append(']')
        return sb.toString()
    }
}

@JsExport
class MidadJsWbwHandle(internal val pack: MidadWordByWordPack) {
    val lang: String get() = pack.lang
    val verseCount: Int get() = pack.verseCount
    val wordCount: Int get() = pack.wordCount

    fun wordGlossJson(surah: Int, ayah: Int, wordPos: Int): String? {
        val pair = pack.wordGloss(surah, ayah, wordPos) ?: return null
        val g = pair.first.replace("\\", "\\\\").replace("\"", "\\\"")
        val t = pair.second.replace("\\", "\\\\").replace("\"", "\\\"")
        return "{\"gloss\":\"$g\",\"translit\":\"$t\"}"
    }
}

@JsExport
class MidadJsTajweedHandle(internal val pack: MidadTajweedPack) {
    val scriptCode: String get() = pack.scriptCode
    val wordGroupCount: Int get() = pack.spansByWord.size
}

@JsExport
class MidadJsOrnamentsHandle(
    internal val tableHandle: MidadJsGlyphTableHandle,
    bismillahIdx: Int,
    titleFrameIdx: Int,
    surahPrefixIdx: Int,
    surahIds: IntArray,
    surahGlyphIdxs: IntArray,
) {
    internal val spec: MidadLayoutEngine.OrnamentSpec

    init {
        val map = HashMap<Int, Int>(surahIds.size)
        for (i in surahIds.indices) {
            map[surahIds[i]] = surahGlyphIdxs[i]
        }
        spec = MidadLayoutEngine.OrnamentSpec(
            table = tableHandle.table,
            bismillahGlyphIdx = if (bismillahIdx >= 0) bismillahIdx else null,
            titleFrameGlyphIdx = if (titleFrameIdx >= 0) titleFrameIdx else null,
            surahPrefixGlyphIdx = if (surahPrefixIdx >= 0) surahPrefixIdx else null,
            surahGlyphs = map,
        )
    }
}

@JsExport
class MidadJsChromeHandle(internal val pack: MidadChromePack) {
    val itemCount: Int get() = pack.items.size
    private val pathCache = HashMap<Int, String>()
    fun itemOps(idx: Int): ByteArray = pack.items.getOrNull(idx)?.path?.ops ?: ByteArray(0)
    fun itemCoords(idx: Int): FloatArray = pack.items.getOrNull(idx)?.path?.coords ?: FloatArray(0)
    fun itemSvgPath(idx: Int): String = pathCache.getOrPut(idx) {
        val it = pack.items.getOrNull(idx) ?: return@getOrPut ""
        MidadSvgExporter.pathToSvgD(it.path)
    }
}

@JsExport
class MidadJsScriptTableHandle(internal val script: MidadScriptTable) {
    val scriptCode: String get() = script.scriptCode
    val stringCount: Int get() = script.strings.size
    val skeletonAyahCount: Int get() = script.skeleton?.size ?: 0
}

@JsExport
class MidadJsJuzArchiveHandle(internal val archive: MidadJuzArchive) {
    val juzNo: Int get() = archive.juzNo
    val pageCount: Int get() = archive.pages.size
    val pageNumbers: IntArray = archive.pages.keys.sorted().toIntArray()
    val localAtomCount: Int get() = archive.localAtomBank?.count ?: 0

    fun hasPage(pageNo: Int): Boolean = archive.pages.containsKey(pageNo)

    fun decodePageMap(pageNo: Int, runsHandle: MidadJsWordRunHandle?): MidadJsPageHandle? {
        val pair = archive.pages[pageNo] ?: return null
        val basePage = MidadPackCodec.decodeMap2(pair.first, runsHandle?.pack)
        val qvlBytes = archive.qvlPages[pageNo]
        val finalPage = if (qvlBytes != null && qvlBytes.isNotEmpty()) {
            basePage.withQvlLetters(MidadPackCodec.decodeQvl4(qvlBytes))
        } else {
            basePage
        }
        return MidadJsPageHandle(finalPage)
    }

    fun decodePageMag(pageNo: Int, masterTable: MidadJsGlyphTableHandle?, dictBytes: ByteArray? = null): MidadJsGlyphTableHandle? {
        val pair = archive.pages[pageNo] ?: return null
        val mg = pair.second
        if (mg.size >= 4 && mg[0] == 'M'.code.toByte() && mg[3] == '5'.code.toByte()) {
            val sharedBank = masterTable?.table?.atomBank ?: masterTable?.table?.sharedAtomBank
            val sharedList = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
            return MidadJsGlyphTableHandle(
                MidadPackCodec.decodeMag5(
                    mg,
                    sharedAtoms = sharedList,
                    sharedBank = sharedBank,
                    localBank = archive.localAtomBank,
                    eagerReconstruct = false,
                )
            )
        }
        if (mg.size >= 4 && mg[0] == 'M'.code.toByte() && mg[3] == '4'.code.toByte()) {
            val sharedBank = masterTable?.table?.atomBank ?: masterTable?.table?.sharedAtomBank
            val sharedList = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
            return MidadJsGlyphTableHandle(
                MidadPackCodec.decodeMag4(
                    mg,
                    sharedAtoms = sharedList,
                    sharedBank = sharedBank,
                    localBank = archive.localAtomBank,
                    dictBytes = dictBytes,
                    eagerReconstruct = false,
                )
            )
        }
        val shared = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
        return MidadJsGlyphTableHandle(MidadPackCodec.decodeMag2(mg, shared))
    }
}

@JsExport
class MidadJsBlockArchiveHandle(internal val block: MidadBlockArchive) {
    val blockIdx: Int get() = block.blockIdx
    val editionClass: Int get() = block.editionClass
    val pageCount: Int get() = block.pages.size
    val pageNumbers: IntArray = block.pages.keys.sorted().toIntArray()
    val localAtomCount: Int get() = block.localAtomBank?.count ?: 0

    fun hasPage(pageNo: Int): Boolean = block.pages.containsKey(pageNo)

    fun localRuns(): MidadJsWordRunHandle? = block.localRuns?.let { MidadJsWordRunHandle(it) }
    fun localGlyphs(): MidadJsGlyphTableHandle? = block.localGlyphTable?.let { MidadJsGlyphTableHandle(it) }
    fun localSpans(): MidadJsTajweedHandle? = block.localSpans?.let { MidadJsTajweedHandle(it) }

    fun decodePageMap(pageNo: Int, runsHandle: MidadJsWordRunHandle?): MidadJsPageHandle? {
        val triple = block.pages[pageNo] ?: return null
        val effRuns = runsHandle?.pack ?: block.localRuns
        val basePage = MidadPackCodec.decodeMap2(triple.first, effRuns)
        val qv = triple.third
        val finalPage = if (qv.isNotEmpty()) {
            basePage.withQvlLetters(MidadPackCodec.decodeQvl4(qv))
        } else {
            basePage
        }
        return MidadJsPageHandle(finalPage)
    }

    fun decodePageMag(pageNo: Int, masterTable: MidadJsGlyphTableHandle?): MidadJsGlyphTableHandle? {
        if (block.editionClass == 1 && block.localGlyphTable != null) {
            return MidadJsGlyphTableHandle(block.localGlyphTable)
        }
        val triple = block.pages[pageNo] ?: return null
        val mg = triple.second
        val sharedBank = masterTable?.table?.atomBank ?: masterTable?.table?.sharedAtomBank
        val sharedList = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
        return MidadJsGlyphTableHandle(
            MidadPackCodec.decodeMag5(
                mg,
                sharedAtoms = sharedList,
                sharedBank = sharedBank,
                localBank = block.localAtomBank,
                eagerReconstruct = false,
            )
        )
    }
}

@JsExport
class MidadJsMorphHandle(internal val pack: MidadMorphPack) {
    val wordCount: Int get() = pack.entries.size

    fun lookupJson(surah: Int, ayah: Int, wordPos: Int): String {
        val m = pack.word(surah, ayah, wordPos) ?: return ""
        fun esc(s: String) = s.replace("\\", "\\\\").replace("\"", "\\\"")
        return "{\"pos\":\"${esc(m.pos)}\",\"root\":\"${esc(m.root)}\",\"lemma\":\"${esc(m.lemma)}\",\"features\":\"${esc(m.features)}\"}"
    }
}

@JsExport
class MidadJsTafsirHandle(internal val pack: MidadTafsirPack) {
    val slug: String get() = pack.slug
    val entryCount: Int get() = pack.entries.size
    fun lookup(surah: Int, ayah: Int): String = pack.ayah(surah, ayah) ?: ""
}

@JsExport
class MidadJsArenaHandle(internal val buffer: MidadSceneBuffer = MidadSceneBuffer()) {
    val width: Float get() = buffer.width
    val height: Float get() = buffer.height
    val backgroundArgb: Int get() = buffer.backgroundArgb
    val inkArgb: Int get() = buffer.inkArgb
    val rectCount: Int get() = buffer.rectCount
    val rectCoords: FloatArray get() = buffer.rectCoords
    val rectColors: IntArray get() = buffer.rectColors
    val ruleCount: Int get() = buffer.ruleCount
    val ruleCoords: FloatArray get() = buffer.ruleCoords
    val ruleColors: IntArray get() = buffer.ruleColors
    val glyphCount: Int get() = buffer.glyphCount
    val glyphSourceKinds: IntArray get() = buffer.glyphSourceKinds
    val glyphIndices: IntArray get() = buffer.glyphIndices
    val glyphCutPieces: IntArray get() = buffer.glyphCutPieces
    val glyphClusterLetters: IntArray get() = buffer.glyphClusterLetters
    val glyphTransforms: FloatArray get() = buffer.glyphTransforms
    val glyphSclxs: FloatArray get() = buffer.glyphSclxs
    val glyphRoles: IntArray get() = buffer.glyphRoles
    val glyphColors: IntArray get() = buffer.glyphColors
    val glyphProgress: FloatArray get() = buffer.glyphProgress
    val atomCount: Int get() = buffer.atomCount
    val atomIds: IntArray get() = buffer.atomIds
    val atomShared: ByteArray get() = buffer.atomShared
    val atomKinds: IntArray get() = buffer.atomKinds
    val atomTransforms: FloatArray get() = buffer.atomTransforms
    val atomColors: IntArray get() = buffer.atomColors
}

@JsExport
class MidadJsTimingsHandle(internal val pack: MidadAudioTimingsPack) {
    val reciter: String get() = pack.reciter
    val verseCount: Int get() = pack.verses.size
    fun verseStartMs(surah: Int, ayah: Int): Int = pack.verse(surah, ayah)?.startMs ?: -1
    fun verseEndMs(surah: Int, ayah: Int): Int = pack.verse(surah, ayah)?.endMs ?: -1
}

@JsExport
class MidadJsStudyHandle(internal val pack: MidadStudyPack) {
    val rootCount: Int get() = pack.roots.size
    val mutashabihatCount: Int get() = pack.mutashabihat.size
    fun rootForWord(surah: Int, ayah: Int, wordPos: Int): String? = pack.rootForWord(surah, ayah, wordPos)
    fun mutashabihatAyahKeysForAyah(surah: Int, ayah: Int): IntArray {
        val target = surah * 1000 + ayah
        val matched = HashSet<Int>()
        for (g in pack.mutashabihat) {
            if (g.occurrences.any { it.surah * 1000 + it.ayah == target }) {
                for (o in g.occurrences) matched.add(o.surah * 1000 + o.ayah)
            }
        }
        return matched.toIntArray()
    }
}

@JsExport
class MidadJsSlugHandle(
    internal val buf: MidadSlugBuffer,
    internal val remap: HashMap<Int, Int>? = null,
) {
    val atomCount: Int get() = buf.atoms.size
    val curveCount: Int get() = buf.curveFloats.size / 6
    val bandHeaderCount: Int get() = buf.bandRefStarts.size
    val curveFloats: FloatArray get() = buf.curveFloats
    val bandRefStarts: IntArray get() = buf.bandRefStarts
    val bandRefCounts: IntArray get() = buf.bandRefCounts
    val bandRefs: IntArray get() = buf.bandRefs
    val atomWidths: FloatArray = FloatArray(buf.atoms.size) { buf.atoms[it].width }
    val atomHeights: FloatArray = FloatArray(buf.atoms.size) { buf.atoms[it].height }
    val atomHBands: IntArray = IntArray(buf.atoms.size) { buf.atoms[it].hBands }
    val atomVBands: IntArray = IntArray(buf.atoms.size) { buf.atoms[it].vBands }
    val atomHStarts: IntArray = IntArray(buf.atoms.size) { buf.atoms[it].hStart }
    val atomVStarts: IntArray = IntArray(buf.atoms.size) { buf.atoms[it].vStart }

    fun remapArenaIds(arenaHandle: MidadJsArenaHandle) {
        val rm = remap ?: return
        val ids = arenaHandle.buffer.atomIds
        val shared = arenaHandle.buffer.atomShared
        val cnt = arenaHandle.buffer.atomCount
        for (i in 0 until cnt) {
            val packedKey = (ids[i] shl 1) or (shared[i].toInt() and 1)
            ids[i] = rm[packedKey] ?: rm[ids[i]] ?: -1
        }
    }
}

@JsExport
class MidadJsSceneHandle(
    internal val scene: MidadLayoutEngine.RenderScene,
    internal val primaryTable: MidadGlyphTable,
    internal val ornamentsTable: MidadGlyphTable?,
    internal val chromePack: MidadChromePack? = null,
) {
    val width: Float get() = scene.width
    val height: Float get() = scene.height
    val backgroundHex: String get() = scene.backgroundHex
    val inkHex: String get() = scene.inkHex
    val rectCount: Int get() = scene.rects.size
    val ruleCount: Int get() = scene.rules.size
    val glyphCount: Int get() = scene.glyphs.size
    val hitBoxCount: Int get() = scene.hitBoxes.size

    // Packed flat Float64 / Int32 arrays & string tables for zero-overhead Canvas2D drawing
    val ruleCoords: FloatArray = FloatArray(scene.rules.size * 5)
    val ruleColors: Array<String> = Array(scene.rules.size) { "" }

    val rectCoords: FloatArray = FloatArray(scene.rects.size * 5)
    val rectColors: Array<String> = Array(scene.rects.size) { "" }

    val glyphSourceKinds: IntArray = IntArray(scene.glyphs.size)
    val glyphIndices: IntArray = IntArray(scene.glyphs.size)
    val glyphCutPieces: IntArray = IntArray(scene.glyphs.size)
    val glyphClusterLetters: IntArray = IntArray(scene.glyphs.size)
    val glyphTransforms: FloatArray = FloatArray(scene.glyphs.size * 4) // x, y, scale, alpha
    val glyphScaleXs: FloatArray = FloatArray(scene.glyphs.size)
    val glyphSclxs: FloatArray = FloatArray(scene.glyphs.size)
    val glyphRoles: IntArray = IntArray(scene.glyphs.size)
    val glyphColors: Array<String> = Array(scene.glyphs.size) { "" }

    init {
        scene.rules.forEachIndexed { i, r ->
            val o = i * 5
            ruleCoords[o] = r.x1; ruleCoords[o + 1] = r.y1; ruleCoords[o + 2] = r.x2; ruleCoords[o + 3] = r.y2; ruleCoords[o + 4] = r.strokeWidth
            ruleColors[i] = toCssColor(r.colorHex)
        }
        scene.rects.forEachIndexed { i, r ->
            val o = i * 5
            rectCoords[o] = r.x; rectCoords[o + 1] = r.y; rectCoords[o + 2] = r.width; rectCoords[o + 3] = r.height; rectCoords[o + 4] = r.cornerRadius
            rectColors[i] = toCssColor(r.colorHex)
        }
        scene.glyphs.forEachIndexed { i, g ->
            glyphSourceKinds[i] = g.sourceKind
            glyphIndices[i] = g.glyphIdx
            glyphCutPieces[i] = g.cutPieceIdx
            glyphClusterLetters[i] = g.clusterLetterCount
            val o = i * 4
            glyphTransforms[o] = g.x; glyphTransforms[o + 1] = g.y; glyphTransforms[o + 2] = g.scale; glyphTransforms[o + 3] = g.alpha
            glyphScaleXs[i] = g.scaleX
            glyphSclxs[i] = g.sclx
            glyphRoles[i] = g.role
            glyphColors[i] = toCssColor(g.colorHex)
        }
    }

    private fun toCssColor(argbOrRgb: String): String {
        val clean = argbOrRgb.removePrefix("#")
        if (clean.length != 8) return argbOrRgb
        val a = (clean.substring(0, 2).toIntOrNull(16) ?: 255) / 255f
        val r = clean.substring(2, 4).toIntOrNull(16) ?: 0
        val g = clean.substring(4, 6).toIntOrNull(16) ?: 0
        val b = clean.substring(6, 8).toIntOrNull(16) ?: 0
        return "rgba($r,$g,$b,$a)"
    }

    fun hitTestJson(x: Float, y: Float): String? {
        val hb = MidadLayoutEngine.hitTest(scene, x, y) ?: return null
        val rule = MidadTajweedPalette.RULES[hb.primaryRuleId]
        val escText = hb.text.replace("\\", "\\\\").replace("\"", "\\\"")
        val rootEsc = hb.rootStr?.let { "\"$it\"" } ?: "null"
        val ruleJson = if (rule != null) {
            "{\"id\":${rule.id},\"key\":\"${rule.key}\",\"name\":\"${rule.name}\",\"lightHex\":\"${rule.lightHex}\",\"darkHex\":\"${rule.darkHex}\",\"description\":\"${rule.description.replace("\"", "\\\"")}\"}"
        } else {
            "null"
        }
        return "{\"surah\":${hb.surahNo},\"ayah\":${hb.ayahNo},\"wordPos\":${hb.wordPos},\"wordKey\":${hb.wordKeyPacked.toDouble()},\"tokenType\":\"${hb.tokenType.name}\",\"text\":\"$escText\",\"minX\":${hb.minX},\"minY\":${hb.minY},\"maxX\":${hb.maxX},\"maxY\":${hb.maxY},\"waqfCode\":${hb.waqfCode},\"root\":$rootEsc,\"riwayahDiff\":${hb.riwayahDiffKind},\"audioProgress\":${hb.audioProgress},\"tajweed\":$ruleJson}"
    }

    fun subLetterHitTestJson(x: Float, y: Float): String? {
        val sh = MidadLayoutEngine.subLetterHitTest(scene, primaryTable, x, y) ?: return null
        val escText = sh.word.text.replace("\\", "\\\\").replace("\"", "\\\"")
        val rootEsc = sh.rootStr?.let { "\"$it\"" } ?: "null"
        val rule = MidadTajweedPalette.RULES[sh.tajweedRuleId]
        val ruleName = rule?.name ?: "None"
        return "{\"surah\":${sh.word.surahNo},\"ayah\":${sh.word.ayahNo},\"wordPos\":${sh.word.wordPos},\"text\":\"$escText\",\"glyphIdx\":${sh.glyphIdx},\"letterSlot\":${sh.letterSlot},\"charStart\":${sh.charStart},\"charEnd\":${sh.charEnd},\"tajweedRuleId\":${sh.tajweedRuleId},\"tajweedName\":\"$ruleName\",\"root\":$rootEsc,\"waqfCode\":${sh.waqfCode}}"
    }

    fun fillArena(arenaHandle: MidadJsArenaHandle): Int {
        arenaHandle.buffer.populateFromScene(scene, primaryTable)
        return arenaHandle.buffer.atomCount
    }

    fun expandSlugInstancesJson(): String {
        val list = MidadSlugScene.expandToAtomInstances(scene, primaryTable)
        val sb = StringBuilder(list.size * 64 + 16)
        sb.append('[')
        list.forEachIndexed { idx, it ->
            if (idx > 0) sb.append(',')
            val col = toCssColor(it.colorHex)
            sb.append('[')
                .append(it.atomIdx).append(',')
                .append(it.x).append(',')
                .append(it.y).append(',')
                .append(it.scaleX).append(',')
                .append(it.scaleY).append(',')
                .append(it.alpha).append(",\"")
                .append(col).append('"')
                .append(']')
        }
        sb.append(']')
        return sb.toString()
    }

    fun primaryTableHandle(): MidadJsGlyphTableHandle = MidadJsGlyphTableHandle(primaryTable)

    fun exportSvg(): String = MidadSvgExporter.exportSvg(scene, primaryTable, ornamentsTable, chromePack)

    fun exportQuoteCardSvg(surahName: String, ayahRangeLabel: String): String =
        MidadSvgExporter.exportQuoteCardSvg(scene, primaryTable, surahName, ayahRangeLabel, ornamentsTable, chromePack)
}

@JsExport
object MidadJsBridge {

    fun registerZstdDecoder(fn: (ByteArray) -> ByteArray) {
        JsZstdRegistry.decoder = fn
    }

    fun registerZstdDictDecoder(fn: (ByteArray, ByteArray) -> ByteArray) {
        JsZstdRegistry.dictDecoder = fn
    }

    fun registerBrotliDecoder(fn: (ByteArray) -> ByteArray) {
        JsZstdRegistry.brotliDecoder = fn
    }

    fun registerScriptTableBytes(scriptCode: String, bytes: ByteArray) {
        JsZstdRegistry.mst2BytesByScript[scriptCode] = bytes
    }

    fun decodeMag1(bytes: ByteArray): MidadJsGlyphTableHandle =
        MidadJsGlyphTableHandle(MidadPackCodec.decodeMag1(bytes))

    fun decodeMag3(bytes: ByteArray, masterTable: MidadJsGlyphTableHandle?): MidadJsGlyphTableHandle {
        val shared = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
        return MidadJsGlyphTableHandle(MidadPackCodec.decodeMag2(bytes, shared))
    }

    fun decodeMag4(bytes: ByteArray, masterTable: MidadJsGlyphTableHandle?, dictBytes: ByteArray?): MidadJsGlyphTableHandle {
        val sharedBank = masterTable?.table?.atomBank ?: masterTable?.table?.sharedAtomBank
        val shared = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
        return MidadJsGlyphTableHandle(
            MidadPackCodec.decodeMag4(bytes, sharedAtoms = shared, sharedBank = sharedBank, dictBytes = dictBytes)
        )
    }

    fun decodeMag5(bytes: ByteArray, masterTable: MidadJsGlyphTableHandle?): MidadJsGlyphTableHandle {
        val sharedBank = masterTable?.table?.atomBank ?: masterTable?.table?.sharedAtomBank
        val shared = masterTable?.table?.let { if (it.atoms.isNotEmpty()) it.atoms else it.sharedAtoms }
        return MidadJsGlyphTableHandle(
            MidadPackCodec.decodeMag5(bytes, sharedAtoms = shared, sharedBank = sharedBank)
        )
    }

    fun decodeMblk5(bytes: ByteArray): MidadJsBlockArchiveHandle =
        MidadJsBlockArchiveHandle(MidadPackCodec.decodeMblk5(bytes))

    fun decodeMmor(bytes: ByteArray): MidadJsMorphHandle =
        MidadJsMorphHandle(MidadPackCodec.decodeMmor(bytes))

    fun decodeMtrf(bytes: ByteArray): MidadJsTafsirHandle =
        MidadJsTafsirHandle(MidadPackCodec.decodeMtrf(bytes))

    fun decodeMatx(bytes: ByteArray): MidadJsSearchHandle =
        MidadJsSearchHandle(MidadPackCodec.decodeMatx(bytes))

    fun decodeMwbw(bytes: ByteArray): MidadJsWbwHandle =
        MidadJsWbwHandle(MidadPackCodec.decodeMwbw(bytes))

    fun decodeMst2(bytes: ByteArray): MidadJsScriptTableHandle =
        MidadJsScriptTableHandle(MidadPackCodec.decodeMst2(bytes))

    fun decodeMar1(bytes: ByteArray): MidadJsWordRunHandle =
        MidadJsWordRunHandle(MidadPackCodec.decodeMar1(bytes))

    fun decodeMar3(bytes: ByteArray, mst2Handle: MidadJsScriptTableHandle?): MidadJsWordRunHandle =
        if (bytes.size >= 4 && bytes[0] == 'M'.code.toByte() && bytes[3] == '3'.code.toByte()) {
            MidadJsWordRunHandle(MidadPackCodec.decodeMar3(bytes, null, mst2Handle?.script))
        } else {
            MidadJsWordRunHandle(MidadPackCodec.decodeMar2(bytes, mst2Handle?.script?.strings))
        }

    fun decodeMap1(bytes: ByteArray): MidadJsPageHandle =
        MidadJsPageHandle(MidadPackCodec.decodeMap1(bytes))

    fun decodeMap2(bytes: ByteArray, runsHandle: MidadJsWordRunHandle?): MidadJsPageHandle =
        MidadJsPageHandle(MidadPackCodec.decodeMap2(bytes, runsHandle?.pack))

    fun decodeMjuz(bytes: ByteArray): MidadJsJuzArchiveHandle =
        MidadJsJuzArchiveHandle(MidadPackCodec.decodeMjuz(bytes))

    fun decodeMjuzV4(bytes: ByteArray, dictBytes: ByteArray?): MidadJsJuzArchiveHandle =
        MidadJsJuzArchiveHandle(MidadPackCodec.decodeMjuz(bytes, dictBytes))

    fun createArena(): MidadJsArenaHandle = MidadJsArenaHandle()

    fun buildSlugFromAtoms(tableHandle: MidadJsGlyphTableHandle): MidadJsSlugHandle {
        val bank = tableHandle.table.atomBank ?: tableHandle.table.sharedAtomBank
        if (bank != null && bank.count > 0) {
            return MidadJsSlugHandle(MidadSlugBuilder.buildFromAtomBank(bank))
        }
        val atoms = if (tableHandle.table.atoms.isNotEmpty()) tableHandle.table.atoms else tableHandle.table.sharedAtoms
        return MidadJsSlugHandle(MidadSlugBuilder.buildFromAtoms(atoms))
    }

    fun buildCompactSlugForPage(tableHandle: MidadJsGlyphTableHandle): MidadJsSlugHandle {
        val (buf, remap) = MidadSlugBuilder.buildCompactForTable(tableHandle.table)
        return MidadJsSlugHandle(buf, remap)
    }

    fun decodeMas1(bytes: ByteArray): MidadJsTajweedHandle =
        MidadJsTajweedHandle(MidadPackCodec.decodeMas1(bytes))

    fun decodeQvo2(bytes: ByteArray): MidadJsChromeHandle =
        MidadJsChromeHandle(MidadPackCodec.decodeQvo2(bytes))

    fun decodeMat1(bytes: ByteArray): MidadJsTimingsHandle =
        MidadJsTimingsHandle(MidadPackCodec.decodeMat1(bytes))

    fun decodeMrm1(bytes: ByteArray): MidadJsStudyHandle =
        MidadJsStudyHandle(MidadPackCodec.decodeMrm1(bytes))

    fun decodeSlg1(bytes: ByteArray): MidadJsSlugHandle =
        MidadJsSlugHandle(MidadPackCodec.decodeSlg1(bytes))

    fun createOrnaments(
        tableHandle: MidadJsGlyphTableHandle,
        bismillahIdx: Int,
        titleFrameIdx: Int,
        surahPrefixIdx: Int,
        surahIds: IntArray,
        surahGlyphIdxs: IntArray,
    ): MidadJsOrnamentsHandle = MidadJsOrnamentsHandle(tableHandle, bismillahIdx, titleFrameIdx, surahPrefixIdx, surahIds, surahGlyphIdxs)

    @JsExport.Ignore
    private fun parseOptions(
        layoutMode: String,
        themeId: String,
        viewportWidth: Float,
        viewportHeight: Float,
        tajweedEnabled: Boolean,
        hifzMask: String,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        adaptiveScale: Float,
        ayahFontScalePx: Float,
        lineHeightMultiplier: Float,
        ruledLines: Boolean,
        ornaments: MidadJsOrnamentsHandle?,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
    ): MidadLayoutEngine.RenderOptions {
        val mode = MidadLayoutMode.entries.firstOrNull { it.name.equals(layoutMode, ignoreCase = true) } ?: MidadLayoutMode.FITTED
        val theme = MidadThemePreset.entries.firstOrNull { it.id.equals(themeId, ignoreCase = true) || it.name.equals(themeId, ignoreCase = true) } ?: MidadThemePreset.WARM_PAPER
        val hifz = MidadHifzMaskMode.entries.firstOrNull { it.name.equals(hifzMask, ignoreCase = true) } ?: MidadHifzMaskMode.NONE
        val activeWord = if (activeSurah > 0 && activeAyah > 0 && activeWordPos > 0) {
            WordKeyPacked.of(activeSurah, activeAyah, activeWordPos)
        } else null
        val activeAyahKey = if (activeSurah > 0 && activeAyah > 0) activeSurah * 1000 + activeAyah else null
        val revealed = HashSet<Long>(revealedPackedWords.size)
        for (d in revealedPackedWords) revealed.add(d.toLong())
        val mutashabihat = HashSet<Int>(mutashabihatKeys.size)
        for (k in mutashabihatKeys) mutashabihat.add(k)
        return MidadLayoutEngine.RenderOptions(
            layoutMode = mode,
            theme = theme,
            viewportWidth = viewportWidth,
            viewportHeight = viewportHeight,
            tajweedEnabled = tajweedEnabled,
            activeWordKey = activeWord,
            activeAyahKey = activeAyahKey,
            revealedWordKeys = revealed,
            hifzMaskMode = hifz,
            mutashabihatAyahKeys = mutashabihat,
            adaptiveScale = adaptiveScale,
            ayahFontScalePx = ayahFontScalePx,
            lineHeightMultiplier = lineHeightMultiplier,
            ruledLines = ruledLines,
            ornaments = ornaments?.spec,
        )
    }

    fun layoutMushafPage(
        pageHandle: MidadJsPageHandle,
        glyphsHandle: MidadJsGlyphTableHandle,
        tajweedHandle: MidadJsTajweedHandle?,
        ornaments: MidadJsOrnamentsHandle?,
        layoutMode: String,
        themeId: String,
        viewportWidth: Float,
        viewportHeight: Float,
        tajweedEnabled: Boolean,
        hifzMask: String,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        adaptiveScale: Float,
        ruledLines: Boolean,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
    ): MidadJsSceneHandle {
        val opts = parseOptions(
            layoutMode, themeId, viewportWidth, viewportHeight, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, adaptiveScale,
            36f, 1.85f, ruledLines, ornaments, revealedPackedWords, mutashabihatKeys,
        )
        val scene = MidadLayoutEngine.layoutMushafPage(pageHandle.page, glyphsHandle.table, tajweedHandle?.pack, opts)
        return MidadJsSceneHandle(scene, glyphsHandle.table, ornaments?.tableHandle?.table)
    }

    fun layoutAyahSurahRange(
        runsHandle: MidadJsWordRunHandle,
        glyphsHandle: MidadJsGlyphTableHandle,
        tajweedHandle: MidadJsTajweedHandle?,
        surahNo: Int,
        startAyah: Int,
        endAyah: Int,
        themeId: String,
        viewportWidth: Float,
        tajweedEnabled: Boolean,
        hifzMask: String,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        ayahFontScalePx: Float,
        lineHeightMultiplier: Float,
        ruledLines: Boolean,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
    ): MidadJsSceneHandle {
        val opts = parseOptions(
            "READING", themeId, viewportWidth, 0f, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, 1f,
            ayahFontScalePx, lineHeightMultiplier, ruledLines, null, revealedPackedWords, mutashabihatKeys,
        )
        val ayahs = runsHandle.pack.surah(surahNo).filter { it.ayah in startAyah..endAyah }
        val scene = MidadLayoutEngine.layoutAyahRuns(ayahs, runsHandle.pack, glyphsHandle.table, tajweedHandle?.pack, opts)
        return MidadJsSceneHandle(scene, glyphsHandle.table, null)
    }

    /** Decode raw `.qvp` bytes AND render directly in one JS step for Class A live benchmarking. */
    fun layoutRawQvpPage(
        qvpBytes: ByteArray,
        tajweedHandle: MidadJsTajweedHandle?,
        layoutMode: String,
        themeId: String,
        viewportWidth: Float,
        viewportHeight: Float,
        tajweedEnabled: Boolean,
        hifzMask: String,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        adaptiveScale: Float,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
    ): MidadJsSceneHandle {
        val decoded = QvpCodec.decode(qvpBytes)
        val opts = parseOptions(
            layoutMode, themeId, viewportWidth, viewportHeight, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, adaptiveScale,
            36f, 1.85f, false, null, revealedPackedWords, mutashabihatKeys,
        )
        val scene = MidadLayoutEngine.layoutMushafPage(decoded.page, decoded.glyphs, tajweedHandle?.pack, opts)
        return MidadJsSceneHandle(scene, decoded.glyphs, null)
    }

    fun layoutMushafPageV2(
        pageHandle: MidadJsPageHandle,
        leftPageHandle: MidadJsPageHandle?,
        glyphsHandle: MidadJsGlyphTableHandle,
        tajweedHandle: MidadJsTajweedHandle?,
        ornaments: MidadJsOrnamentsHandle?,
        chrome: MidadJsChromeHandle?,
        study: MidadJsStudyHandle?,
        timings: MidadJsTimingsHandle?,
        layoutMode: String,
        themeId: String,
        viewportWidth: Float,
        viewportHeight: Float,
        tajweedEnabled: Boolean,
        accessibleTajweed: Boolean,
        harakatOpacity: Float,
        twoToneHarakat: Boolean,
        hifzMask: String,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        activeAudioMs: Int,
        activeRootStr: String?,
        compareRiwayah: String?,
        adaptiveScale: Float,
        ruledLines: Boolean,
        showChromeBorders: Boolean,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
    ): MidadJsSceneHandle {
        val base = parseOptions(
            layoutMode, themeId, viewportWidth, viewportHeight, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, adaptiveScale,
            36f, 1.85f, ruledLines, ornaments, revealedPackedWords, mutashabihatKeys,
        )
        val opts = base.copy(
            accessibleTajweed = accessibleTajweed,
            harakatOpacity = harakatOpacity,
            twoToneHarakat = twoToneHarakat,
            activeAudioMs = if (activeAudioMs >= 0) activeAudioMs else null,
            activeRootStr = activeRootStr?.takeIf { it.isNotEmpty() },
            compareRiwayah = compareRiwayah?.takeIf { it.isNotEmpty() },
            chromePack = chrome?.pack,
            studyPack = study?.pack,
            audioTimings = timings?.pack,
            showChromeBorders = showChromeBorders,
        )
        val scene = if (base.layoutMode == MidadLayoutMode.RTL_FACING_SPREAD) {
            MidadLayoutEngine.layoutBookSpread(pageHandle.page, leftPageHandle?.page, glyphsHandle.table, tajweedHandle?.pack, opts)
        } else {
            MidadLayoutEngine.layoutMushafPage(pageHandle.page, glyphsHandle.table, tajweedHandle?.pack, opts)
        }
        return MidadJsSceneHandle(scene, glyphsHandle.table, ornaments?.tableHandle?.table, chrome?.pack)
    }

    fun layoutMushafPageV4(
        pageHandle: MidadJsPageHandle,
        leftPageHandle: MidadJsPageHandle?,
        glyphsHandle: MidadJsGlyphTableHandle,
        tajweedHandle: MidadJsTajweedHandle?,
        ornaments: MidadJsOrnamentsHandle?,
        chrome: MidadJsChromeHandle?,
        study: MidadJsStudyHandle?,
        timings: MidadJsTimingsHandle?,
        layoutMode: String,
        themeId: String,
        viewportWidth: Float,
        viewportHeight: Float,
        tajweedEnabled: Boolean,
        accessibleTajweed: Boolean,
        harakatOpacity: Float,
        twoToneHarakat: Boolean,
        hifzMask: String,
        hideAyahMarkers: Boolean,
        activeQvlLetterIdx: Int,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        activeAudioMs: Int,
        activeRootStr: String?,
        compareRiwayah: String?,
        adaptiveScale: Float,
        ruledLines: Boolean,
        showChromeBorders: Boolean,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
        searchHighlightWords: DoubleArray,
        hifzFeedbackWords: DoubleArray,
        hifzFeedbackCodes: IntArray,
    ): MidadJsSceneHandle {
        val base = parseOptions(
            layoutMode, themeId, viewportWidth, viewportHeight, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, adaptiveScale,
            36f, 1.85f, ruledLines, ornaments, revealedPackedWords, mutashabihatKeys,
        )
        val searchSet = HashSet<Long>(searchHighlightWords.size)
        for (d in searchHighlightWords) searchSet.add(d.toLong())
        val fbMap = HashMap<Long, Int>(hifzFeedbackWords.size)
        val nFb = minOf(hifzFeedbackWords.size, hifzFeedbackCodes.size)
        for (i in 0 until nFb) fbMap[hifzFeedbackWords[i].toLong()] = hifzFeedbackCodes[i]

        val opts = base.copy(
            accessibleTajweed = accessibleTajweed,
            harakatOpacity = harakatOpacity,
            twoToneHarakat = twoToneHarakat,
            activeAudioMs = if (activeAudioMs >= 0) activeAudioMs else null,
            activeRootStr = activeRootStr?.takeIf { it.isNotEmpty() },
            compareRiwayah = compareRiwayah?.takeIf { it.isNotEmpty() },
            chromePack = chrome?.pack,
            studyPack = study?.pack,
            audioTimings = timings?.pack,
            showChromeBorders = showChromeBorders,
            hideAyahMarkers = hideAyahMarkers,
            activeQvlLetterIdx = if (activeQvlLetterIdx >= 0) activeQvlLetterIdx else null,
            searchHighlightWords = searchSet,
            hifzFeedbackByWord = fbMap,
        )
        val scene = if (base.layoutMode == MidadLayoutMode.RTL_FACING_SPREAD) {
            MidadLayoutEngine.layoutBookSpread(pageHandle.page, leftPageHandle?.page, glyphsHandle.table, tajweedHandle?.pack, opts)
        } else {
            MidadLayoutEngine.layoutMushafPage(pageHandle.page, glyphsHandle.table, tajweedHandle?.pack, opts)
        }
        return MidadJsSceneHandle(scene, glyphsHandle.table, ornaments?.tableHandle?.table, chrome?.pack)
    }

    fun layoutMushafPageV5(
        pageHandle: MidadJsPageHandle,
        leftPageHandle: MidadJsPageHandle?,
        glyphsHandle: MidadJsGlyphTableHandle,
        leftGlyphsHandle: MidadJsGlyphTableHandle?,
        tajweedHandle: MidadJsTajweedHandle?,
        leftTajweedHandle: MidadJsTajweedHandle?,
        ornaments: MidadJsOrnamentsHandle?,
        chrome: MidadJsChromeHandle?,
        study: MidadJsStudyHandle?,
        timings: MidadJsTimingsHandle?,
        layoutMode: String,
        themeId: String,
        viewportWidth: Float,
        viewportHeight: Float,
        tajweedEnabled: Boolean,
        accessibleTajweed: Boolean,
        harakatOpacity: Float,
        twoToneHarakat: Boolean,
        hifzMask: String,
        hideAyahMarkers: Boolean,
        activeQvlLetterIdx: Int,
        isolatedTajweedRuleId: Int,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        activeAudioMs: Int,
        activeRootStr: String?,
        compareRiwayah: String?,
        adaptiveScale: Float,
        ruledLines: Boolean,
        showChromeBorders: Boolean,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
        searchHighlightWords: DoubleArray,
        hifzFeedbackWords: DoubleArray,
        hifzFeedbackCodes: IntArray,
    ): MidadJsSceneHandle {
        val base = parseOptions(
            layoutMode, themeId, viewportWidth, viewportHeight, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, adaptiveScale,
            36f, 1.85f, ruledLines, ornaments, revealedPackedWords, mutashabihatKeys,
        )
        val searchSet = HashSet<Long>(searchHighlightWords.size)
        for (d in searchHighlightWords) searchSet.add(d.toLong())
        val fbMap = HashMap<Long, Int>(hifzFeedbackWords.size)
        val nFb = minOf(hifzFeedbackWords.size, hifzFeedbackCodes.size)
        for (i in 0 until nFb) fbMap[hifzFeedbackWords[i].toLong()] = hifzFeedbackCodes[i]

        val opts = base.copy(
            accessibleTajweed = accessibleTajweed,
            harakatOpacity = harakatOpacity,
            twoToneHarakat = twoToneHarakat,
            activeAudioMs = if (activeAudioMs >= 0) activeAudioMs else null,
            activeRootStr = activeRootStr?.takeIf { it.isNotEmpty() },
            compareRiwayah = compareRiwayah?.takeIf { it.isNotEmpty() },
            chromePack = chrome?.pack,
            studyPack = study?.pack,
            audioTimings = timings?.pack,
            showChromeBorders = showChromeBorders,
            hideAyahMarkers = hideAyahMarkers,
            activeQvlLetterIdx = if (activeQvlLetterIdx >= 0) activeQvlLetterIdx else null,
            isolatedTajweedRuleId = if (isolatedTajweedRuleId > 0) isolatedTajweedRuleId else null,
            searchHighlightWords = searchSet,
            hifzFeedbackByWord = fbMap,
        )
        val isSpread = base.layoutMode == MidadLayoutMode.RTL_FACING_SPREAD && leftPageHandle != null
        val effTable = if (isSpread) {
            MidadLayoutEngine.mergeGlyphTablesForSpread(glyphsHandle.table, leftGlyphsHandle?.table)
        } else {
            glyphsHandle.table
        }
        val scene = if (base.layoutMode == MidadLayoutMode.RTL_FACING_SPREAD) {
            MidadLayoutEngine.layoutBookSpread(
                rightPage = pageHandle.page,
                leftPage = leftPageHandle?.page,
                glyphTable = glyphsHandle.table,
                tajweed = tajweedHandle?.pack,
                options = opts,
                leftGlyphTable = leftGlyphsHandle?.table,
                leftTajweed = leftTajweedHandle?.pack,
            )
        } else {
            MidadLayoutEngine.layoutMushafPage(pageHandle.page, glyphsHandle.table, tajweedHandle?.pack, opts)
        }
        return MidadJsSceneHandle(scene, effTable, ornaments?.tableHandle?.table, chrome?.pack)
    }

    fun layoutAyahSurahRangeV2(
        runsHandle: MidadJsWordRunHandle,
        glyphsHandle: MidadJsGlyphTableHandle,
        tajweedHandle: MidadJsTajweedHandle?,
        chrome: MidadJsChromeHandle?,
        study: MidadJsStudyHandle?,
        timings: MidadJsTimingsHandle?,
        surahNo: Int,
        startAyah: Int,
        endAyah: Int,
        themeId: String,
        viewportWidth: Float,
        tajweedEnabled: Boolean,
        accessibleTajweed: Boolean,
        knuthPlassDp: Boolean,
        harakatOpacity: Float,
        twoToneHarakat: Boolean,
        hifzMask: String,
        hifzPacerCutoff: Int,
        activeSurah: Int,
        activeAyah: Int,
        activeWordPos: Int,
        activeAudioMs: Int,
        activeRootStr: String?,
        compareRiwayah: String?,
        ayahFontScalePx: Float,
        lineHeightMultiplier: Float,
        ruledLines: Boolean,
        revealedPackedWords: DoubleArray,
        mutashabihatKeys: IntArray,
    ): MidadJsSceneHandle {
        val base = parseOptions(
            "READING", themeId, viewportWidth, 0f, tajweedEnabled,
            hifzMask, activeSurah, activeAyah, activeWordPos, 1f,
            ayahFontScalePx, lineHeightMultiplier, ruledLines, null, revealedPackedWords, mutashabihatKeys,
        )
        val opts = base.copy(
            knuthPlassDp = knuthPlassDp,
            accessibleTajweed = accessibleTajweed,
            harakatOpacity = harakatOpacity,
            twoToneHarakat = twoToneHarakat,
            hifzPacerCutoffWordIdx = if (hifzPacerCutoff >= 0) hifzPacerCutoff else null,
            activeAudioMs = if (activeAudioMs >= 0) activeAudioMs else null,
            activeRootStr = activeRootStr?.takeIf { it.isNotEmpty() },
            compareRiwayah = compareRiwayah?.takeIf { it.isNotEmpty() },
            chromePack = chrome?.pack,
            studyPack = study?.pack,
            audioTimings = timings?.pack,
        )
        val ayahs = runsHandle.pack.surah(surahNo).filter { it.ayah in startAyah..endAyah }
        val scene = MidadLayoutEngine.layoutAyahRuns(ayahs, runsHandle.pack, glyphsHandle.table, tajweedHandle?.pack, opts)
        return MidadJsSceneHandle(scene, glyphsHandle.table, null, chrome?.pack)
    }
}
