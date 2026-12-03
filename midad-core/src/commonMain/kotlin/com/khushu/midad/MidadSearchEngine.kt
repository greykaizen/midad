package com.khushu.midad

import kotlin.math.min

data class MidadSearchHit(
    val surah: Int,
    val ayah: Int,
    val pageNumber: Int,
    val wordPos: Int,
    val snippet: String,
    val isRootMatch: Boolean = false,
)

/**
 * In-memory normalized Arabic phrase + triliteral root search index decoded from `study/search.matx`.
 */
class MidadSearchIndex(
    val surahs: IntArray,
    val ayahs: IntArray,
    val pages: IntArray,
    val wordCounts: IntArray,
    val ayahTexts: Array<String>,
    val roots: Map<String, IntArray>, // packed `(ayahIdx shl 8) or wordPos`
) {
    val ayahCount: Int get() = surahs.size
    val rootCount: Int get() = roots.size

    fun searchPhrase(query: String, limit: Int = 50): List<MidadSearchHit> {
        val q = normalizeArabic(query)
        if (q.isEmpty()) return emptyList()
        val out = ArrayList<MidadSearchHit>(min(limit, 32))
        for (i in ayahTexts.indices) {
            val txt = ayahTexts[i]
            val pos = txt.indexOf(q)
            if (pos >= 0) {
                // Estimate 1-based wordPos by counting spaces before match
                var wpos = 1
                for (k in 0 until pos) {
                    if (txt[k] == ' ') wpos++
                }
                out.add(
                    MidadSearchHit(
                        surah = surahs[i],
                        ayah = ayahs[i],
                        pageNumber = pages[i],
                        wordPos = wpos,
                        snippet = txt,
                        isRootMatch = false,
                    )
                )
                if (out.size >= limit) break
            }
        }
        return out
    }

    fun searchRoot(rootQuery: String, limit: Int = 100): List<MidadSearchHit> {
        val rn = normalizeArabic(rootQuery).replace(" ", "")
        if (rn.isEmpty()) return emptyList()
        val postings = roots[rn] ?: return emptyList()
        val cap = min(limit, postings.size)
        val out = ArrayList<MidadSearchHit>(cap)
        for (k in 0 until cap) {
            val packed = postings[k]
            val aidx = packed ushr 8
            val wp = packed and 0xFF
            if (aidx !in surahs.indices) continue
            out.add(
                MidadSearchHit(
                    surah = surahs[aidx],
                    ayah = ayahs[aidx],
                    pageNumber = pages[aidx],
                    wordPos = wp,
                    snippet = ayahTexts[aidx],
                    isRootMatch = true,
                )
            )
        }
        return out
    }

    fun search(query: String, limit: Int = 60): List<MidadSearchHit> {
        val q = normalizeArabic(query)
        if (q.isEmpty()) return emptyList()
        val rootHits = if (!q.contains(' ') && q.length in 2..4) searchRoot(q, limit) else emptyList()
        if (rootHits.isNotEmpty() && rootHits.size >= limit) return rootHits
        val seenAyahs = HashSet<Int>(rootHits.size * 2)
        for (h in rootHits) seenAyahs.add(h.surah * 1000 + h.ayah)
        val phraseHits = searchPhrase(q, limit)
        if (rootHits.isEmpty()) return phraseHits
        val combined = ArrayList<MidadSearchHit>(min(limit, rootHits.size + phraseHits.size))
        combined.addAll(rootHits)
        for (ph in phraseHits) {
            if (combined.size >= limit) break
            if (seenAyahs.add(ph.surah * 1000 + ph.ayah)) combined.add(ph)
        }
        return combined
    }

    companion object {
        private val ORTHO_FOLDS = arrayOf(
            "\u0630\u0627\u0644\u0643" to "\u0630\u0644\u0643", // ذالك -> ذلك
            "\u0647\u0627\u0630" to "\u0647\u0630",             // هاذ -> هذ
            "\u0631\u062D\u0645\u0627\u0646" to "\u0631\u062D\u0645\u0646", // رحمان -> رحمن
            "\u0644\u0627\u0643\u0646" to "\u0644\u0643\u0646", // لاكن -> لكن
        )

        fun normalizeArabic(raw: String): String {
            val sb = StringBuilder(raw.length)
            var prevSpace = true
            for (ch in raw) {
                val code = ch.code
                val isMark = (code in 0x0610..0x061A) ||
                    (code in 0x064B..0x065F) ||
                    code == 0x0640 ||
                    code == 0x0670 ||
                    (code in 0x06D6..0x06ED) ||
                    (code in 0x08D3..0x08FF) ||
                    (code in 0xFE70..0xFE7F) ||
                    code == 0x06DD || code == 0x06DE || code == 0x06E9
                if (isMark) continue
                val norm = when (ch) {
                    '\u0623', '\u0625', '\u0622', '\u0671' -> '\u0627'
                    '\u0649' -> '\u064A'
                    '\u0629' -> '\u0647'
                    '\u0624' -> '\u0648'
                    '\u0626' -> '\u064A'
                    else -> ch
                }
                if (norm.isWhitespace()) {
                    if (!prevSpace) {
                        sb.append(' ')
                        prevSpace = true
                    }
                } else {
                    sb.append(norm)
                    prevSpace = false
                }
            }
            if (sb.isNotEmpty() && sb[sb.length - 1] == ' ') {
                sb.setLength(sb.length - 1)
            }
            if (sb.isEmpty()) return ""
            val tokens = sb.toString().split(' ')
            val out = StringBuilder(sb.length)
            for (i in tokens.indices) {
                var w = tokens[i]
                for ((src, dst) in ORTHO_FOLDS) {
                    if (w.contains(src)) w = w.replace(src, dst)
                }
                if (w != "\u0627\u0644\u0627\u0647\u0644\u0647" && w.contains("\u0627\u0644\u0627\u0647")) {
                    w = w.replace("\u0627\u0644\u0627\u0647", "\u0627\u0644\u0647")
                }
                if (i > 0) out.append(' ')
                out.append(w)
            }
            return out.toString()
        }
    }
}

/**
 * Word-by-word English gloss & transliteration pack decoded from `study/wbw_en.mwbw`.
 */
class MidadWordByWordPack(
    val lang: String,
    val glosses: Array<String>,
    val translits: Array<String>,
    val ayahIds: IntArray,
    val verseStarts: IntArray,
    val verseCounts: IntArray,
    val wordGlossIdx: IntArray,
    val wordTranslitIdx: IntArray,
) {
    private val indexByAyahId: HashMap<Int, Int> by lazy {
        HashMap<Int, Int>(ayahIds.size).apply {
            for (i in ayahIds.indices) put(ayahIds[i], i)
        }
    }

    val verseCount: Int get() = ayahIds.size
    val wordCount: Int get() = wordGlossIdx.size

    /** Lookup 1-based wordPos (`1..wc`) in `(surah, ayah)` -> `(gloss, transliteration)` or null. */
    fun wordGloss(surah: Int, ayah: Int, wordPos1Based: Int): Pair<String, String>? {
        val vi = indexByAyahId[surah * 1000 + ayah] ?: return null
        val ordinal = wordPos1Based - 1
        if (ordinal !in 0 until verseCounts[vi]) return null
        val off = verseStarts[vi] + ordinal
        return glosses[wordGlossIdx[off]] to translits[wordTranslitIdx[off]]
    }
}
