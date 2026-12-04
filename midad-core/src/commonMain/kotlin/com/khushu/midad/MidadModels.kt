package com.khushu.midad

import kotlin.jvm.JvmInline

enum class MidadLayoutMode {
    PRINTED,
    FITTED,
    ADAPTIVE,
    READING,
    RTL_FACING_SPREAD,
}

enum class MidadAtomKind(val code: Int) {
    BASE(0),
    DOT(1),
    HARAKAT(2),
    WAQF(3),
    MEDALLION(4);

    companion object {
        fun fromCode(code: Int): MidadAtomKind = entries.firstOrNull { it.code == code } ?: BASE
    }
}

enum class MidadThemePreset(
    val id: String,
    val backgroundHex: String,
    val inkHex: String,
    val secondaryInkHex: String,
    val highlightBgHex: String,
    val maskFillHex: String,
    val ruleLineHex: String,
    val isDark: Boolean,
    val harakatHex: String = secondaryInkHex,
    val chromeHex: String = "#9A6B16",
) {
    LIGHT("light", "#FFFFFF", "#151515", "#5C6470", "#2E0F7B58", "#D9E2EC", "#D0D7DE", false, "#375A7F", "#2D6A4F"),
    WARM_PAPER("paper", "#FFF6DF", "#1F1A12", "#6E5D47", "#3300A360", "#EADCC0", "#DFCFAF", false, "#8F5733", "#9A6B16"),
    SEPIA("sepia", "#F4ECD8", "#2B2115", "#766248", "#339E6B24", "#E0D1B4", "#D2C09D", false, "#8A462C", "#8A6623"),
    DARK("dark", "#1C1E21", "#F2F4F7", "#9CA3AF", "#3834D399", "#31363F", "#2D323B", true, "#D8AA6C", "#D4AF37"),
    AMOLED("amoled", "#000000", "#F8FAFC", "#94A3B8", "#4034D399", "#1E293B", "#1E293B", true, "#E0B974", "#E2B93B"),
    EMERALD_NIGHT("emerald", "#061E16", "#D9EFE4", "#7BB097", "#4034D399", "#0D2B20", "#113B2C", true, "#6ED8AE", "#D4AF37"),
}

enum class MidadHifzMaskMode {
    NONE,
    WORDS,
    AYAHS,
    FIRST_LETTER,
}

enum class MidadTokenType(val code: Int) {
    WORD(0),
    AYAH_MARKER(1),
    WAQF_SIGN(2),
    SAJDAH(3),
    RUB_EL_HIZB(4);

    companion object {
        fun fromCode(code: Int): MidadTokenType =
            entries.firstOrNull { it.code == code } ?: WORD
    }
}

enum class MidadLineType(val code: Int) {
    AYAH(0),
    SURAH_NAME(1),
    BASMALLAH(2);

    companion object {
        fun fromCode(code: Int): MidadLineType =
            entries.firstOrNull { it.code == code } ?: AYAH
    }
}

@JvmInline
value class WordKeyPacked(val packed: Long) {
    val surah: Int get() = ((packed ushr 32) and 0xFFFFL).toInt()
    val ayah: Int get() = ((packed ushr 16) and 0xFFFFL).toInt()
    val wordPos: Int get() = (packed and 0xFFFFL).toInt()

    companion object {
        fun of(surah: Int, ayah: Int, wordPos: Int): WordKeyPacked =
            WordKeyPacked(((surah.toLong() and 0xFFFFL) shl 32) or ((ayah.toLong() and 0xFFFFL) shl 16) or (wordPos.toLong() and 0xFFFFL))
    }
}

/**
 * Compact flat path geometry: ops are 0=M, 1=L, 2=Q, 3=C, 4=Z.
 * Coordinates live consecutively in [coords] (2 floats per M/L, 4 per Q, 6 per C, 0 per Z).
 */
class MidadPathData(
    val ops: ByteArray,
    val coords: FloatArray,
    val minX: Float,
    val minY: Float,
    val maxX: Float,
    val maxY: Float,
)

data class MidadAtom(
    val kind: MidadAtomKind,
    val windingMeta: Int,
    val path: MidadPathData,
) {
    val outerLoops: Int get() = (windingMeta ushr 4) and 0x0F
    val innerHoles: Int get() = windingMeta and 0x0F
}

data class MidadAtomRef(
    val atomIdx: Int,
    val offsetX: Float,
    val offsetY: Float,
    val isShared: Boolean = false,
    val scaleX: Float = 1f,
    val scaleY: Float = 1f,
)

class MidadSclxDeltas(
    val adv50: Float,
    val adv100: Float,
    val adv200: Float,
    val points50Delta: FloatArray,
    val points200Delta: FloatArray,
)

class MidadGlyph(
    val nativeGid: Int,
    val variantTag: Int,
    initialPath: MidadPathData? = null,
    val atomRefs: List<MidadAtomRef> = emptyList(),
    val sclxDeltas: MidadSclxDeltas? = null,
    val minX: Float = initialPath?.minX ?: 0f,
    val minY: Float = initialPath?.minY ?: 0f,
    val maxX: Float = initialPath?.maxX ?: 0f,
    val maxY: Float = initialPath?.maxY ?: 0f,
    private val lazyPathBuilder: (() -> MidadPathData)? = null,
) {
    private var cachedPath: MidadPathData? = initialPath

    val path: MidadPathData
        get() {
            val c = cachedPath
            if (c != null) return c
            val built = lazyPathBuilder?.invoke() ?: MidadPathData(ByteArray(0), FloatArray(0), minX, minY, maxX, maxY)
            cachedPath = built
            return built
        }

    fun hasMaterializedPath(): Boolean = cachedPath != null

    fun interpolatePath(sclx: Float): MidadPathData {
        val base = path
        val sd = sclxDeltas ?: return base
        val clamped = sclx.coerceIn(50f, 200f)
        if (kotlin.math.abs(clamped - 100f) < 0.05f) return base
        val deltas = if (clamped < 100f) sd.points50Delta else sd.points200Delta
        val t = if (clamped < 100f) (100f - clamped) / 50f else (clamped - 100f) / 100f
        if (deltas.size != base.coords.size) return base
        val out = FloatArray(base.coords.size)
        for (i in out.indices) {
            out[i] = base.coords[i] + deltas[i] * t
        }
        return MidadPathData(base.ops, out, base.minX, base.minY, base.maxX, base.maxY)
    }
}

class MidadGlyphTable(
    val quant: Int,
    val unitsPerEm: Float,
    val ascender: Float,
    val descender: Float,
    val glyphs: List<MidadGlyph>,
    /** Keyed by `(glyphIdx.toLong() shl 8) or (pieceCount.toLong() and 0xFFL)` -> RTL sub-letter paths. */
    val cutLigatures: Map<Long, List<MidadPathData>>,
    val atoms: List<MidadAtom> = emptyList(),
    val sharedAtoms: List<MidadAtom> = emptyList(),
    val atomBank: MidadAtomBank? = null,
    val sharedAtomBank: MidadAtomBank? = null,
) {
    fun resolveAtom(atomIdx: Int, isShared: Boolean): MidadAtom? =
        if (isShared) {
            sharedAtomBank?.atomFor(atomIdx) ?: sharedAtoms.getOrNull(atomIdx)
        } else {
            atomBank?.atomFor(atomIdx) ?: atoms.getOrNull(atomIdx)
        }

    fun resolveAtomKindCode(atomIdx: Int, isShared: Boolean): Int =
        if (isShared) {
            sharedAtomBank?.kindCode(atomIdx) ?: sharedAtoms.getOrNull(atomIdx)?.kind?.code ?: 0
        } else {
            atomBank?.kindCode(atomIdx) ?: atoms.getOrNull(atomIdx)?.kind?.code ?: 0
        }

    fun resolveAtomWidth(atomIdx: Int, isShared: Boolean): Float =
        if (isShared) {
            sharedAtomBank?.width(atomIdx) ?: sharedAtoms.getOrNull(atomIdx)?.path?.let { it.maxX - it.minX } ?: 0f
        } else {
            atomBank?.width(atomIdx) ?: atoms.getOrNull(atomIdx)?.path?.let { it.maxX - it.minX } ?: 0f
        }

    fun resolveAtomHeight(atomIdx: Int, isShared: Boolean): Float =
        if (isShared) {
            sharedAtomBank?.height(atomIdx) ?: sharedAtoms.getOrNull(atomIdx)?.path?.let { it.maxY - it.minY } ?: 0f
        } else {
            atomBank?.height(atomIdx) ?: atoms.getOrNull(atomIdx)?.path?.let { it.maxY - it.minY } ?: 0f
        }

    fun hasAnyAtoms(): Boolean =
        (atomBank?.count ?: 0) > 0 || (sharedAtomBank?.count ?: 0) > 0 || atoms.isNotEmpty() || sharedAtoms.isNotEmpty()

    fun cutPieces(glyphIdx: Int, letterCount: Int): List<MidadPathData>? =
        cutLigatures[cutKey(glyphIdx, letterCount)]

    companion object {
        fun cutKey(glyphIdx: Int, pieceCount: Int): Long =
            (glyphIdx.toLong() shl 8) or (pieceCount.toLong() and 0xFFL)
    }
}

data class MidadSkeletonToken(
    val stringIdx: Int,
    val tokenType: MidadTokenType,
    val waqfCode: Int,
)

data class MidadSkeletonAyah(
    val surah: Int,
    val ayah: Int,
    val tokens: List<MidadSkeletonToken>,
)

class MidadScriptTable(
    val scriptCode: String,
    val textSha256: String,
    val strings: List<String>,
    val skeleton: List<MidadSkeletonAyah>? = null,
)

data class MidadQvlLetter(
    val wordIdx: Int,
    val charStart: Int,
    val charLen: Int,
    val codepoint: Int,
    val minX: Float,
    val minY: Float,
    val maxX: Float,
    val maxY: Float,
)

class MidadJuzArchive(
    val juzNo: Int,
    /** Map from 1-based Mushaf page number to `(mapBytes, magBytes)`. */
    val pages: Map<Int, Pair<ByteArray, ByteArray>>,
    val qvlPages: Map<Int, ByteArray> = emptyMap(),
    val localAtomBank: MidadAtomBank? = null,
)

data class MidadGlyphStep(
    val glyphIdx: Int,
    val xAdvance: Float,
    val xOffset: Float,
    val yOffset: Float,
    val charStart: Int,
    val charEnd: Int,
    val flags: Int,
    val clusterLetterCount: Int,
) {
    val isMark: Boolean get() = (flags and 1) != 0
    val isLigature: Boolean get() = (flags and 2) != 0
    val colrRuleId: Int get() = (flags ushr 4) and 0x0F
}

data class MidadUniqueWord(
    val text: String,
    val advance: Float,
    val minX: Float,
    val minY: Float,
    val maxX: Float,
    val maxY: Float,
    val steps: List<MidadGlyphStep>,
    val elasticity: Int = 0,
    val ss01AltIdx: Int = 0,
)

data class MidadAyahToken(
    val uniqueWordIdx: Int,
    val tokenType: MidadTokenType,
    val waqfCode: Int = 0,
)

data class MidadAyahRun(
    val surah: Int,
    val ayah: Int,
    val tokens: List<MidadAyahToken>,
)

class MidadWordRunPack(
    val quant: Int,
    val fontId: String,
    val scriptCode: String,
    val textSha256: String,
    val uniqueWords: List<MidadUniqueWord>,
    val ayahs: List<MidadAyahRun>,
) {
    private val ayahIndex: Map<Int, MidadAyahRun> by lazy {
        ayahs.associateBy { it.surah * 1000 + it.ayah }
    }

    fun ayah(surah: Int, ayah: Int): MidadAyahRun? = ayahIndex[surah * 1000 + ayah]
    fun surah(surahNo: Int): List<MidadAyahRun> = ayahs.filter { it.surah == surahNo }
}

data class MidadPageLine(
    val lineNumber: Int,
    val lineType: MidadLineType,
    val isCentered: Boolean,
    val surahNo: Int,
    val juzNo: Int,
    val hizbNo: Int,
    val inkTop: Float,
    val inkBottom: Float,
    val contentLeft: Float,
    val contentRight: Float,
    val firstWordIdx: Int,
    val wordCount: Int,
    val topSkyline: FloatArray = FloatArray(0),
    val bottomSkyline: FloatArray = FloatArray(0),
)

data class MidadPageWord(
    val surahNo: Int,
    val ayahNo: Int,
    val wordPos: Int,
    val tokenType: MidadTokenType,
    val text: String,
    val x: Float,
    val y: Float,
    val advance: Float,
    val minX: Float,
    val minY: Float,
    val maxX: Float,
    val maxY: Float,
    val firstGlyphIdx: Int,
    val glyphCount: Int,
    val waqfCode: Int = 0,
)

data class MidadMarginalia(
    val kind: Int, // 1=RUB_EL_HIZB, 2=RUKU, 3=SAJDAH, 4=JUZ_CORNER, 5=MANZIL
    val unitNo: Int,
    val subQuarter: Int,
    val anchorLine: Int,
    val surah: Int,
    val ayah: Int,
)

data class MidadPlacedGlyph(
    val glyphIdx: Int,
    val x: Float,
    val y: Float,
    val charStart: Int,
    val charEnd: Int,
    val flags: Int,
    val clusterLetterCount: Int,
) {
    val isMark: Boolean get() = (flags and 1) != 0
    val isLigature: Boolean get() = (flags and 2) != 0
    val colrRuleId: Int get() = (flags ushr 4) and 0x0F
}

class MidadPage(
    val quant: Int,
    val pageNumber: Int,
    val pageWidth: Float,
    val pageHeight: Float,
    val lines: List<MidadPageLine>,
    val words: List<MidadPageWord>,
    val glyphs: List<MidadPlacedGlyph>,
    val marginalia: List<MidadMarginalia> = emptyList(),
    val qvlLetters: List<MidadQvlLetter> = emptyList(),
) {
    fun withQvlLetters(letters: List<MidadQvlLetter>): MidadPage =
        MidadPage(quant, pageNumber, pageWidth, pageHeight, lines, words, glyphs, marginalia, letters)
}

data class MidadTajweedSpan(
    val charStart: Int,
    val charEnd: Int,
    val ruleId: Int,
)

class MidadTajweedPack(
    val scriptCode: String,
    val textSha256: String,
    val spansByWord: Map<WordKeyPacked, List<MidadTajweedSpan>>,
) {
    fun spansFor(surah: Int, ayah: Int, wordPos: Int): List<MidadTajweedSpan> =
        spansByWord[WordKeyPacked.of(surah, ayah, wordPos)].orEmpty()
}

object MidadTajweedPalette {
    data class RuleInfo(
        val id: Int,
        val key: String,
        val name: String,
        val lightHex: String,
        val darkHex: String,
        val description: String,
    )

    val RULES: Map<Int, RuleInfo> = listOf(
        RuleInfo(1, "ghunnah", "Ghunnah", "#00A360", "#34D399", "Nasalized sound held for 2 counts on Noon/Meem Mushaddadah."),
        RuleInfo(2, "qalqalah", "Qalqalah", "#2563EB", "#60A5FA", "Echoing bounce on [ق ط ب ج د] when carrying sukoon or at pause."),
        RuleInfo(3, "iqlab", "Iqlab", "#EA580C", "#FB923C", "Noon Sakinah/Tanween before ب turns into a hidden Meem with Ghunnah."),
        RuleInfo(4, "idgham", "Idgham (with Ghunnah)", "#DB2777", "#F472B6", "Merging Noon Sakinah/Tanween into [ي ن م و] with 2-beat Ghunnah."),
        RuleInfo(5, "idgham_wo_ghunnah", "Idgham (without Ghunnah)", "#DC2626", "#F87171", "Merging Noon Sakinah/Tanween into [ل ر] cleanly without Ghunnah."),
        RuleInfo(6, "ikhfa", "Ikhfa", "#CA8A04", "#FACC15", "Hiding Noon Sakinah/Tanween before the 15 Ikhfa letters with 2-beat Ghunnah."),
        RuleInfo(7, "madd_normal", "Madd (2–5 beats)", "#0D9488", "#2DD4BF", "Natural or permissible elongation."),
        RuleInfo(8, "madd_necessary", "Madd Lazim / Obligatory", "#9333EA", "#C084FC", "Obligatory 4–6 count elongation."),
        RuleInfo(9, "laam_shamsiyah", "Laam Shamsiyah", "#6B7280", "#9CA3AF", "Assimilated silent Laam of the definite article."),
        RuleInfo(10, "silent", "Silent / Hamzatul Wasl", "#9CA3AF", "#6B7280", "Silent letter or connecting Hamza elided in continuous reading."),
    ).associateBy { it.id }

    fun colorFor(ruleId: Int, isDark: Boolean): String? = when (ruleId) {
        11 -> if (isDark) "#1E352D" else "#D8E9D8"
        12 -> if (isDark) "#F472B6" else "#FF0080"
        else -> RULES[ruleId]?.let { if (isDark) it.darkHex else it.lightHex }
    }

    /** Colorblind-safe geometric glyph marker keys placed above rule syllables when accessibility mode is active. */
    fun patternFor(ruleId: Int): String? = when (ruleId) {
        1 -> "double_dot"
        2 -> "diamond"
        3 -> "triangle"
        4 -> "wave"
        5 -> "slash_bar"
        6 -> "hollow_ring"
        7 -> "short_bar"
        8 -> "double_bar"
        else -> null
    }
}

data class MidadChromeItem(
    val key: String,
    val kind: Int,
    val path: MidadPathData,
)

class MidadChromePack(
    val quant: Int,
    val items: List<MidadChromeItem>,
) {
    private val byKey: Map<String, MidadChromeItem> by lazy { items.associateBy { it.key } }
    fun item(key: String): MidadChromeItem? = byKey[key]
    fun surahBanner(surahNo: Int): MidadChromeItem? = byKey["surah_${surahNo.toString().padStart(3, '0')}"]
}

data class MidadWordTimingSegment(val wordPos1: Int, val startMs: Int, val endMs: Int)
data class MidadVerseTiming(val surah: Int, val ayah: Int, val startMs: Int, val endMs: Int, val segments: List<MidadWordTimingSegment>)

class MidadAudioTimingsPack(
    val reciter: String,
    val verses: List<MidadVerseTiming>,
) {
    private val byAyah: Map<Int, MidadVerseTiming> by lazy { verses.associateBy { it.surah * 1000 + it.ayah } }
    fun verse(surah: Int, ayah: Int): MidadVerseTiming? = byAyah[surah * 1000 + ayah]
}

data class MidadMutashabihatOcc(val surah: Int, val ayah: Int, val wStart1: Int, val wEnd1: Int)
data class MidadMutashabihatGroup(val phraseId: Int, val anchorSurah: Int, val anchorAyah: Int, val occurrences: List<MidadMutashabihatOcc>)

class MidadStudyPack(
    val roots: List<String>,
    val wordRoots: Map<Long, Int>,
    val mutashabihat: List<MidadMutashabihatGroup>,
    val riwayahDiffs: Map<String, Map<Long, Int>>,
) {
    fun rootForWord(surah: Int, ayah: Int, wordPos: Int): String? {
        val idx = wordRoots[WordKeyPacked.of(surah, ayah, wordPos).packed] ?: return null
        return roots.getOrNull(idx)
    }

    fun diffKindForWord(riwayah: String, surah: Int, ayah: Int, wordPos: Int): Int =
        riwayahDiffs[riwayah]?.get(WordKeyPacked.of(surah, ayah, wordPos).packed) ?: 0
}

data class MidadSlugAtomDesc(val width: Float, val height: Float, val hBands: Int, val vBands: Int, val hStart: Int, val vStart: Int)

class MidadSlugBuffer(
    val atoms: List<MidadSlugAtomDesc>,
    val bandRefStarts: IntArray,
    val bandRefCounts: IntArray,
    val curveFloats: FloatArray, // 6 floats per curve: p0x, p0y, p1x, p1y, p2x, p2y
    val bandRefs: IntArray,
)

class MidadBlockArchive(
    val blockIdx: Int,
    val editionClass: Int, // 0 = Class A/C, 1 = Class B self-contained
    val localAtomBank: MidadAtomBank?,
    val localGlyphTable: MidadGlyphTable?,
    val localRuns: MidadWordRunPack?,
    val localSpans: MidadTajweedPack?,
    /** Map from 1-based page number to `(mapBytes, magBytes, qvl4Bytes)`. */
    val pages: Map<Int, Triple<ByteArray, ByteArray, ByteArray>>,
)

data class MidadMorphEntry(
    val pos: String,
    val root: String,
    val lemma: String,
    val features: String,
)

class MidadMorphPack(
    val entries: Map<Long, MidadMorphEntry>,
) {
    fun word(surah: Int, ayah: Int, wordPos: Int): MidadMorphEntry? =
        entries[WordKeyPacked.of(surah, ayah, wordPos).packed]
}

class MidadTafsirPack(
    val slug: String,
    val entries: Map<Int, String>,
) {
    fun ayah(surah: Int, ayah: Int): String? = entries[surah * 1000 + ayah]
}

/** Single standalone calligraphy or Mushaf preview specimen inside `specimens.mspec` (`MSPC`). */
data class MidadSpecimenEntry(
    val kind: Int, // 0 = Ayah font (1:5), 1 = Mushaf (Page 3, top lines)
    val id: String,
    val scriptCode: String,
    val page: MidadPage,
    val glyphTable: MidadGlyphTable,
)

/** Feather-light universal bundle of all font and Mushaf previews (`specimens.mspec`). */
class MidadSpecimensPack(
    val version: Int,
    val entries: List<MidadSpecimenEntry>,
    val tajweedByScript: Map<String, MidadTajweedPack>,
) {
    private val ayahById: Map<String, MidadSpecimenEntry> =
        entries.filter { it.kind == 0 }.associateBy { it.id }
    private val mushafById: Map<String, MidadSpecimenEntry> =
        entries.filter { it.kind == 1 }.associateBy { it.id }

    fun ayah(fontId: String): MidadSpecimenEntry? = ayahById[fontId]

    fun mushaf(editionId: String): MidadSpecimenEntry? = mushafById[editionId]

    fun tajweed(scriptCode: String): MidadTajweedPack? = tajweedByScript[scriptCode]
}
