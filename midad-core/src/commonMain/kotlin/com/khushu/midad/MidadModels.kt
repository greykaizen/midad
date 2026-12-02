package com.khushu.midad

import kotlin.jvm.JvmInline

enum class MidadLayoutMode {
    PRINTED,
    FITTED,
    ADAPTIVE,
    READING,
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
) {
    LIGHT("light", "#FFFFFF", "#151515", "#5C6470", "#2E0F7B58", "#D9E2EC", "#D0D7DE", false),
    WARM_PAPER("paper", "#FFF6DF", "#1F1A12", "#6E5D47", "#3300A360", "#EADCC0", "#DFCFAF", false),
    SEPIA("sepia", "#F4ECD8", "#2B2115", "#766248", "#339E6B24", "#E0D1B4", "#D2C09D", false),
    DARK("dark", "#1C1E21", "#F2F4F7", "#9CA3AF", "#3834D399", "#31363F", "#2D323B", true),
    AMOLED("amoled", "#000000", "#F8FAFC", "#94A3B8", "#4034D399", "#1E293B", "#1E293B", true),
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

data class MidadGlyph(
    val nativeGid: Int,
    val variantTag: Int,
    val path: MidadPathData,
)

class MidadGlyphTable(
    val quant: Int,
    val unitsPerEm: Float,
    val ascender: Float,
    val descender: Float,
    val glyphs: List<MidadGlyph>,
    /** Keyed by `(glyphIdx.toLong() shl 8) or (pieceCount.toLong() and 0xFFL)` -> RTL sub-letter paths. */
    val cutLigatures: Map<Long, List<MidadPathData>>,
) {
    fun cutPieces(glyphIdx: Int, letterCount: Int): List<MidadPathData>? =
        cutLigatures[cutKey(glyphIdx, letterCount)]

    companion object {
        fun cutKey(glyphIdx: Int, pieceCount: Int): Long =
            (glyphIdx.toLong() shl 8) or (pieceCount.toLong() and 0xFFL)
    }
}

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
}

data class MidadUniqueWord(
    val text: String,
    val advance: Float,
    val minX: Float,
    val minY: Float,
    val maxX: Float,
    val maxY: Float,
    val steps: List<MidadGlyphStep>,
)

data class MidadAyahToken(
    val uniqueWordIdx: Int,
    val tokenType: MidadTokenType,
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
}

class MidadPage(
    val quant: Int,
    val pageNumber: Int,
    val pageWidth: Float,
    val pageHeight: Float,
    val lines: List<MidadPageLine>,
    val words: List<MidadPageWord>,
    val glyphs: List<MidadPlacedGlyph>,
)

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
}
