package com.khushu.midad

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class MidadV5EngineTest {

    private fun packsRoot(): File {
        val direct = File("packs")
        if (direct.isDirectory) return direct
        val parent = File("../packs")
        if (parent.isDirectory) return parent
        error("Could not locate packs directory from ${File(".").absolutePath}")
    }

    @Test
    fun decodesOfflineMmorMorphologyMtrfTafsirAndMultiLangMwbw() {
        val study = packsRoot().resolve("study")

        val mmor = MidadPackCodec.decodeMmor(study.resolve("morphology.mmor").readBytes())
        assertTrue(mmor.entries.size >= 77_000, "Expected >=77k morphology words, got ${mmor.entries.size}")
        val m111 = mmor.word(1, 1, 1)
        assertNotNull(m111)
        assertTrue(m111.pos.isNotEmpty())
        assertEquals("سمو", m111.root)

        val muyassar = MidadPackCodec.decodeMtrf(study.resolve("tafsir_muyassar_ar.mtrf").readBytes())
        assertEquals("muyassar_ar", muyassar.slug)
        assertTrue(muyassar.entries.size >= 5000)
        assertTrue((muyassar.ayah(1, 1)?.length ?: 0) > 20)

        val wbwUr = MidadPackCodec.decodeMwbw(study.resolve("wbw_ur.mwbw").readBytes())
        assertEquals("ur", wbwUr.lang)
        assertTrue(wbwUr.wordCount >= 80_000)
        assertNotNull(wbwUr.wordGloss(1, 1, 1))
    }

    @Test
    fun decodesClassBMblk5SelfContainedAndRunsKnuthPlassAdaptiveWithFourCornerChrome() {
        val root = packsRoot()
        val dkBlkFile = root.resolve("mushaf/dk_madina_v2/blocks/b001.mblk")
        assertTrue(dkBlkFile.isFile, "Missing dk_madina_v2/blocks/b001.mblk")
        val blk = MidadPackCodec.decodeMblk5(dkBlkFile.readBytes())
        assertEquals(1, blk.blockIdx)
        assertEquals(1, blk.editionClass)
        assertTrue(blk.pages.containsKey(1))

        val runs = blk.localRuns!!
        val glyphs = blk.localGlyphTable!!
        val spans = blk.localSpans
        val page1 = MidadPackCodec.decodeMap2(blk.pages[1]!!.first, runs)
        assertEquals(1, page1.pageNumber)
        assertTrue(page1.words.isNotEmpty())

        val chrome = MidadPackCodec.decodeQvo2(root.resolve("ornaments/chrome.qvo2").readBytes())
        assertNotNull(chrome.item("page_crown_medallion"))
        assertNotNull(chrome.item("page_corner_finial"))

        val adaptiveScene = MidadLayoutEngine.layoutMushafPage(
            page1,
            glyphs,
            spans,
            MidadLayoutEngine.RenderOptions(
                layoutMode = MidadLayoutMode.ADAPTIVE,
                theme = MidadThemePreset.WARM_PAPER,
                viewportWidth = 440f,
                tajweedEnabled = true,
                knuthPlassDp = true,
                chromePack = chrome,
                showChromeBorders = true,
                isolatedTajweedRuleId = 2,
            ),
        )
        assertTrue(adaptiveScene.hitBoxes.size == page1.words.size)
        // 4 corner finials + crown medallions emitted cleanly inside chrome role=2
        val cornerDraws = adaptiveScene.glyphs.count { it.sourceKind == 2 && it.role == 2 }
        assertTrue(cornerDraws >= 4, "Expected at least 4 corner chrome ornaments, got $cornerDraws")
    }

    @Test
    fun decodesClassACSpreadOnMadani1441WithSeparatePerPageGlyphTables() {
        val root = packsRoot()
        val mDir = root.resolve("mushaf/madani_1441")
        val coreTable = MidadPackCodec.decodeMag5(mDir.resolve("core_masters_v5.midad").readBytes())
        val core = coreTable.atomBank!!
        val blk = MidadPackCodec.decodeMblk5(mDir.resolve("blocks/b001.mblk").readBytes())
        assertEquals(0, blk.editionClass)

        val p1 = MidadPackCodec.decodeMap2(blk.pages[1]!!.first)
        val p2 = MidadPackCodec.decodeMap2(blk.pages[2]!!.first)
        val t1 = MidadPackCodec.decodeMag5(blk.pages[1]!!.second, sharedBank = core, localBank = blk.localAtomBank)
        val t2 = MidadPackCodec.decodeMag5(blk.pages[2]!!.second, sharedBank = core, localBank = blk.localAtomBank)

        val merged = MidadLayoutEngine.mergeGlyphTablesForSpread(t1, t2)
        assertEquals(t1.glyphs.size + t2.glyphs.size, merged.glyphs.size)

        val spreadScene = MidadLayoutEngine.layoutBookSpread(
            rightPage = p1,
            leftPage = p2,
            glyphTable = t1,
            tajweed = null,
            options = MidadLayoutEngine.RenderOptions(
                layoutMode = MidadLayoutMode.RTL_FACING_SPREAD,
                theme = MidadThemePreset.WARM_PAPER,
                viewportWidth = 960f,
                showChromeBorders = true,
            ),
            leftGlyphTable = t2,
        )
        val mainDraws = spreadScene.glyphs.filter { it.sourceKind == 0 }
        val leftDraws = mainDraws.filter { it.glyphIdx >= t1.glyphs.size }
        assertTrue(
            leftDraws.size > 50,
            "Left spread glyphs must offset into second page table (got leftDraws=${leftDraws.size}, right=${t1.glyphs.size})",
        )
        var nonEmptyLeft = 0
        for (g in mainDraws) {
            assertTrue(g.glyphIdx in merged.glyphs.indices, "Invalid glyphIdx=${g.glyphIdx}")
            val expectedSrc = if (g.glyphIdx < t1.glyphs.size) t1.glyphs[g.glyphIdx] else t2.glyphs[g.glyphIdx - t1.glyphs.size]
            assertEquals(expectedSrc.path.ops.size, merged.glyphs[g.glyphIdx].path.ops.size)
            if (g.glyphIdx >= t1.glyphs.size && merged.glyphs[g.glyphIdx].path.ops.isNotEmpty()) {
                nonEmptyLeft++
            }
        }
        assertTrue(nonEmptyLeft > 50, "Expected >50 non-empty left glyphs, got $nonEmptyLeft")
    }

    @Test
    fun decodesUniversalSpecimensPackAndLayoutsAll39Styles() {
        val mspec = packsRoot().resolve("ornaments/specimens.mspec")
        assertTrue(mspec.isFile, "Missing ornaments/specimens.mspec")
        val pack = MidadPackCodec.decodeSpecimens(mspec.readBytes())
        assertEquals(39, pack.entries.size)
        val ayahCount = pack.entries.count { it.kind == 0 }
        val mushafCount = pack.entries.count { it.kind == 1 }
        assertEquals(24, ayahCount)
        assertEquals(15, mushafCount)

        for (entry in pack.entries) {
            val scene = MidadLayoutEngine.layoutMushafPage(
                page = entry.page,
                glyphTable = entry.glyphTable,
                tajweed = pack.tajweed(entry.scriptCode),
                options = MidadLayoutEngine.RenderOptions(
                    layoutMode = MidadLayoutMode.FITTED,
                    theme = MidadThemePreset.WARM_PAPER,
                    viewportWidth = 340f,
                    viewportHeight = if (entry.kind == 0) 64f else 132f,
                    paddingHorizontal = 10f,
                    paddingVertical = 6f,
                    tajweedEnabled = true,
                    showChromeBorders = false,
                ),
            )
            assertTrue(scene.glyphs.isNotEmpty(), "Specimen ${entry.id} produced empty scene")
            assertTrue(scene.width > 0f && scene.height > 0f, "Specimen ${entry.id} invalid bounds")
        }
    }
}
