package com.khushu.midad

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * Pure Kotlin vector layout & styling engine for MIDAD1 packs.
 * Handles Printed, Fitted, Adaptive (word-reflowed Mushaf), and Reading (Ayah flow) modes,
 * plus Theme, Tajweed (with cut-ligature piece coloring), Hifz masks, RecitationFocus,
 * Mutashabihat accents, ornamental Surah/Basmallah lines, and gap-aware hit testing.
 */
object MidadLayoutEngine {

    data class OrnamentSpec(
        val table: MidadGlyphTable,
        val bismillahGlyphIdx: Int? = null,
        val titleFrameGlyphIdx: Int? = null,
        val surahPrefixGlyphIdx: Int? = null,
        val surahGlyphs: Map<Int, Int> = emptyMap(),
    )

    data class RenderOptions(
        val layoutMode: MidadLayoutMode = MidadLayoutMode.FITTED,
        val theme: MidadThemePreset = MidadThemePreset.WARM_PAPER,
        val viewportWidth: Float = 800f,
        val viewportHeight: Float = 0f,
        val paddingHorizontal: Float = 20f,
        val paddingVertical: Float = 20f,
        val tajweedEnabled: Boolean = true,
        val activeWordKey: WordKeyPacked? = null,
        val activeAyahKey: Int? = null,
        val revealedWordKeys: Set<Long> = emptySet(),
        val hifzMaskMode: MidadHifzMaskMode = MidadHifzMaskMode.NONE,
        val mutashabihatAyahKeys: Set<Int> = emptySet(),
        val adaptiveScale: Float = 1.0f,
        val ayahFontScalePx: Float = 36f,
        val lineHeightMultiplier: Float = 1.85f,
        val ruledLines: Boolean = false,
        val ornaments: OrnamentSpec? = null,
        val knuthPlassDp: Boolean = true,
        val harakatOpacity: Float = 1.0f,
        val twoToneHarakat: Boolean = false,
        val accessibleTajweed: Boolean = false,
        val hifzPacerCutoffWordIdx: Int? = null,
        val studyPack: MidadStudyPack? = null,
        val activeRootStr: String? = null,
        val compareRiwayah: String? = null,
        val audioTimings: MidadAudioTimingsPack? = null,
        val activeAudioMs: Int? = null,
        val chromePack: MidadChromePack? = null,
        val showChromeBorders: Boolean = true,
        val hideAyahMarkers: Boolean = false,
        val hifzFeedbackByWord: Map<Long, Int> = emptyMap(),
        val searchHighlightWords: Set<Long> = emptySet(),
        val activeQvlLetterIdx: Int? = null,
        val isolatedTajweedRuleId: Int? = null,
    )

    data class DrawRect(
        val x: Float,
        val y: Float,
        val width: Float,
        val height: Float,
        val colorHex: String,
        val cornerRadius: Float = 4f,
        val wordKey: Long = 0L,
    )

    data class DrawRule(
        val x1: Float,
        val y1: Float,
        val x2: Float,
        val y2: Float,
        val colorHex: String,
        val strokeWidth: Float = 1f,
    )

    data class GlyphDraw(
        val sourceKind: Int, // 0 = primary glyph table, 1 = ornaments table, 2 = chrome QVO2 item
        val glyphIdx: Int,
        val cutPieceIdx: Int, // -1 = full glyph, >= 0 = piece inside cutLigatures
        val clusterLetterCount: Int,
        val x: Float,
        val y: Float,
        val scale: Float,
        val colorHex: String,
        val alpha: Float,
        val wordKey: Long,
        val tajweedRuleId: Int,
        val sclx: Float = 100f,
        val scaleX: Float = scale,
        val role: Int = 0, // 0=base, 1=mark/harakat, 2=ornament/chrome
        val progress: Float = 1f,
    )

    data class WordHitBox(
        val surahNo: Int,
        val ayahNo: Int,
        val wordPos: Int,
        val tokenType: MidadTokenType,
        val text: String,
        val minX: Float,
        val minY: Float,
        val maxX: Float,
        val maxY: Float,
        val tapMinX: Float,
        val tapMinY: Float,
        val tapMaxX: Float,
        val tapMaxY: Float,
        val primaryRuleId: Int,
        val waqfCode: Int = 0,
        val rootStr: String? = null,
        val riwayahDiffKind: Int = 0,
        val audioProgress: Float = 0f,
    ) {
        val wordKeyPacked: Long get() = WordKeyPacked.of(surahNo, ayahNo, wordPos).packed
    }

    data class SubLetterHit(
        val word: WordHitBox,
        val glyphIdx: Int,
        val letterSlot: Int,
        val charStart: Int,
        val charEnd: Int,
        val tajweedRuleId: Int,
        val rootStr: String?,
        val waqfCode: Int,
    )

    data class QvlLetterHitBox(
        val letterIdx: Int,
        val wordIdx: Int,
        val charStart: Int,
        val charLen: Int,
        val codepoint: Int,
        val minX: Float,
        val minY: Float,
        val maxX: Float,
        val maxY: Float,
    )

    class RenderScene(
        val width: Float,
        val height: Float,
        val backgroundHex: String,
        val inkHex: String,
        val rects: List<DrawRect>,
        val rules: List<DrawRule>,
        val glyphs: List<GlyphDraw>,
        val hitBoxes: List<WordHitBox>,
        val qvlLetterBoxes: List<QvlLetterHitBox> = emptyList(),
    )

    fun layoutMushafPage(
        page: MidadPage,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
    ): RenderScene {
        return when (options.layoutMode) {
            MidadLayoutMode.ADAPTIVE -> layoutAdaptiveMushaf(page, glyphTable, tajweed, options)
            MidadLayoutMode.FITTED -> layoutFixedMushaf(page, glyphTable, tajweed, options, fitted = true)
            else -> layoutFixedMushaf(page, glyphTable, tajweed, options, fitted = false)
        }
    }

    /** Merge right & left glyph tables for 2-page RTL spreads when left uses per-page glyphs/atoms. */
    fun mergeGlyphTablesForSpread(
        right: MidadGlyphTable,
        left: MidadGlyphTable?,
    ): MidadGlyphTable {
        if (left == null || left === right) return right
        val rightGlyphCount = right.glyphs.size
        val sameLocalBank = right.atomBank != null && right.atomBank === left.atomBank
        val rightLocalCount = if (sameLocalBank) 0 else (right.atomBank?.count ?: right.atoms.size)

        val mergedGlyphs = ArrayList<MidadGlyph>(rightGlyphCount + left.glyphs.size)
        mergedGlyphs.addAll(right.glyphs)
        for (g in left.glyphs) {
            val shiftedRefs = if (g.atomRefs.isEmpty() || rightLocalCount == 0) {
                g.atomRefs
            } else {
                g.atomRefs.map { ref ->
                    if (ref.isShared) ref else ref.copy(atomIdx = ref.atomIdx + rightLocalCount)
                }
            }
            val pathOrLazy: MidadPathData? = if (g.hasMaterializedPath()) g.path else null
            mergedGlyphs.add(
                MidadGlyph(
                    nativeGid = g.nativeGid,
                    variantTag = g.variantTag,
                    initialPath = pathOrLazy,
                    atomRefs = shiftedRefs,
                    sclxDeltas = g.sclxDeltas,
                    minX = g.minX,
                    minY = g.minY,
                    maxX = g.maxX,
                    maxY = g.maxY,
                    lazyPathBuilder = if (pathOrLazy == null) ({ g.path }) else null,
                )
            )
        }

        val mergedCuts: Map<Long, List<MidadPathData>> = if (left.cutLigatures.isEmpty()) {
            right.cutLigatures
        } else {
            HashMap<Long, List<MidadPathData>>(right.cutLigatures.size + left.cutLigatures.size).apply {
                putAll(right.cutLigatures)
                for ((k, v) in left.cutLigatures) {
                    val gIdx = (k ushr 8).toInt() + rightGlyphCount
                    val pieceCount = (k and 0xFFL).toInt()
                    put(MidadGlyphTable.cutKey(gIdx, pieceCount), v)
                }
            }
        }

        val (mergedBank, mergedAtomList) = if (sameLocalBank) {
            Pair(right.atomBank, right.atoms)
        } else {
            mergeLocalAtomBanks(right.atomBank, right.atoms, left.atomBank, left.atoms)
        }
        return MidadGlyphTable(
            quant = right.quant,
            unitsPerEm = right.unitsPerEm,
            ascender = right.ascender,
            descender = right.descender,
            glyphs = mergedGlyphs,
            cutLigatures = mergedCuts,
            atoms = mergedAtomList,
            sharedAtoms = right.sharedAtoms,
            atomBank = mergedBank,
            sharedAtomBank = right.sharedAtomBank ?: left.sharedAtomBank,
        )
    }

    private fun mergeLocalAtomBanks(
        aBank: MidadAtomBank?,
        aList: List<MidadAtom>,
        bBank: MidadAtomBank?,
        bList: List<MidadAtom>,
    ): Pair<MidadAtomBank?, List<MidadAtom>> {
        if ((bBank == null || bBank.count == 0) && bList.isEmpty()) return Pair(aBank, aList)
        if ((aBank == null || aBank.count == 0) && aList.isEmpty()) return Pair(bBank, bList)
        if (aBank != null && bBank != null) {
            val total = aBank.count + bBank.count
            val kinds = ByteArray(total)
            val metas = ByteArray(total)
            val minX = FloatArray(total)
            val minY = FloatArray(total)
            val maxX = FloatArray(total)
            val maxY = FloatArray(total)
            val opStarts = IntArray(total)
            val opCounts = IntArray(total)
            val coordStarts = IntArray(total)
            val coordCounts = IntArray(total)
            val ops = ByteArray(aBank.ops.size + bBank.ops.size)
            val coords = FloatArray(aBank.coords.size + bBank.coords.size)

            aBank.kinds.copyInto(kinds, 0)
            bBank.kinds.copyInto(kinds, aBank.count)
            aBank.windingMetas.copyInto(metas, 0)
            bBank.windingMetas.copyInto(metas, aBank.count)
            aBank.minX.copyInto(minX, 0)
            bBank.minX.copyInto(minX, aBank.count)
            aBank.minY.copyInto(minY, 0)
            bBank.minY.copyInto(minY, aBank.count)
            aBank.maxX.copyInto(maxX, 0)
            bBank.maxX.copyInto(maxX, aBank.count)
            aBank.maxY.copyInto(maxY, 0)
            bBank.maxY.copyInto(maxY, aBank.count)

            aBank.opStarts.copyInto(opStarts, 0)
            val opBase = aBank.ops.size
            for (i in 0 until bBank.count) opStarts[aBank.count + i] = opBase + bBank.opStarts[i]
            aBank.opCounts.copyInto(opCounts, 0)
            bBank.opCounts.copyInto(opCounts, aBank.count)
            aBank.ops.copyInto(ops, 0)
            bBank.ops.copyInto(ops, opBase)

            aBank.coordStarts.copyInto(coordStarts, 0)
            val coordBase = aBank.coords.size
            for (i in 0 until bBank.count) coordStarts[aBank.count + i] = coordBase + bBank.coordStarts[i]
            aBank.coordCounts.copyInto(coordCounts, 0)
            bBank.coordCounts.copyInto(coordCounts, aBank.count)
            aBank.coords.copyInto(coords, 0)
            bBank.coords.copyInto(coords, coordBase)

            val combined = MidadAtomBank(
                count = total,
                kinds = kinds,
                windingMetas = metas,
                minX = minX,
                minY = minY,
                maxX = maxX,
                maxY = maxY,
                opStarts = opStarts,
                opCounts = opCounts,
                ops = ops,
                coordStarts = coordStarts,
                coordCounts = coordCounts,
                coords = coords,
            )
            return Pair(combined, emptyList())
        }
        val flatA = aBank?.toAtomList() ?: aList
        val flatB = bBank?.toAtomList() ?: bList
        return Pair(null, ArrayList<MidadAtom>(flatA.size + flatB.size).apply {
            addAll(flatA)
            addAll(flatB)
        })
    }

    /** 2-page facing RTL Mushaf spread: rightPage = odd (2k+1), leftPage = even (2k). */
    fun layoutBookSpread(
        rightPage: MidadPage,
        leftPage: MidadPage?,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
        leftGlyphTable: MidadGlyphTable? = null,
        leftTajweed: MidadTajweedPack? = null,
    ): RenderScene {
        val halfW = max(160f, (options.viewportWidth - 24f) * 0.5f)
        val singleOpts = options.copy(layoutMode = MidadLayoutMode.FITTED, viewportWidth = halfW)
        val rightScene = layoutFixedMushaf(rightPage, glyphTable, tajweed, singleOpts, fitted = true)
        val effLeftTable = leftGlyphTable ?: glyphTable
        val effLeftTajweed = leftTajweed ?: tajweed
        val leftGlyphOffset = if (leftGlyphTable != null && leftGlyphTable !== glyphTable) glyphTable.glyphs.size else 0
        val leftScene = leftPage?.let { layoutFixedMushaf(it, effLeftTable, effLeftTajweed, singleOpts, fitted = true) }

        val gutterW = 24f
        val totalW = halfW * 2f + gutterW
        val totalH = max(rightScene.height, leftScene?.height ?: rightScene.height)
        val rects = ArrayList<DrawRect>(rightScene.rects.size + (leftScene?.rects?.size ?: 0) + 6)
        val rules = ArrayList<DrawRule>(rightScene.rules.size + (leftScene?.rules?.size ?: 0) + 4)
        val glyphs = ArrayList<GlyphDraw>(rightScene.glyphs.size + (leftScene?.glyphs?.size ?: 0))
        val hitBoxes = ArrayList<WordHitBox>(rightScene.hitBoxes.size + (leftScene?.hitBoxes?.size ?: 0))

        // Central spine gutter shadow + book margin frame
        val spineX = halfW + gutterW * 0.5f
        rects.add(DrawRect(halfW, 8f, gutterW, totalH - 16f, if (options.theme.isDark) "#22000000" else "#16000000", 2f))
        rules.add(DrawRule(spineX, 10f, spineX, totalH - 10f, options.theme.chromeHex, 1.4f))

        fun appendScene(sc: RenderScene, dx: Float, glyphOffset: Int = 0) {
            for (r in sc.rects) rects.add(r.copy(x = r.x + dx))
            for (ru in sc.rules) rules.add(ru.copy(x1 = ru.x1 + dx, x2 = ru.x2 + dx))
            for (g in sc.glyphs) {
                val adjIdx = if (glyphOffset > 0 && g.sourceKind == 0 && g.glyphIdx >= 0) g.glyphIdx + glyphOffset else g.glyphIdx
                glyphs.add(g.copy(x = g.x + dx, glyphIdx = adjIdx))
            }
            for (hb in sc.hitBoxes) {
                hitBoxes.add(
                    hb.copy(
                        minX = hb.minX + dx,
                        maxX = hb.maxX + dx,
                        tapMinX = hb.tapMinX + dx,
                        tapMaxX = hb.tapMaxX + dx,
                    )
                )
            }
        }

        if (leftScene != null) appendScene(leftScene, 0f, leftGlyphOffset)
        appendScene(rightScene, halfW + gutterW, 0)

        return RenderScene(totalW, totalH, options.theme.backgroundHex, options.theme.inkHex, rects, rules, glyphs, hitBoxes)
    }

    private fun layoutFixedMushaf(
        page: MidadPage,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
        fitted: Boolean,
    ): RenderScene {
        val contentLeft: Float
        val contentRight: Float
        val contentTop: Float
        val contentBottom: Float

        if (fitted && page.words.isNotEmpty()) {
            var x0 = Float.POSITIVE_INFINITY
            var y0 = Float.POSITIVE_INFINITY
            var x1 = Float.NEGATIVE_INFINITY
            var y1 = Float.NEGATIVE_INFINITY
            for (ln in page.lines) {
                if (ln.inkBottom > ln.inkTop) {
                    x0 = min(x0, ln.contentLeft)
                    y0 = min(y0, ln.inkTop)
                    x1 = max(x1, ln.contentRight)
                    y1 = max(y1, ln.inkBottom)
                }
            }
            if (x0.isInfinite() || x1 <= x0) {
                contentLeft = 0f; contentTop = 0f; contentRight = page.pageWidth; contentBottom = page.pageHeight
            } else {
                val padX = (x1 - x0) * 0.02f
                val padY = (y1 - y0) * 0.015f
                contentLeft = max(0f, x0 - padX)
                contentTop = max(0f, y0 - padY)
                contentRight = min(page.pageWidth, x1 + padX)
                contentBottom = min(page.pageHeight, y1 + padY)
            }
        } else {
            contentLeft = 0f
            contentTop = 0f
            contentRight = page.pageWidth
            contentBottom = page.pageHeight
        }

        val srcW = max(1f, contentRight - contentLeft)
        val srcH = max(1f, contentBottom - contentTop)
        val availW = max(64f, options.viewportWidth - 2f * options.paddingHorizontal)
        val availH = max(0f, options.viewportHeight - 2f * options.paddingVertical)
        val scaleW = availW / srcW
        val hasBoundedHeight = availH > 32f
        val scale = if (hasBoundedHeight) {
            min(scaleW, availH / srcH)
        } else {
            scaleW
        }

        val totalW = max(options.viewportWidth, srcW * scale + 2f * options.paddingHorizontal)
        val scaledH = srcH * scale
        val totalH = if (hasBoundedHeight) max(options.viewportHeight, scaledH + 2f * options.paddingVertical) else scaledH + 2f * options.paddingVertical
        val offsetX = (totalW - srcW * scale) * 0.5f - contentLeft * scale
        val extraH = if (hasBoundedHeight) max(0f, availH - scaledH) else 0f
        val offsetY = options.paddingVertical + extraH * 0.25f - contentTop * scale

        val rects = ArrayList<DrawRect>(page.words.size / 2)
        val rules = ArrayList<DrawRule>(page.lines.size + 4)
        val glyphs = ArrayList<GlyphDraw>(page.glyphs.size + 8)
        val hitBoxes = ArrayList<WordHitBox>(page.words.size)

        for (ln in page.lines) {
            val lTopPx = offsetY + ln.inkTop * scale
            val lBotPx = offsetY + ln.inkBottom * scale
            val lLeftPx = offsetX + ln.contentLeft * scale
            val lRightPx = offsetX + ln.contentRight * scale

            if (options.ruledLines && ln.lineType == MidadLineType.AYAH) {
                val baseY = if (ln.wordCount > 0) {
                    offsetY + page.words[ln.firstWordIdx].y * scale
                } else {
                    (lTopPx + lBotPx) * 0.55f
                }
                rules.add(DrawRule(options.paddingHorizontal, baseY, totalW - options.paddingHorizontal, baseY, options.theme.ruleLineHex, 1f))
            }

            if (ln.lineType != MidadLineType.AYAH && ln.wordCount == 0) {
                emitLineOrnament(ln, lLeftPx, lRightPx, lTopPx, lBotPx, options, rects, glyphs)
                continue
            }

            emitMushafLineWords(
                words = page.words.subList(ln.firstWordIdx, ln.firstWordIdx + ln.wordCount),
                placedGlyphs = page.glyphs,
                glyphTable = glyphTable,
                tajweed = tajweed,
                options = options,
                transformX = { x -> offsetX + x * scale },
                transformY = { y -> offsetY + y * scale },
                scale = scale,
                lineTopPx = lTopPx,
                lineBottomPx = lBotPx,
                rects = rects,
                glyphs = glyphs,
                hitBoxes = hitBoxes,
            )
        }

        if (options.showChromeBorders) {
            emitPageChromeAndMarginalia(page, totalW, totalH, options, rects, rules, glyphs)
        }

        val qvlBoxes = if (page.qvlLetters.isNotEmpty()) {
            ArrayList<QvlLetterHitBox>(page.qvlLetters.size).apply {
                for (li in page.qvlLetters.indices) {
                    val lt = page.qvlLetters[li]
                    val px0 = offsetX + lt.minX * scale
                    val py0 = offsetY + lt.minY * scale
                    val px1 = offsetX + lt.maxX * scale
                    val py1 = offsetY + lt.maxY * scale
                    add(QvlLetterHitBox(li, lt.wordIdx, lt.charStart, lt.charLen, lt.codepoint, px0, py0, px1, py1))
                    if (options.activeQvlLetterIdx == li) {
                        rects.add(DrawRect(px0 - 1.5f, py0 - 1.5f, max(4f, px1 - px0 + 3f), max(6f, py1 - py0 + 3f), "#660EA5E9", 3f, 0L))
                    }
                }
            }
        } else {
            emptyList()
        }

        return RenderScene(
            width = totalW,
            height = totalH,
            backgroundHex = options.theme.backgroundHex,
            inkHex = options.theme.inkHex,
            rects = rects,
            rules = rules,
            glyphs = glyphs,
            hitBoxes = hitBoxes,
            qvlLetterBoxes = qvlBoxes,
        )
    }

    private fun layoutAdaptiveMushaf(
        page: MidadPage,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
    ): RenderScene {
        val availW = max(120f, options.viewportWidth - 2f * options.paddingHorizontal)
        val designW = max(1f, page.pageWidth)
        val baseScale = (availW / designW) * options.adaptiveScale.coerceIn(0.75f, 2.2f)
        val wordGap = glyphTable.unitsPerEm * 0.22f * baseScale
        val lineHeight = (glyphTable.ascender - glyphTable.descender) * 1.38f * baseScale

        // Flatten page tokens cleanly, keeping SURAH_NAME / BASMALLAH headers full-width
        val segments = ArrayList<Pair<MidadPageLine, List<MidadPageWord>>>()
        var pendingAyahWords = ArrayList<MidadPageWord>()
        for (ln in page.lines) {
            val lw = page.words.subList(ln.firstWordIdx, ln.firstWordIdx + ln.wordCount)
            if (ln.lineType != MidadLineType.AYAH) {
                if (pendingAyahWords.isNotEmpty()) {
                    segments.add(ln.copy(lineType = MidadLineType.AYAH) to pendingAyahWords)
                    pendingAyahWords = ArrayList()
                }
                segments.add(ln to lw)
            } else {
                pendingAyahWords.addAll(lw)
            }
        }
        if (pendingAyahWords.isNotEmpty()) {
            segments.add((page.lines.lastOrNull() ?: MidadPageLine(1, MidadLineType.AYAH, false, 1, 1, 1, 0f, 0f, 0f, page.pageWidth, 0, 0)) to pendingAyahWords)
        }

        val rects = ArrayList<DrawRect>()
        val rules = ArrayList<DrawRule>()
        val glyphs = ArrayList<GlyphDraw>()
        val hitBoxes = ArrayList<WordHitBox>()

        var curY = options.paddingVertical + glyphTable.ascender * baseScale
        val rightEdge = options.viewportWidth - options.paddingHorizontal
        val leftEdge = options.paddingHorizontal

        for ((ln, segWords) in segments) {
            if (ln.lineType != MidadLineType.AYAH) {
                val top = curY - glyphTable.ascender * baseScale
                val bot = top + lineHeight
                if (segWords.isEmpty()) {
                    emitLineOrnament(ln, leftEdge, rightEdge, top, bot, options, rects, glyphs)
                } else {
                    val segMinX = segWords.minOf { it.minX }
                    val segMaxX = segWords.maxOf { it.maxX }
                    val segMidY = 0.5f * (segWords.minOf { it.minY } + segWords.maxOf { it.maxY })
                    val fitScale = min(baseScale, availW / max(1f, segMaxX - segMinX))
                    val dx = options.viewportWidth * 0.5f - 0.5f * (segMinX + segMaxX) * fitScale
                    val dy = (top + bot) * 0.5f - segMidY * fitScale
                    emitMushafLineWords(
                        words = segWords,
                        placedGlyphs = page.glyphs,
                        glyphTable = glyphTable,
                        tajweed = tajweed,
                        options = options,
                        transformX = { x -> dx + x * fitScale },
                        transformY = { y -> dy + y * fitScale },
                        scale = fitScale,
                        lineTopPx = top,
                        lineBottomPx = bot,
                        rects = rects,
                        glyphs = glyphs,
                        hitBoxes = hitBoxes,
                    )
                }
                curY += lineHeight * 1.05f
                continue
            }

            // Knuth-Plass DP global line-breaking + curvilinear SCLX kashida justification
            fun mPageRightOv(w: MidadPageWord): Float =
                if (w.advance > 0f) max(0f, (w.maxX - (w.x + w.advance)) * baseScale) else 0f
            fun mPageLeftOv(w: MidadPageWord): Float =
                if (w.advance > 0f) max(0f, (w.x - w.minX) * baseScale) else 0f
            fun mPageGap(prev: MidadPageWord, cur: MidadPageWord): Float =
                max(wordGap, mPageLeftOv(prev) + mPageRightOv(cur) + wordGap * 0.45f)
            fun mWordElasticity(w: MidadPageWord): Float {
                for (gi in w.firstGlyphIdx until (w.firstGlyphIdx + w.glyphCount)) {
                    val gIdx = page.glyphs[gi].glyphIdx
                    if (glyphTable.glyphs.getOrNull(gIdx)?.sclxDeltas != null) return 1.0f
                }
                return if (w.tokenType == MidadTokenType.WORD && w.text.length >= 3) 0.35f else 0f
            }

            val wrappedLines = ArrayList<List<MidadPageWord>>()
            val nW = segWords.size
            if (options.knuthPlassDp && nW in 2..480) {
                val dpCost = FloatArray(nW + 1) { Float.POSITIVE_INFINITY }
                val dpPrev = IntArray(nW + 1) { -1 }
                dpCost[0] = 0f
                for (i in 0 until nW) {
                    if (dpCost[i].isInfinite()) continue
                    var coreW = 0f
                    var elastSum = 0f
                    val firstROv = mPageRightOv(segWords[i])
                    for (j in (i + 1)..nW) {
                        val w = segWords[j - 1]
                        val advPx = max(4f, (w.advance.takeIf { it > 0f } ?: (w.maxX - w.minX)) * baseScale)
                        coreW = if (j == i + 1) advPx else coreW + mPageGap(segWords[j - 2], w) + advPx
                        elastSum += mWordElasticity(w)
                        val totW = firstROv + coreW + mPageLeftOv(w)
                        if (totW > availW * 1.022f && j > i + 1) break
                        val isLast = j == nW
                        var badness = 0f
                        if (!isLast) {
                            val ratio = (availW - totW) / max(1f, availW * (0.26f + elastSum * 0.045f))
                            badness = ratio * ratio * 100f
                            if (totW < availW * (0.58f - min(0.18f, elastSum * 0.03f))) badness += 600f
                        } else if (j - i == 1 && nW > 2) {
                            badness = 350f
                        }
                        if (w.tokenType == MidadTokenType.AYAH_MARKER && !isLast) badness -= 16f
                        val cand = dpCost[i] + 10f + max(0f, badness)
                        if (cand < dpCost[j]) {
                            dpCost[j] = cand
                            dpPrev[j] = i
                        }
                    }
                }
                if (dpPrev[nW] != -1) {
                    val breaks = ArrayList<Int>()
                    var cur = nW
                    while (cur > 0) {
                        val prev = dpPrev[cur]
                        breaks.add(prev)
                        cur = prev
                    }
                    for (k in breaks.indices.reversed()) {
                        val a = breaks[k]
                        val b = if (k > 0) breaks[k - 1] else nW
                        wrappedLines.add(segWords.subList(a, b))
                    }
                }
            }
            if (wrappedLines.isEmpty()) {
                var row = ArrayList<MidadPageWord>()
                var rowCoreW = 0f
                var rowFirstRightOv = 0f
                for (w in segWords) {
                    val advPx = max(1f, (w.advance.takeIf { it > 0f } ?: (w.maxX - w.minX))) * baseScale
                    val rOv = mPageRightOv(w)
                    val lOv = mPageLeftOv(w)
                    if (row.isEmpty()) {
                        rowFirstRightOv = rOv
                        rowCoreW = advPx
                        row.add(w)
                    } else {
                        val stepGap = mPageGap(row.last(), w)
                        if (rowFirstRightOv + rowCoreW + stepGap + advPx + lOv > availW) {
                            wrappedLines.add(row)
                            row = ArrayList()
                            row.add(w)
                            rowFirstRightOv = rOv
                            rowCoreW = advPx
                        } else {
                            rowCoreW += stepGap + advPx
                            row.add(w)
                        }
                    }
                }
                if (row.isNotEmpty()) wrappedLines.add(row)
            }

            val wordOffsetXByIdx = HashMap<Int, Pair<Float, Float>>(page.words.size)
            val wordOriginalIdxByRef = IdentityHashMapOrLookup@{ w: MidadPageWord ->
                page.words.indexOfFirst { it === w || (it.surahNo == w.surahNo && it.ayahNo == w.ayahNo && it.wordPos == w.wordPos) }
            }

            for ((rIdx, rWords) in wrappedLines.withIndex()) {
                val top = curY - glyphTable.ascender * baseScale
                val bot = top + lineHeight
                if (options.ruledLines) {
                    rules.add(DrawRule(leftEdge, curY, rightEdge, curY, options.theme.ruleLineHex, 1f))
                }
                val baseReqGaps = if (rWords.size > 1) {
                    (0 until rWords.lastIndex).sumOf { i -> mPageGap(rWords[i], rWords[i + 1]).toDouble() }.toFloat()
                } else 0f
                val sumAdv = rWords.sumOf { max(1f, it.advance.takeIf { a -> a > 0f } ?: (it.maxX - it.minX)).toDouble() }.toFloat() * baseScale
                val firstRightOv = rWords.firstOrNull()?.let { mPageRightOv(it) } ?: 0f
                val lastLeftOv = rWords.lastOrNull()?.let { mPageLeftOv(it) } ?: 0f
                val nGaps = max(0, rWords.size - 1)
                val isLast = rIdx == wrappedLines.lastIndex
                val totalMinW = firstRightOv + sumAdv + baseReqGaps + lastLeftOv
                val rowHzScale = if (!isLast && rWords.size >= 2 && totalMinW > 0f) {
                    (availW / totalMinW).coerceIn(0.985f, 1.015f)
                } else 1.0f
                val effScale = baseScale * rowHzScale
                val slackPx = if (!isLast && nGaps > 0) max(0f, availW - totalMinW * rowHzScale) else 0f
                val extraPerGap = if (slackPx > 0f && nGaps > 0) min(wordGap * 1.15f, slackPx / nGaps) else 0f

                var curRight = rightEdge - firstRightOv * rowHzScale
                val lineHitStart = hitBoxes.size
                for ((i, w) in rWords.withIndex()) {
                    val advPx = max(1f, (w.advance.takeIf { it > 0f } ?: (w.maxX - w.minX))) * effScale
                    val leftX = curRight - advPx
                    val dx = leftX - w.x * effScale
                    val dy = curY - w.y * effScale
                    val elast = mWordElasticity(w)
                    val wordSclx = if (!isLast && slackPx > 4f && elast > 0.2f) {
                        100f + min(55f, (slackPx / availW) * 145f * elast)
                    } else 100f
                    val origWIdx = wordOriginalIdxByRef(w)
                    if (origWIdx >= 0) wordOffsetXByIdx[origWIdx] = dx to dy
                    emitSingleMushafWord(
                        w = w,
                        placedGlyphs = page.glyphs,
                        glyphTable = glyphTable,
                        tajweed = tajweed,
                        options = options,
                        transformX = { x -> dx + x * effScale },
                        transformY = { y -> dy + y * effScale },
                        scale = effScale,
                        lineTopPx = top,
                        lineBottomPx = bot,
                        rects = rects,
                        glyphs = glyphs,
                        hitBoxes = hitBoxes,
                        sclx = wordSclx,
                    )
                    val gPx = if (i < rWords.lastIndex) mPageGap(w, rWords[i + 1]) * rowHzScale + extraPerGap else wordGap
                    curRight = leftX - gPx
                }
                fillTapGaps(hitBoxes, lineHitStart, top, bot, leftEdge, rightEdge)
                curY += lineHeight
            }
            if (page.qvlLetters.isNotEmpty() && wordOffsetXByIdx.isNotEmpty()) {
                for ((li, lt) in page.qvlLetters.withIndex()) {
                    val off = wordOffsetXByIdx[lt.wordIdx] ?: continue
                    val px0 = off.first + lt.minX * baseScale
                    val py0 = off.second + lt.minY * baseScale
                    val px1 = off.first + lt.maxX * baseScale
                    val py1 = off.second + lt.maxY * baseScale
                    if (options.activeQvlLetterIdx == li) {
                        rects.add(DrawRect(px0 - 1.5f, py0 - 1.5f, max(4f, px1 - px0 + 3f), max(6f, py1 - py0 + 3f), "#660EA5E9", 3f, 0L))
                    }
                }
            }
        }

        val lastAdaptiveBaseline = curY - lineHeight
        val totalH = max(
            2f * options.paddingVertical,
            lastAdaptiveBaseline - glyphTable.descender * baseScale + options.paddingVertical
        )
        if (options.showChromeBorders) {
            emitPageChromeAndMarginalia(page, options.viewportWidth, totalH, options, rects, rules, glyphs)
        }
        val qvlAdaptive = if (page.qvlLetters.isNotEmpty()) {
            ArrayList<QvlLetterHitBox>(page.qvlLetters.size).apply {
                for ((li, lt) in page.qvlLetters.withIndex()) {
                    val hb = hitBoxes.firstOrNull {
                        val w = page.words.getOrNull(lt.wordIdx)
                        w != null && it.surahNo == w.surahNo && it.ayahNo == w.ayahNo && it.wordPos == w.wordPos
                    }
                    val origW = page.words.getOrNull(lt.wordIdx)
                    if (hb != null && origW != null) {
                        val dx = hb.minX - min(origW.minX, origW.x) * baseScale
                        val dy = hb.minY - origW.minY * baseScale
                        add(QvlLetterHitBox(li, lt.wordIdx, lt.charStart, lt.charLen, lt.codepoint, dx + lt.minX * baseScale, dy + lt.minY * baseScale, dx + lt.maxX * baseScale, dy + lt.maxY * baseScale))
                    }
                }
            }
        } else emptyList()

        return RenderScene(
            width = options.viewportWidth,
            height = totalH,
            backgroundHex = options.theme.backgroundHex,
            inkHex = options.theme.inkHex,
            rects = rects,
            rules = rules,
            glyphs = glyphs,
            hitBoxes = hitBoxes,
            qvlLetterBoxes = qvlAdaptive,
        )
    }

    fun layoutAyahRuns(
        ayahs: List<MidadAyahRun>,
        wordsPack: MidadWordRunPack,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
    ): RenderScene {
        val scale = options.ayahFontScalePx / max(1f, glyphTable.unitsPerEm)
        val availW = max(120f, options.viewportWidth - 2f * options.paddingHorizontal)
        val wordGap = glyphTable.unitsPerEm * 0.28f * scale
        val ayahGap = glyphTable.unitsPerEm * 0.45f * scale
        val lineHeight = max(options.ayahFontScalePx * options.lineHeightMultiplier, (glyphTable.ascender - glyphTable.descender) * scale * 1.25f)

        data class FlowToken(val surah: Int, val ayah: Int, val wordPos: Int, val waqfCode: Int, val type: MidadTokenType, val uniq: MidadUniqueWord, val seqIdx: Int)

        val stream = ArrayList<FlowToken>()
        var seqCounter = 0
        for (ar in ayahs) {
            ar.tokens.forEachIndexed { idx, tok ->
                stream.add(FlowToken(ar.surah, ar.ayah, idx + 1, tok.waqfCode, tok.tokenType, wordsPack.uniqueWords[tok.uniqueWordIdx], seqCounter++))
            }
        }

        val rects = ArrayList<DrawRect>()
        val rules = ArrayList<DrawRule>()
        val glyphs = ArrayList<GlyphDraw>(stream.size * 3)
        val hitBoxes = ArrayList<WordHitBox>(stream.size)

        val rightEdge = options.viewportWidth - options.paddingHorizontal
        val leftEdge = options.paddingHorizontal
        var curY = options.paddingVertical + glyphTable.ascender * scale

        fun tokLeftOv(u: MidadUniqueWord): Float = max(0f, -u.minX * scale)
        fun tokRightOv(u: MidadUniqueWord): Float = max(0f, (u.maxX - u.advance) * scale)
        fun tokGap(prev: FlowToken, cur: FlowToken): Float {
            val base = if (prev.ayah != cur.ayah) ayahGap else wordGap
            return max(base, tokLeftOv(prev.uniq) + tokRightOv(cur.uniq) + base * 0.45f)
        }

        val rows = ArrayList<List<FlowToken>>()
        val nTok = stream.size
        if (options.knuthPlassDp && nTok in 2..600) {
            // Prefix metrics for O(N * maxRowLen) Knuth-Plass DP multi-line break optimization
            val dpCost = FloatArray(nTok + 1) { Float.POSITIVE_INFINITY }
            val dpPrev = IntArray(nTok + 1) { -1 }
            dpCost[0] = 0f

            for (i in 0 until nTok) {
                if (dpCost[i].isInfinite()) continue
                var wCore = 0f
                var elastSum = 0f
                val firstROv = tokRightOv(stream[i].uniq)
                for (j in (i + 1)..nTok) {
                    val tok = stream[j - 1]
                    val advPx = max(4f, tok.uniq.advance * scale)
                    if (j == i + 1) {
                        wCore = advPx
                    } else {
                        wCore += tokGap(stream[j - 2], tok) + advPx
                    }
                    elastSum += tok.uniq.elasticity / 255f
                    val totW = firstROv + wCore + tokLeftOv(tok.uniq)
                    val isLast = j == nTok
                    // Allow Zapf hz ±1.8% + continuous SCLX stretchability when elasticity > 0
                    val maxStretchW = availW * 1.022f
                    val minStretchW = availW * (0.58f - min(0.18f, elastSum * 0.04f))
                    if (totW > maxStretchW && j > i + 1) break
                    var badness = 0f
                    if (!isLast) {
                        val ratio = (availW - totW) / max(1f, availW * (0.28f + elastSum * 0.05f))
                        badness = ratio * ratio * 100f
                        if (totW < minStretchW) badness += 650f
                    } else if (j - i == 1 && nTok > 2) {
                        badness = 380f // avoid lonely single-word orphan tail line
                    }
                    // Extra bonus if line ends cleanly on ayah_marker rosette
                    if (tok.type == MidadTokenType.AYAH_MARKER && !isLast) badness -= 18f
                    val cand = dpCost[i] + 10f + max(0f, badness)
                    if (cand < dpCost[j]) {
                        dpCost[j] = cand
                        dpPrev[j] = i
                    }
                }
            }

            if (dpPrev[nTok] != -1) {
                val breakIndices = ArrayList<Int>()
                var cur = nTok
                while (cur > 0) {
                    val p = dpPrev[cur]
                    breakIndices.add(p)
                    cur = p
                }
                for (k in breakIndices.indices.reversed()) {
                    val a = breakIndices[k]
                    val b = if (k > 0) breakIndices[k - 1] else nTok
                    rows.add(stream.subList(a, b))
                }
            }
        }

        if (rows.isEmpty()) {
            var curRow = ArrayList<FlowToken>()
            var rowCoreW = 0f
            var rowFirstRightOv = 0f
            for (tok in stream) {
                val advPx = max(4f, tok.uniq.advance * scale)
                val rOv = tokRightOv(tok.uniq)
                val lOv = tokLeftOv(tok.uniq)
                if (curRow.isEmpty()) {
                    rowFirstRightOv = rOv
                    rowCoreW = advPx
                    curRow.add(tok)
                } else {
                    val gap = tokGap(curRow.last(), tok)
                    if (rowFirstRightOv + rowCoreW + gap + advPx + lOv > availW) {
                        rows.add(curRow)
                        curRow = ArrayList()
                        curRow.add(tok)
                        rowFirstRightOv = rOv
                        rowCoreW = advPx
                    } else {
                        rowCoreW += gap + advPx
                        curRow.add(tok)
                    }
                }
            }
            if (curRow.isNotEmpty()) rows.add(curRow)
        }

        for ((rowIdx, rTokens) in rows.withIndex()) {
            val top = curY - glyphTable.ascender * scale
            val bot = top + lineHeight
            if (options.ruledLines) {
                rules.add(DrawRule(leftEdge, curY, rightEdge, curY, options.theme.ruleLineHex, 1f))
            }
            val isLastRow = rowIdx == rows.lastIndex
            // Zapf hz micro-scale (±1.8%) + CFF2 continuous SCLX morph distribution along justified rows
            var sumCore = 0f
            val gapsPx = FloatArray(max(0, rTokens.size - 1))
            var rowElasticWeight = 0f
            for (idx in rTokens.indices) {
                sumCore += max(4f, rTokens[idx].uniq.advance * scale)
                rowElasticWeight += rTokens[idx].uniq.elasticity / 255f
                if (idx > 0) gapsPx[idx - 1] = tokGap(rTokens[idx - 1], rTokens[idx])
            }
            val firstROv = tokRightOv(rTokens[0].uniq)
            val lastLOv = tokLeftOv(rTokens.last().uniq)
            val naturalRowW = firstROv + sumCore + gapsPx.sum() + lastLOv
            val lineHzScale = if (!isLastRow && options.knuthPlassDp && rTokens.size >= 2 && naturalRowW > 0f) {
                (availW / naturalRowW).coerceIn(0.982f, 1.018f)
            } else {
                1.0f
            }
            val slackPx = if (!isLastRow && options.knuthPlassDp && rTokens.size >= 2) {
                (availW - naturalRowW * lineHzScale)
            } else {
                0f
            }
            val extraGapPerBreak = if (rTokens.size > 1 && slackPx > 0f) {
                min(glyphTable.unitsPerEm * 0.24f * scale, slackPx / (rTokens.size - 1))
            } else {
                0f
            }

            var curRight = rightEdge - firstROv * lineHzScale
            val lineHitStart = hitBoxes.size
            for ((idx, tok) in rTokens.withIndex()) {
                if (idx > 0) {
                    curRight -= (gapsPx[idx - 1] * lineHzScale + extraGapPerBreak)
                }
                val wordSclx = if (!isLastRow && options.knuthPlassDp && slackPx > 4f && rowElasticWeight > 0.1f && tok.uniq.elasticity > 30) {
                    100f + min(55f, (slackPx / availW) * 160f * (tok.uniq.elasticity / 255f))
                } else {
                    100f
                }
                val effScaleX = scale * lineHzScale
                val advPx = max(4f, tok.uniq.advance * effScaleX)
                val wordLeftPx = curRight - advPx
                val wk = WordKeyPacked.of(tok.surah, tok.ayah, tok.wordPos).packed
                val ayahKey = tok.surah * 1000 + tok.ayah

                val minX = wordLeftPx + tok.uniq.minX * effScaleX
                val minY = curY + tok.uniq.minY * scale
                val maxX = wordLeftPx + tok.uniq.maxX * effScaleX
                val maxY = curY + tok.uniq.maxY * scale
                val boxLeft = min(wordLeftPx, minX)
                val boxRight = max(curRight, maxX)

                val pacerDimmed = options.hifzPacerCutoffWordIdx != null && tok.seqIdx > options.hifzPacerCutoffWordIdx
                val audioProg = resolveAudioProgress(tok.surah, tok.ayah, tok.wordPos, options)
                val rootMatch = isRootMatch(tok.surah, tok.ayah, tok.wordPos, options)
                val riwayahDiff = options.compareRiwayah?.let { options.studyPack?.diffKindForWord(it, tok.surah, tok.ayah, tok.wordPos) } ?: 0

                emitWordHighlightsAndMask(
                    wk, ayahKey, tok.type, boxLeft, minY, boxRight, maxY, options, rects,
                    audioProgress = audioProg, rootMatch = rootMatch, riwayahDiff = riwayahDiff,
                )

                val spans = spansForToken(tajweed, tok.surah, tok.ayah, tok.wordPos, tok.type)
                var penX = wordLeftPx
                var firstRule = 0
                for (st in tok.uniq.steps) {
                    val rId = emitStyledStepGlyphs(
                        glyphIdx = st.glyphIdx,
                        x = penX + st.xOffset * effScaleX,
                        y = curY - st.yOffset * scale,
                        scale = scale,
                        scaleX = effScaleX,
                        sclx = wordSclx,
                        charStart = st.charStart,
                        charEnd = st.charEnd,
                        isLigature = st.isLigature,
                        isMark = st.isMark,
                        colrRuleId = st.colrRuleId,
                        clusterLetterCount = st.clusterLetterCount,
                        text = tok.uniq.text,
                        wordKey = wk,
                        tokenType = tok.type,
                        spans = spans,
                        glyphTable = glyphTable,
                        options = options,
                        glyphs = glyphs,
                        rects = rects,
                        pacerDimmed = pacerDimmed,
                        audioProgress = audioProg,
                    )
                    if (firstRule == 0 && rId != 0) firstRule = rId
                    penX += st.xAdvance * effScaleX
                }

                hitBoxes.add(
                    WordHitBox(
                        surahNo = tok.surah,
                        ayahNo = tok.ayah,
                        wordPos = tok.wordPos,
                        tokenType = tok.type,
                        text = tok.uniq.text,
                        minX = boxLeft,
                        minY = minY,
                        maxX = boxRight,
                        maxY = maxY,
                        tapMinX = boxLeft,
                        tapMinY = top,
                        tapMaxX = boxRight,
                        tapMaxY = bot,
                        primaryRuleId = firstRule,
                        waqfCode = tok.waqfCode,
                        rootStr = options.studyPack?.rootForWord(tok.surah, tok.ayah, tok.wordPos),
                        riwayahDiffKind = riwayahDiff,
                        audioProgress = audioProg,
                    )
                )
                curRight = wordLeftPx
            }
            fillTapGaps(hitBoxes, lineHitStart, top, bot, leftEdge, rightEdge)
            curY += lineHeight
        }

        val lastBaseline = if (rows.isEmpty()) options.paddingVertical else curY - lineHeight
        val bottomDescent = max((-glyphTable.descender) * scale * 1.15f, options.ayahFontScalePx * 0.40f)
        val totalH = if (rows.isEmpty()) {
            2f * options.paddingVertical
        } else {
            lastBaseline + bottomDescent + options.paddingVertical
        }
        return RenderScene(
            width = options.viewportWidth,
            height = totalH,
            backgroundHex = options.theme.backgroundHex,
            inkHex = options.theme.inkHex,
            rects = rects,
            rules = rules,
            glyphs = glyphs,
            hitBoxes = hitBoxes,
        )
    }

    /** Sub-5us gap-aware hit testing across word boxes on a scene. */
    fun hitTest(scene: RenderScene, x: Float, y: Float): WordHitBox? {
        var best: WordHitBox? = null
        var bestDist = Float.POSITIVE_INFINITY
        for (hb in scene.hitBoxes) {
            if (x in hb.tapMinX..hb.tapMaxX && y in hb.tapMinY..hb.tapMaxY) {
                val cx = (hb.minX + hb.maxX) * 0.5f
                val cy = (hb.minY + hb.maxY) * 0.5f
                val d = abs(x - cx) + abs(y - cy) * 2f
                if (d < bestDist) {
                    bestDist = d
                    best = hb
                }
            }
        }
        return best
    }

    /** Sub-letter Makhraj / Cut-Ligature inspector: narrows word hit down to glyph/letter piece slot. */
    fun subLetterHitTest(
        scene: RenderScene,
        primaryTable: MidadGlyphTable,
        x: Float,
        y: Float,
    ): SubLetterHit? {
        if (scene.qvlLetterBoxes.isNotEmpty()) {
            val hitQvl = scene.qvlLetterBoxes.firstOrNull { x in (it.minX - 1.5f)..(it.maxX + 1.5f) && y in (it.minY - 2f)..(it.maxY + 2f) }
            if (hitQvl != null) {
                val word = hitTest(scene, x, y) ?: scene.hitBoxes.getOrNull(hitQvl.wordIdx)
                if (word != null) {
                    return SubLetterHit(
                        word = word,
                        glyphIdx = hitQvl.letterIdx,
                        letterSlot = hitQvl.charStart,
                        charStart = hitQvl.charStart,
                        charEnd = hitQvl.charStart + hitQvl.charLen,
                        tajweedRuleId = word.primaryRuleId,
                        rootStr = word.rootStr,
                        waqfCode = word.waqfCode,
                    )
                }
            }
        }
        val word = hitTest(scene, x, y) ?: return null
        val wk = word.wordKeyPacked
        var bestGlyph: GlyphDraw? = null
        var bestDx = Float.POSITIVE_INFINITY
        for (gd in scene.glyphs) {
            if (gd.sourceKind != 0 || gd.wordKey != wk || gd.glyphIdx !in primaryTable.glyphs.indices) continue
            val path = if (gd.cutPieceIdx >= 0) {
                primaryTable.cutPieces(gd.glyphIdx, gd.clusterLetterCount)?.getOrNull(gd.cutPieceIdx)
                    ?: primaryTable.glyphs[gd.glyphIdx].path
            } else {
                primaryTable.glyphs[gd.glyphIdx].path
            }
            val gx0 = gd.x + path.minX * gd.scaleX
            val gx1 = gd.x + path.maxX * gd.scaleX
            val cx = (gx0 + gx1) * 0.5f
            val dx = abs(x - cx)
            if (dx < bestDx) {
                bestDx = dx
                bestGlyph = gd
            }
        }
        val gd = bestGlyph ?: return SubLetterHit(word, -1, 0, 0, word.text.length, word.primaryRuleId, word.rootStr, word.waqfCode)
        val slot = max(0, gd.cutPieceIdx)
        val textLen = max(1, word.text.length)
        val spanLen = max(1, textLen / max(1, gd.clusterLetterCount))
        val cs = (slot * spanLen).coerceIn(0, textLen - 1)
        val ce = (cs + spanLen).coerceIn(cs + 1, textLen)
        return SubLetterHit(word, gd.glyphIdx, slot, cs, ce, gd.tajweedRuleId, word.rootStr, word.waqfCode)
    }

    private fun resolveAudioProgress(surah: Int, ayah: Int, wordPos: Int, options: RenderOptions): Float {
        val ms = options.activeAudioMs ?: return 0f
        val vt = options.audioTimings?.verse(surah, ayah) ?: return 0f
        if (ms < vt.startMs || ms > vt.endMs) return 0f
        val seg = vt.segments.firstOrNull { it.wordPos1 == wordPos } ?: return 0f
        if (ms < seg.startMs) return 0f
        if (ms >= seg.endMs) return 1f
        return (ms - seg.startMs).toFloat() / max(1, seg.endMs - seg.startMs).toFloat()
    }

    private fun isRootMatch(surah: Int, ayah: Int, wordPos: Int, options: RenderOptions): Boolean {
        val target = options.activeRootStr ?: return false
        val root = options.studyPack?.rootForWord(surah, ayah, wordPos) ?: return false
        return root == target
    }

    private fun emitMushafLineWords(
        words: List<MidadPageWord>,
        placedGlyphs: List<MidadPlacedGlyph>,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
        transformX: (Float) -> Float,
        transformY: (Float) -> Float,
        scale: Float,
        lineTopPx: Float,
        lineBottomPx: Float,
        rects: MutableList<DrawRect>,
        glyphs: MutableList<GlyphDraw>,
        hitBoxes: MutableList<WordHitBox>,
    ) {
        val hitStart = hitBoxes.size
        var minEdge = Float.POSITIVE_INFINITY
        var maxEdge = Float.NEGATIVE_INFINITY
        for (w in words) {
            emitSingleMushafWord(w, placedGlyphs, glyphTable, tajweed, options, transformX, transformY, scale, lineTopPx, lineBottomPx, rects, glyphs, hitBoxes)
            val hb = hitBoxes.last()
            minEdge = min(minEdge, hb.tapMinX)
            maxEdge = max(maxEdge, hb.tapMaxX)
        }
        if (hitBoxes.size > hitStart) {
            fillTapGaps(hitBoxes, hitStart, lineTopPx, lineBottomPx, minEdge - 4f, maxEdge + 4f)
        }
    }

    private fun emitSingleMushafWord(
        w: MidadPageWord,
        placedGlyphs: List<MidadPlacedGlyph>,
        glyphTable: MidadGlyphTable,
        tajweed: MidadTajweedPack?,
        options: RenderOptions,
        transformX: (Float) -> Float,
        transformY: (Float) -> Float,
        scale: Float,
        lineTopPx: Float,
        lineBottomPx: Float,
        rects: MutableList<DrawRect>,
        glyphs: MutableList<GlyphDraw>,
        hitBoxes: MutableList<WordHitBox>,
        sclx: Float = 100f,
    ) {
        val wk = WordKeyPacked.of(w.surahNo, w.ayahNo, w.wordPos).packed
        val ayahKey = w.surahNo * 1000 + w.ayahNo
        val boxL = transformX(min(w.minX, w.x))
        val boxR = transformX(max(w.maxX, w.x + w.advance))
        val boxT = transformY(w.minY)
        val boxB = transformY(w.maxY)

        val spans = spansForToken(tajweed, w.surahNo, w.ayahNo, w.wordPos, w.tokenType)
        val audioProg = resolveAudioProgress(w.surahNo, w.ayahNo, w.wordPos, options)
        val rootMatch = isRootMatch(w.surahNo, w.ayahNo, w.wordPos, options)
        val riwayahDiff = options.compareRiwayah?.let { options.studyPack?.diffKindForWord(it, w.surahNo, w.ayahNo, w.wordPos) } ?: 0

        emitWordHighlightsAndMask(wk, ayahKey, w.tokenType, boxL, boxT, boxR, boxB, options, rects, audioProg, rootMatch, riwayahDiff)

        var firstRule = 0
        for (gi in w.firstGlyphIdx until (w.firstGlyphIdx + w.glyphCount)) {
            val pg = placedGlyphs[gi]
            val rId = emitStyledStepGlyphs(
                glyphIdx = pg.glyphIdx,
                x = transformX(pg.x),
                y = transformY(pg.y),
                scale = scale,
                scaleX = scale,
                sclx = sclx,
                charStart = pg.charStart,
                charEnd = pg.charEnd,
                isLigature = pg.isLigature,
                isMark = pg.isMark,
                colrRuleId = pg.colrRuleId,
                clusterLetterCount = pg.clusterLetterCount,
                text = w.text,
                wordKey = wk,
                tokenType = w.tokenType,
                spans = spans,
                glyphTable = glyphTable,
                options = options,
                glyphs = glyphs,
                rects = rects,
                pacerDimmed = false,
                audioProgress = audioProg,
            )
            if (firstRule == 0 && rId != 0) firstRule = rId
        }

        hitBoxes.add(
            WordHitBox(
                surahNo = w.surahNo,
                ayahNo = w.ayahNo,
                wordPos = w.wordPos,
                tokenType = w.tokenType,
                text = w.text,
                minX = boxL,
                minY = boxT,
                maxX = boxR,
                maxY = boxB,
                tapMinX = boxL,
                tapMinY = lineTopPx,
                tapMaxX = boxR,
                tapMaxY = lineBottomPx,
                primaryRuleId = firstRule,
                waqfCode = w.waqfCode,
                rootStr = options.studyPack?.rootForWord(w.surahNo, w.ayahNo, w.wordPos),
                riwayahDiffKind = riwayahDiff,
                audioProgress = audioProg,
            )
        )
    }

    private fun emitWordHighlightsAndMask(
        wordKey: Long,
        ayahKey: Int,
        tokenType: MidadTokenType,
        minX: Float,
        minY: Float,
        maxX: Float,
        maxY: Float,
        options: RenderOptions,
        rects: MutableList<DrawRect>,
        audioProgress: Float = 0f,
        rootMatch: Boolean = false,
        riwayahDiff: Int = 0,
    ) {
        val w = max(4f, maxX - minX)
        val h = max(8f, maxY - minY)
        if (options.activeAyahKey == ayahKey && tokenType != MidadTokenType.RUB_EL_HIZB) {
            rects.add(DrawRect(minX - 2f, minY - 2f, w + 4f, h + 4f, options.theme.highlightBgHex, 4f, wordKey))
        }
        if (options.activeWordKey?.packed == wordKey) {
            rects.add(DrawRect(minX - 3f, minY - 3f, w + 6f, h + 6f, options.theme.highlightBgHex, 6f, wordKey))
        }
        if (audioProgress > 0f && tokenType == MidadTokenType.WORD) {
            // 120fps smooth RTL-to-LTR karaoke sweep bar inside word box
            val fillW = w * audioProgress.coerceIn(0f, 1f)
            rects.add(DrawRect(maxX - fillW, maxY + 1.5f, fillW, 3f, options.theme.chromeHex, 1.5f, wordKey))
        }
        if (rootMatch && tokenType == MidadTokenType.WORD) {
            rects.add(DrawRect(minX - 2f, minY - 2f, w + 4f, h + 4f, if (options.theme.isDark) "#30FACC15" else "#30D97706", 5f, wordKey))
        }
        if (riwayahDiff > 0 && tokenType == MidadTokenType.WORD) {
            val dHex = if (riwayahDiff == 1) "#30EF4444" else "#3006B6D4"
            rects.add(DrawRect(minX, minY - 3f, w, 2.5f, dHex, 1.5f, wordKey))
        }
        if (ayahKey in options.mutashabihatAyahKeys && tokenType == MidadTokenType.WORD) {
            rects.add(DrawRect(minX, maxY + 2f, w, 2.5f, if (options.theme.isDark) "#60A5FA" else "#2563EB", 1.5f, wordKey))
        }
        if (wordKey in options.searchHighlightWords) {
            rects.add(DrawRect(minX - 2.5f, minY - 2.5f, w + 5f, h + 5f, if (options.theme.isDark) "#55FACC15" else "#55EAB308", 5f, wordKey))
        }
        val fb = options.hifzFeedbackByWord[wordKey]
        if (fb != null && tokenType == MidadTokenType.WORD) {
            val fbHex = when (fb) {
                1 -> "#3810B981" // green correct
                2 -> "#48F59E0B" // amber hesitation
                else -> "#48EF4444" // red mistake
            }
            rects.add(DrawRect(minX - 2f, minY - 2f, w + 4f, h + 4f, fbHex, 5f, wordKey))
        }
        if (isWordMasked(wordKey, tokenType, options)) {
            rects.add(DrawRect(minX - 1f, minY, w + 2f, h, options.theme.maskFillHex, 6f, wordKey))
        }
    }

    private fun isWordMasked(wordKey: Long, tokenType: MidadTokenType, options: RenderOptions): Boolean {
        if (wordKey in options.revealedWordKeys) return false
        if (tokenType == MidadTokenType.AYAH_MARKER || tokenType == MidadTokenType.RUB_EL_HIZB) return false
        return when (options.hifzMaskMode) {
            MidadHifzMaskMode.NONE -> false
            MidadHifzMaskMode.WORDS, MidadHifzMaskMode.AYAHS -> true
            MidadHifzMaskMode.FIRST_LETTER -> false
        }
    }

    private fun emitStyledStepGlyphs(
        glyphIdx: Int,
        x: Float,
        y: Float,
        scale: Float,
        scaleX: Float,
        sclx: Float,
        charStart: Int,
        charEnd: Int,
        isLigature: Boolean,
        isMark: Boolean,
        colrRuleId: Int,
        clusterLetterCount: Int,
        text: String,
        wordKey: Long,
        tokenType: MidadTokenType,
        spans: List<MidadTajweedSpan>,
        glyphTable: MidadGlyphTable,
        options: RenderOptions,
        glyphs: MutableList<GlyphDraw>,
        rects: MutableList<DrawRect>,
        pacerDimmed: Boolean,
        audioProgress: Float,
    ): Int {
        if (options.hideAyahMarkers && tokenType == MidadTokenType.AYAH_MARKER) return 0
        val maskedAll = isWordMasked(wordKey, tokenType, options)
        val firstLetterOnly = !maskedAll &&
            options.hifzMaskMode == MidadHifzMaskMode.FIRST_LETTER &&
            wordKey !in options.revealedWordKeys &&
            tokenType == MidadTokenType.WORD

        val markAlphaMult = if (isMark) options.harakatOpacity.coerceIn(0f, 1f) else 1f
        val pacerMult = if (pacerDimmed) 0.25f else 1f
        val roleCode = if (isMark) 1 else 0

        val cutPieces = if (isLigature && clusterLetterCount > 1) {
            glyphTable.cutPieces(glyphIdx, clusterLetterCount)
        } else {
            null
        }

        if (cutPieces != null && cutPieces.size >= 2) {
            val baseIndices = ArrayList<Int>(cutPieces.size)
            for (ci in charStart until min(charEnd, text.length)) {
                val ch = text[ci]
                if (isBaseArabicLetter(ch)) baseIndices.add(ci)
            }
            var firstRule = 0
            for (pIdx in cutPieces.indices) {
                val subStart = baseIndices.getOrElse(pIdx) { charStart }
                val subEnd = baseIndices.getOrElse(pIdx + 1) { charEnd }
                val picked = pickRuleId(spans, subStart, max(subStart + 1, subEnd))
                val ruleId = if (picked != 0) picked else colrRuleId
                if (firstRule == 0 && ruleId != 0) firstRule = ruleId
                val baseA = when {
                    maskedAll -> 0f
                    firstLetterOnly && subStart > 0 -> 0.08f
                    else -> 1f
                }
                val isoMult = if (options.isolatedTajweedRuleId != null && ruleId != options.isolatedTajweedRuleId) 0.22f else 1f
                val alpha = baseA * markAlphaMult * pacerMult * isoMult
                val hex = resolveGlyphHex(ruleId, isMark, options)
                glyphs.add(GlyphDraw(0, glyphIdx, pIdx, cutPieces.size, x, y, scale, hex, alpha, wordKey, ruleId, sclx, scaleX, roleCode, audioProgress))
                if (options.accessibleTajweed && ruleId in 1..8 && options.tajweedEnabled) {
                    val pPath = cutPieces[pIdx]
                    val cx = x + (pPath.minX + pPath.maxX) * 0.5f * scaleX
                    val ty = y + pPath.minY * scale - 4.5f
                    rects.add(DrawRect(cx - 2f, ty, 4f, 2f, hex, if (ruleId % 2 == 0) 2f else 0.5f, wordKey))
                }
            }
            return firstRule
        }

        val picked = pickRuleId(spans, charStart, charEnd)
        val ruleId = if (picked != 0) picked else colrRuleId
        val baseA = when {
            maskedAll -> 0f
            firstLetterOnly && charStart > 0 -> 0.08f
            else -> 1f
        }
        val isoMult = if (options.isolatedTajweedRuleId != null && ruleId != options.isolatedTajweedRuleId) 0.22f else 1f
        val alpha = baseA * markAlphaMult * pacerMult * isoMult
        val hex = resolveGlyphHex(ruleId, isMark, options)
        glyphs.add(GlyphDraw(0, glyphIdx, -1, 1, x, y, scale, hex, alpha, wordKey, ruleId, sclx, scaleX, roleCode, audioProgress))
        if (options.accessibleTajweed && ruleId in 1..8 && options.tajweedEnabled && glyphIdx in glyphTable.glyphs.indices) {
            val pPath = glyphTable.glyphs[glyphIdx].path
            val cx = x + (pPath.minX + pPath.maxX) * 0.5f * scaleX
            val ty = y + pPath.minY * scale - 4.5f
            rects.add(DrawRect(cx - 2f, ty, 4f, 2f, hex, if (ruleId % 2 == 0) 2f else 0.5f, wordKey))
        }
        return ruleId
    }

    private fun resolveGlyphHex(ruleId: Int, isMark: Boolean, options: RenderOptions): String {
        val usePalette = (ruleId in 1..10 && options.tajweedEnabled) || ruleId >= 11
        if (usePalette) {
            return MidadTajweedPalette.colorFor(ruleId, options.theme.isDark) ?: options.theme.inkHex
        }
        if (isMark && options.twoToneHarakat) {
            return options.theme.harakatHex
        }
        return options.theme.inkHex
    }

    private fun spansForToken(
        tajweed: MidadTajweedPack?,
        surahNo: Int,
        ayahNo: Int,
        wordPos: Int,
        tokenType: MidadTokenType,
    ): List<MidadTajweedSpan> {
        if (tajweed == null || wordPos <= 0) return emptyList()
        val raw = tajweed.spansFor(surahNo, ayahNo, wordPos)
        if (tokenType == MidadTokenType.AYAH_MARKER) {
            // Only keep spans for multi-layer COLR medallions (e.g. kfqpc_v4 backing/ring layers ruleId >= 11);
            // skip accidental word-pos collisions on monochrome/canonical Class B rosettes.
            return if (raw.any { it.ruleId >= 11 }) raw else emptyList()
        }
        return raw
    }

    private fun pickRuleId(spans: List<MidadTajweedSpan>, charStart: Int, charEnd: Int): Int {
        if (spans.isEmpty()) return 0
        for (sp in spans) {
            if (sp.charEnd > charStart && sp.charStart < charEnd) {
                return sp.ruleId
            }
        }
        return 0
    }

    private fun isBaseArabicLetter(ch: Char): Boolean {
        val o = ch.code
        return (o in 0x0621..0x064A) || o == 0x0671 || o == 0x06CC || o == 0x06A9 || o == 0x06BE
    }

    private fun fillTapGaps(
        hitBoxes: MutableList<WordHitBox>,
        startIdx: Int,
        lineTop: Float,
        lineBottom: Float,
        minLeftEdge: Float,
        maxRightEdge: Float,
    ) {
        val count = hitBoxes.size - startIdx
        if (count <= 0) return
        // Order RTL indices by descending center X so adjacent gaps bisect accurately
        val order = (startIdx until hitBoxes.size).sortedByDescending {
            val hb = hitBoxes[it]
            (hb.minX + hb.maxX) * 0.5f
        }
        for (i in order.indices) {
            val idx = order[i]
            val cur = hitBoxes[idx]
            val rightLimit = if (i == 0) {
                max(cur.maxX, maxRightEdge)
            } else {
                val prev = hitBoxes[order[i - 1]]
                0.5f * (cur.maxX + prev.minX)
            }
            val leftLimit = if (i == order.lastIndex) {
                min(cur.minX, minLeftEdge)
            } else {
                val next = hitBoxes[order[i + 1]]
                0.5f * (cur.minX + next.maxX)
            }
            hitBoxes[idx] = cur.copy(
                tapMinX = min(cur.minX, leftLimit),
                tapMaxX = max(cur.maxX, rightLimit),
                tapMinY = lineTop,
                tapMaxY = lineBottom,
            )
        }
    }

    private fun emitLineOrnament(
        ln: MidadPageLine,
        leftPx: Float,
        rightPx: Float,
        topPx: Float,
        bottomPx: Float,
        options: RenderOptions,
        rects: MutableList<DrawRect>,
        glyphs: MutableList<GlyphDraw>,
    ) {
        val orn = options.ornaments
        if (orn == null && options.chromePack == null) return
        val midX = (leftPx + rightPx) * 0.5f
        val midY = (topPx + bottomPx) * 0.5f
        val lineH = max(12f, bottomPx - topPx)
        val lineW = max(60f, rightPx - leftPx)

        if (ln.lineType == MidadLineType.BASMALLAH && orn?.bismillahGlyphIdx != null) {
            val path = orn.table.glyphs[orn.bismillahGlyphIdx].path
            val gw = max(1f, path.maxX - path.minX)
            val gh = max(1f, path.maxY - path.minY)
            val s = min((lineW * 0.65f) / gw, (lineH * 0.88f) / gh)
            val gx = midX - ((path.minX + path.maxX) * 0.5f) * s
            val gy = midY - ((path.minY + path.maxY) * 0.5f) * s
            glyphs.add(GlyphDraw(1, orn.bismillahGlyphIdx, -1, 1, gx, gy, s, options.theme.inkHex, 1f, 0L, 0, role = 2))
            return
        }

        if (ln.lineType == MidadLineType.SURAH_NAME) {
            val tint = options.theme.chromeHex
            if (orn?.titleFrameGlyphIdx != null) {
                val fPath = orn.table.glyphs[orn.titleFrameGlyphIdx].path
                val fw = max(1f, fPath.maxX - fPath.minX)
                val fh = max(1f, fPath.maxY - fPath.minY)
                val fs = min((lineW * 0.94f) / fw, (lineH * 0.96f) / fh)
                val fx = midX - ((fPath.minX + fPath.maxX) * 0.5f) * fs
                val fy = midY - ((fPath.minY + fPath.maxY) * 0.5f) * fs
                glyphs.add(GlyphDraw(1, orn.titleFrameGlyphIdx, -1, 1, fx, fy, fs, tint, 0.92f, 0L, 0, role = 2))
            } else {
                rects.add(DrawRect(leftPx, topPx + lineH * 0.1f, lineW, lineH * 0.8f, options.theme.highlightBgHex, 8f))
            }
            // Prefer crisp QVO2 calligraphic surah title banner when available
            val chromeBanner = options.chromePack?.surahBanner(ln.surahNo)
            if (chromeBanner != null) {
                val cIdx = options.chromePack.items.indexOf(chromeBanner)
                val cPath = chromeBanner.path
                val cw = max(1f, cPath.maxX - cPath.minX)
                val ch = max(1f, cPath.maxY - cPath.minY)
                val cs = min((lineW * 0.44f) / cw, (lineH * 0.62f) / ch)
                val cx = midX - ((cPath.minX + cPath.maxX) * 0.5f) * cs
                val cy = midY - ((cPath.minY + cPath.maxY) * 0.5f) * cs
                glyphs.add(GlyphDraw(2, cIdx, -1, 1, cx, cy, cs, options.theme.inkHex, 1f, 0L, 0, role = 2))
                return
            }
            val surahIdx = orn?.surahGlyphs?.get(ln.surahNo)
            if (surahIdx != null && orn != null) {
                val sPath = orn.table.glyphs[surahIdx].path
                val sw = max(1f, sPath.maxX - sPath.minX)
                val sh = max(1f, sPath.maxY - sPath.minY)
                val ss = min((lineW * 0.42f) / sw, (lineH * 0.62f) / sh)
                val preIdx = orn.surahPrefixGlyphIdx
                if (preIdx != null) {
                    val pPath = orn.table.glyphs[preIdx].path
                    val pw = max(1f, (pPath.maxX - pPath.minX) * ss)
                    val gap = pw * 0.15f
                    val totalBannerW = sw * ss + gap + pw
                    val sx = midX - totalBannerW * 0.5f - sPath.minX * ss
                    val px = midX + totalBannerW * 0.5f - pw - pPath.minX * ss
                    val sy = midY - ((sPath.minY + sPath.maxY) * 0.5f) * ss
                    val py = midY - ((pPath.minY + pPath.maxY) * 0.5f) * ss
                    glyphs.add(GlyphDraw(1, surahIdx, -1, 1, sx, sy, ss, options.theme.inkHex, 1f, 0L, 0, role = 2))
                    glyphs.add(GlyphDraw(1, preIdx, -1, 1, px, py, ss, options.theme.inkHex, 1f, 0L, 0, role = 2))
                } else {
                    val sx = midX - ((sPath.minX + sPath.maxX) * 0.5f) * ss
                    val sy = midY - ((sPath.minY + sPath.maxY) * 0.5f) * ss
                    glyphs.add(GlyphDraw(1, surahIdx, -1, 1, sx, sy, ss, options.theme.inkHex, 1f, 0L, 0, role = 2))
                }
            }
        }
    }

    private fun emitPageChromeAndMarginalia(
        page: MidadPage,
        totalW: Float,
        totalH: Float,
        options: RenderOptions,
        rects: MutableList<DrawRect>,
        rules: MutableList<DrawRule>,
        glyphs: MutableList<GlyphDraw>,
    ) {
        val mX = max(8f, options.paddingHorizontal * 0.55f)
        val mY = max(8f, options.paddingVertical * 0.55f)
        val tint = options.theme.chromeHex
        val isSpreadCover = page.pageNumber in 1..2

        // Multi-tiered illuminated Mushaf double border (outer rule + inner fine rule + corner step ticks)
        val outerGap = if (isSpreadCover) 5.5f else 3.5f
        val ox0 = max(2f, mX - outerGap)
        val oy0 = max(2f, mY - outerGap)
        val ox1 = totalW - ox0
        val oy1 = totalH - oy0
        rules.add(DrawRule(ox0, oy0, ox1, oy0, tint, if (isSpreadCover) 1.7f else 1.3f))
        rules.add(DrawRule(ox0, oy1, ox1, oy1, tint, if (isSpreadCover) 1.7f else 1.3f))
        rules.add(DrawRule(ox0, oy0, ox0, oy1, tint, if (isSpreadCover) 1.7f else 1.3f))
        rules.add(DrawRule(ox1, oy0, ox1, oy1, tint, if (isSpreadCover) 1.7f else 1.3f))

        rules.add(DrawRule(mX, mY, totalW - mX, mY, tint, 0.9f))
        rules.add(DrawRule(mX, totalH - mY, totalW - mX, totalH - mY, tint, 0.9f))
        rules.add(DrawRule(mX, mY, mX, totalH - mY, tint, 0.9f))
        rules.add(DrawRule(totalW - mX, mY, totalW - mX, totalH - mY, tint, 0.9f))

        // Corner step-braid accents around frame
        val tick = if (isSpreadCover) 18f else 12f
        rules.add(DrawRule(ox0 + tick, oy0 - 2f, ox0 + tick, mY + 2f, tint, 0.8f))
        rules.add(DrawRule(ox1 - tick, oy0 - 2f, ox1 - tick, mY + 2f, tint, 0.8f))
        rules.add(DrawRule(ox0 + tick, mY.let { totalH - it - 2f }, ox0 + tick, oy1 + 2f, tint, 0.8f))
        rules.add(DrawRule(ox1 - tick, mY.let { totalH - it - 2f }, ox1 - tick, oy1 + 2f, tint, 0.8f))

        val chrome = options.chromePack ?: return
        val finial = chrome.item("page_corner_finial")
        if (finial != null) {
            val fIdx = chrome.items.indexOf(finial)
            val fw = max(1f, finial.path.maxX - finial.path.minX)
            val fh = max(1f, finial.path.maxY - finial.path.minY)
            val fSize = if (isSpreadCover) 22f else 15f
            val s = fSize / fw
            val pad = 1.5f
            // Render symmetrical finials at all 4 corners cleanly
            glyphs.add(GlyphDraw(2, fIdx, -1, 1, mX + pad, mY + pad, s, tint, 0.82f, 0L, 0, role = 2))
            glyphs.add(GlyphDraw(2, fIdx, -1, 1, totalW - mX - pad, mY + pad, s, tint, 0.82f, 0L, 0, scaleX = -s, role = 2))
            glyphs.add(GlyphDraw(2, fIdx, -1, 1, mX + pad, totalH - mY - pad, -s, tint, 0.82f, 0L, 0, scaleX = s, role = 2))
            glyphs.add(GlyphDraw(2, fIdx, -1, 1, totalW - mX - pad, totalH - mY - pad, -s, tint, 0.82f, 0L, 0, scaleX = -s, role = 2))
        }

        if (isSpreadCover) {
            val crown = chrome.item("page_crown_medallion") ?: chrome.item("rub_el_hizb_star")
            if (crown != null) {
                val cIdx = chrome.items.indexOf(crown)
                val cw = max(1f, crown.path.maxX - crown.path.minX)
                val cs = 22f / cw
                glyphs.add(GlyphDraw(2, cIdx, -1, 1, totalW * 0.5f - 11f, max(1f, oy0 - 11f), cs, tint, 0.88f, 0L, 0, role = 2))
                glyphs.add(GlyphDraw(2, cIdx, -1, 1, totalW * 0.5f - 11f, totalH - mY - 7f, cs, tint, 0.88f, 0L, 0, role = 2))
            }
        }

        val rubStar = chrome.item("rub_el_hizb_star")
        if (rubStar != null && page.marginalia.isNotEmpty()) {
            val rIdx = chrome.items.indexOf(rubStar)
            val rs = 15f / max(1f, rubStar.path.maxX - rubStar.path.minX)
            val contentH = max(1f, totalH - 2f * mY)
            val lineStep = contentH / max(1, page.lines.size).toFloat()
            for ((mi, mg) in page.marginalia.take(4).withIndex()) {
                val lineFraction = ((mg.anchorLine.coerceIn(0, max(0, page.lines.size - 1)) + 0.5f) / max(1, page.lines.size).toFloat())
                val my = mY + lineFraction * contentH - 7.5f + mi * 0.1f + (if (page.lines.isEmpty()) lineStep * mi else 0f)
                val mx = if (page.pageNumber % 2 == 1) max(1f, ox0 - 8f) else min(totalW - 16f, ox1 - 7f)
                glyphs.add(GlyphDraw(2, rIdx, -1, 1, mx, my, rs, tint, 0.9f, 0L, 0, role = 2))
            }
        }
    }
}
