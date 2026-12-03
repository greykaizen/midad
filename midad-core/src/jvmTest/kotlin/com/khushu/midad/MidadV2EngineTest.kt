package com.khushu.midad

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class MidadV2EngineTest {

    private fun packsRoot(): File {
        val direct = File("packs")
        if (direct.isDirectory) return direct
        val parent = File("../packs")
        if (parent.isDirectory) return parent
        error("Could not locate packs directory from ${File(".").absolutePath}")
    }

    @Test
    fun decodesQvo2ChromeAndMrm1StudyAndMat1AudioSidecars() {
        val root = packsRoot()
        val chrome = MidadPackCodec.decodeQvo2(root.resolve("ornaments/chrome.qvo2").readBytes())
        assertTrue(chrome.items.size >= 116)
        assertNotNull(chrome.surahBanner(1))
        assertNotNull(chrome.surahBanner(114))
        assertNotNull(chrome.item("rub_el_hizb_star"))

        val study = MidadPackCodec.decodeMrm1(root.resolve("study/study.mrm1").readBytes())
        assertTrue(study.roots.size > 1500, "Expected >1500 triliteral roots")
        assertTrue(study.wordRoots.size > 40_000)
        assertTrue(study.mutashabihat.size > 700)
        assertTrue(study.riwayahDiffs.containsKey("warsh"))
        assertNotNull(study.rootForWord(1, 1, 1))

        val mat = MidadPackCodec.decodeMat1(root.resolve("study/timings/al_afasy.mat1").readBytes())
        assertEquals("al_afasy", mat.reciter)
        assertEquals(6236, mat.verses.size)
        val v1 = mat.verse(1, 1)
        assertNotNull(v1)
        assertTrue(v1.segments.isNotEmpty())
    }

    @Test
    fun testsKnuthPlassDpAndSubLetterHitAndSpreadAndSlugExpansion() {
        val root = packsRoot()
        val aDir = root.resolve("ayah/dk_madina_v2")
        val glyphs = MidadPackCodec.decodeMag1(aDir.resolve("glyphs.midad").readBytes())
        val runs = MidadPackCodec.decodeMar1(aDir.resolve("runs.midad").readBytes())
        val spans = MidadPackCodec.decodeMas1(aDir.resolve("spans.midad").readBytes())
        val study = MidadPackCodec.decodeMrm1(root.resolve("study/study.mrm1").readBytes())
        val mat = MidadPackCodec.decodeMat1(root.resolve("study/timings/al_afasy.mat1").readBytes())
        val chrome = MidadPackCodec.decodeQvo2(root.resolve("ornaments/chrome.qvo2").readBytes())

        // Verify continuous CFF2 SCLX morph interpolation works on variable glyphs
        val morphGlyph = glyphs.glyphs.firstOrNull { it.sclxDeltas != null }
        if (morphGlyph != null) {
            val morphed = morphGlyph.interpolatePath(160f)
            assertEquals(morphGlyph.path.coords.size, morphed.coords.size)
        }

        val v1 = mat.verse(1, 1)!!
        val opts = MidadLayoutEngine.RenderOptions(
            layoutMode = MidadLayoutMode.READING,
            theme = MidadThemePreset.EMERALD_NIGHT,
            viewportWidth = 560f,
            tajweedEnabled = true,
            accessibleTajweed = true,
            knuthPlassDp = true,
            twoToneHarakat = true,
            harakatOpacity = 0.75f,
            studyPack = study,
            activeRootStr = study.rootForWord(1, 1, 2),
            compareRiwayah = "warsh",
            audioTimings = mat,
            activeAudioMs = v1.segments.first().startMs + 50,
            chromePack = chrome,
        )
        val scene = MidadLayoutEngine.layoutAyahRuns(runs.surah(1), runs, glyphs, spans, opts)
        assertTrue(scene.hitBoxes.isNotEmpty())
        assertTrue(scene.glyphs.isNotEmpty())

        // Verify sub-letter hitTest and Slug atom expansion
        val hb0 = scene.hitBoxes.first()
        val sub = MidadLayoutEngine.subLetterHitTest(scene, glyphs, (hb0.minX + hb0.maxX) * 0.5f, (hb0.minY + hb0.maxY) * 0.5f)
        assertNotNull(sub)
        val atomsScene = MidadSlugScene.expandToAtomInstances(scene, glyphs)
        assertTrue(atomsScene.isNotEmpty(), "Expected expanded atom instances for Slug shader")

        // Verify RTL 2-page facing spread + QVO2 banner rendering + Quote card SVG
        val mDir = root.resolve("mushaf/dk_madina_v2")
        val mGlyphs = MidadPackCodec.decodeMag1(mDir.resolve("glyphs.midad").readBytes())
        val mRuns = MidadPackCodec.decodeMar1(mDir.resolve("runs.midad").readBytes())
        val p1 = MidadPackCodec.decodeMap2(mDir.resolve("pages/p001.mpage").readBytes(), mRuns)
        val p2 = MidadPackCodec.decodeMap2(mDir.resolve("pages/p002.mpage").readBytes(), mRuns)
        val spread = MidadLayoutEngine.layoutBookSpread(
            p1, p2, mGlyphs, spans,
            opts.copy(layoutMode = MidadLayoutMode.RTL_FACING_SPREAD, viewportWidth = 1020f),
        )
        assertTrue(spread.width >= 1000f)
        assertTrue(spread.hitBoxes.size >= p1.words.size + p2.words.size)

        val cardSvg = MidadSvgExporter.exportQuoteCardSvg(scene, glyphs, "Al-Fatihah", "1:1-7", null, chrome)
        assertTrue(cardSvg.contains("<svg") && cardSvg.contains("Al-Fatihah"))
    }

    @Test
    fun testsZeroGcSceneArenaAndMidadSlugBuilder() {
        val root = packsRoot()
        val aDir = root.resolve("ayah/dk_madina_v2")
        val glyphs = MidadPackCodec.decodeMag1(aDir.resolve("glyphs.midad").readBytes())
        val runs = MidadPackCodec.decodeMar1(aDir.resolve("runs.midad").readBytes())
        val spans = MidadPackCodec.decodeMas1(aDir.resolve("spans.midad").readBytes())

        val opts = MidadLayoutEngine.RenderOptions(
            layoutMode = MidadLayoutMode.READING,
            theme = MidadThemePreset.LIGHT,
            viewportWidth = 600f,
            tajweedEnabled = true,
        )
        val scene = MidadLayoutEngine.layoutAyahRuns(runs.surah(1), runs, glyphs, spans, opts)
        val arena = MidadSceneBuffer()
        arena.populateFromScene(scene, glyphs)
        assertTrue(arena.glyphCount == scene.glyphs.size)
        assertTrue(arena.atomCount > 0, "Expected expanded atom instances inside zero-GC arena")

        // Reuse same arena cleanly across a second render without allocating new backing storage
        val prevCap = arena.atomIds.size
        arena.populateFromScene(scene, glyphs)
        assertEquals(prevCap, arena.atomIds.size)

        // Verify pure-Kotlin MidadSlugBuilder + compact per-page table builder on kfqpc_v4 juz01 page 3
        val atoms = if (glyphs.atoms.isNotEmpty()) glyphs.atoms else glyphs.sharedAtoms
        val builtSlug = MidadSlugBuilder.buildFromAtoms(atoms)
        assertEquals(atoms.size, builtSlug.atoms.size)
        assertTrue(builtSlug.curveFloats.isNotEmpty())
        assertTrue(builtSlug.bandRefs.isNotEmpty())

        val v4Dir = root.resolve("mushaf/kfqpc_v4")
        val dictFile = v4Dir.resolve("atoms.zdict")
        val dictBytes = if (dictFile.isFile) dictFile.readBytes() else null
        val coreFile = v4Dir.resolve("core_masters.midad")
        val v4MasterFile = if (coreFile.isFile) coreFile else v4Dir.resolve("master_atoms.midad")
        val v4Master = if (coreFile.isFile) {
            MidadPackCodec.decodeMag4(v4MasterFile.readBytes(), dictBytes = dictBytes)
        } else {
            MidadPackCodec.decodeMag1(v4MasterFile.readBytes())
        }
        val v4Juz = MidadPackCodec.decodeMjuz(v4Dir.resolve("juz/juz01.mjuz").readBytes(), dictBytes)
        val p3MagBytes = v4Juz.pages[3]!!.second
        val v4P3Mag = if (p3MagBytes[3] == '4'.code.toByte()) {
            MidadPackCodec.decodeMag4(
                p3MagBytes,
                sharedBank = v4Master.atomBank,
                localBank = v4Juz.localAtomBank,
                dictBytes = dictBytes,
            )
        } else {
            MidadPackCodec.decodeMag3(p3MagBytes, v4Master.atoms)
        }
        val (compactSlug, remap) = MidadSlugBuilder.buildCompactForTable(v4P3Mag)
        assertTrue(compactSlug.atoms.size in 100..2500, "Compact page Slug atom count should be tiny vs master pool, got ${compactSlug.atoms.size}")
        assertEquals(compactSlug.atoms.size, remap.size)

        // Verify MIDAD4 study packs (MATX + MWBW + madani QVL4) when present on disk
        val matxFile = root.resolve("study/search.matx")
        if (matxFile.isFile) {
            val sIdx = MidadPackCodec.decodeMatx(matxFile.readBytes())
            assertEquals(6236, sIdx.ayahCount)
            assertTrue(sIdx.rootCount > 1500)
            val hits = sIdx.search("الحمد لله رب العالمين", 10)
            assertTrue(hits.any { it.surah == 1 && it.ayah == 2 }, "Expected Al-Fatiha 1:2 search hit")
        }
        val wbwFile = root.resolve("study/wbw_en.mwbw")
        if (wbwFile.isFile) {
            val wbw = MidadPackCodec.decodeMwbw(wbwFile.readBytes())
            assertEquals(6236, wbw.verseCount)
            assertEquals("In (the) name", wbw.wordGloss(1, 1, 1)?.first)
        }
        val madDir = root.resolve("mushaf/madani_1441")
        val madJuz1 = madDir.resolve("juz/juz01.mjuz")
        if (madJuz1.isFile) {
            val mDictFile = madDir.resolve("atoms.zdict")
            val mDict = if (mDictFile.isFile) mDictFile.readBytes() else null
            val mArch = MidadPackCodec.decodeMjuz(madJuz1.readBytes(), mDict)
            val qvlB = mArch.qvlPages[1]
            if (qvlB != null) {
                val letters = MidadPackCodec.decodeQvl4(qvlB)
                assertTrue(letters.size >= 140, "Expected >=140 segmented QVL4 letters on Page 1")
            }
        }
    }
}
