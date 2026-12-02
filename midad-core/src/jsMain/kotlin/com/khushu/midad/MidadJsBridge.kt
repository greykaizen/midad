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
    val cutLigatureCount: Int get() = table.cutLigatures.size

    private val fullPathCache = HashMap<Int, String>()
    private val cutPathCache = HashMap<Long, String>()

    fun glyphSvgPath(glyphIdx: Int): String =
        fullPathCache.getOrPut(glyphIdx) { MidadSvgExporter.pathToSvgD(table.glyphs[glyphIdx].path) }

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
class MidadJsSceneHandle(
    internal val scene: MidadLayoutEngine.RenderScene,
    internal val primaryTable: MidadGlyphTable,
    internal val ornamentsTable: MidadGlyphTable?,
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
        val ruleJson = if (rule != null) {
            "{\"id\":${rule.id},\"key\":\"${rule.key}\",\"name\":\"${rule.name}\",\"lightHex\":\"${rule.lightHex}\",\"darkHex\":\"${rule.darkHex}\",\"description\":\"${rule.description.replace("\"", "\\\"")}\"}"
        } else {
            "null"
        }
        return "{\"surah\":${hb.surahNo},\"ayah\":${hb.ayahNo},\"wordPos\":${hb.wordPos},\"wordKey\":${hb.wordKeyPacked.toDouble()},\"tokenType\":\"${hb.tokenType.name}\",\"text\":\"$escText\",\"minX\":${hb.minX},\"minY\":${hb.minY},\"maxX\":${hb.maxX},\"maxY\":${hb.maxY},\"tajweed\":$ruleJson}"
    }

    fun exportSvg(): String = MidadSvgExporter.exportSvg(scene, primaryTable, ornamentsTable)
}

@JsExport
object MidadJsBridge {

    fun decodeMag1(bytes: ByteArray): MidadJsGlyphTableHandle =
        MidadJsGlyphTableHandle(MidadPackCodec.decodeMag1(bytes))

    fun decodeMar1(bytes: ByteArray): MidadJsWordRunHandle =
        MidadJsWordRunHandle(MidadPackCodec.decodeMar1(bytes))

    fun decodeMap1(bytes: ByteArray): MidadJsPageHandle =
        MidadJsPageHandle(MidadPackCodec.decodeMap1(bytes))

    fun decodeMas1(bytes: ByteArray): MidadJsTajweedHandle =
        MidadJsTajweedHandle(MidadPackCodec.decodeMas1(bytes))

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
}
