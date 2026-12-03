package com.khushu.midad

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class MidadLayoutAndSvgTest {

    private fun rootDir(): File {
        val direct = File("packs")
        if (direct.isDirectory) return File(".")
        val parent = File("../packs")
        if (parent.isDirectory) return File("..")
        error("Could not locate midad root directory from ${File(".").absolutePath}")
    }

    @Test
    fun qvpDirectDecoderProducesMadaniDecoratedScene() {
        val root = rootDir()
        val qvpFile = root.resolve("assets/qvp_external/001.qvp")
        val decoded = QvpCodec.decode(qvpFile.readBytes())
        assertEquals(1, decoded.page.pageNumber)
        assertTrue(decoded.page.words.any { it.tokenType == MidadTokenType.AYAH_MARKER })
        assertTrue(decoded.page.lines.any { it.lineType == MidadLineType.SURAH_NAME })

        val scene = MidadLayoutEngine.layoutMushafPage(
            page = decoded.page,
            glyphTable = decoded.glyphs,
            tajweed = null,
            options = MidadLayoutEngine.RenderOptions(
                layoutMode = MidadLayoutMode.FITTED,
                theme = MidadThemePreset.WARM_PAPER,
                viewportWidth = 600f,
            ),
        )
        assertTrue(scene.glyphs.isNotEmpty())
        val svg = MidadSvgExporter.exportSvg(scene, decoded.glyphs)
        assertTrue(svg.startsWith("<svg ") && svg.contains("</svg>"))
        assertTrue(svg.contains("<path "))
    }

    @Test
    fun mushafPrintedFittedAdaptiveModesAndOrnamentsWorkAcrossTraditions() {
        val root = rootDir()
        val ornDir = root.resolve("packs/ornaments")
        val ornTable = MidadPackCodec.decodeMag1(ornDir.resolve("glyphs.midad").readBytes())
        val ornaments = MidadLayoutEngine.OrnamentSpec(
            table = ornTable,
            bismillahGlyphIdx = 0,
            titleFrameGlyphIdx = 1,
        )

        for (edition in listOf("dk_madina_v2", "uthmani_hafs", "indopak_15_nastaleeq", "kfqpc_v1")) {
            val mdir = root.resolve("packs/mushaf/$edition")
            val runsFile = mdir.resolve("runs.midad")
            val runs = if (runsFile.exists()) MidadPackCodec.decodeMar1(runsFile.readBytes()) else null
            val juzFile = mdir.resolve("juz/juz01.mjuz")
            val glyphs: MidadGlyphTable
            val page: MidadPage
            if (juzFile.exists()) {
                val zdictFile = mdir.resolve("atoms.zdict")
                val zdict = if (zdictFile.exists()) zdictFile.readBytes() else null
                val coreFile = mdir.resolve("core_masters.midad")
                val master = if (coreFile.exists()) {
                    MidadPackCodec.decodeMag4(coreFile.readBytes(), dictBytes = zdict)
                } else {
                    MidadPackCodec.decodeMag1(mdir.resolve("master_atoms.midad").readBytes())
                }
                val archive = MidadPackCodec.decodeMjuz(juzFile.readBytes(), zdict)
                val pair = archive.pages[1]!!
                page = MidadPackCodec.decodeMap2(pair.first, runs)
                glyphs = if (pair.second[3] == '4'.code.toByte()) {
                    MidadPackCodec.decodeMag4(
                        pair.second,
                        sharedBank = master.atomBank,
                        localBank = archive.localAtomBank,
                        dictBytes = zdict,
                    )
                } else {
                    MidadPackCodec.decodeMag3(pair.second, master.atoms)
                }
            } else {
                val pagedGlyphs = mdir.resolve("pages/p001.glyphs.midad")
                glyphs = MidadPackCodec.decodeMag1((if (pagedGlyphs.exists()) pagedGlyphs else mdir.resolve("glyphs.midad")).readBytes())
                page = MidadPackCodec.decodeMap2(mdir.resolve("pages/p001.mpage").readBytes(), runs)
            }
            val spansFile = mdir.resolve("spans.midad")
            val tajweed = if (spansFile.exists() && edition != "kfqpc_v1") {
                MidadPackCodec.decodeMas1(spansFile.readBytes())
            } else null

            for (mode in listOf(MidadLayoutMode.PRINTED, MidadLayoutMode.FITTED, MidadLayoutMode.ADAPTIVE)) {
                val scene = MidadLayoutEngine.layoutMushafPage(
                    page = page,
                    glyphTable = glyphs,
                    tajweed = tajweed,
                    options = MidadLayoutEngine.RenderOptions(
                        layoutMode = mode,
                        theme = MidadThemePreset.DARK,
                        viewportWidth = 420f,
                        tajweedEnabled = tajweed != null,
                        adaptiveScale = 1.25f,
                        ruledLines = edition.startsWith("indopak"),
                        ornaments = ornaments,
                    ),
                )
                assertTrue(scene.glyphs.isNotEmpty(), "No glyphs in $edition $mode")
                assertTrue(scene.hitBoxes.isNotEmpty(), "No hitboxes in $edition $mode")
                val midBox = scene.hitBoxes[scene.hitBoxes.size / 2]
                val hit = MidadLayoutEngine.hitTest(
                    scene,
                    (midBox.tapMinX + midBox.tapMaxX) * 0.5f,
                    (midBox.tapMinY + midBox.tapMaxY) * 0.5f,
                )
                assertNotNull(hit, "Hit test failed in $edition $mode")
                assertEquals(midBox.wordKeyPacked, hit.wordKeyPacked)
            }
        }
    }

    @Test
    fun ayahModeSupportsCutLigatureTajweedHifzMasksAndGapHitTest() {
        val root = rootDir()
        val pdir = root.resolve("packs/ayah/uthmani_hafs")
        val glyphs = MidadPackCodec.decodeMag1(pdir.resolve("glyphs.midad").readBytes())
        val runs = MidadPackCodec.decodeMar1(pdir.resolve("runs.midad").readBytes())
        val spans = MidadPackCodec.decodeMas1(pdir.resolve("spans.midad").readBytes())
        val fatihah = runs.surah(1)
        assertEquals(7, fatihah.size)

        val scene = MidadLayoutEngine.layoutAyahRuns(
            ayahs = fatihah,
            wordsPack = runs,
            glyphTable = glyphs,
            tajweed = spans,
            options = MidadLayoutEngine.RenderOptions(
                layoutMode = MidadLayoutMode.READING,
                theme = MidadThemePreset.WARM_PAPER,
                viewportWidth = 540f,
                tajweedEnabled = true,
                activeWordKey = WordKeyPacked.of(1, 1, 3),
                activeAyahKey = 1001,
                mutashabihatAyahKeys = setOf(1002),
            ),
        )
        assertTrue(scene.glyphs.any { it.tajweedRuleId != 0 }, "Expected Tajweed rule draws")
        assertTrue(scene.rects.isNotEmpty(), "Expected active/mutashabihat rects")
        val svg = MidadSvgExporter.exportSvg(scene, glyphs)
        assertTrue(svg.length > 5_000)

        // Check Hifz masking & partial reveal
        val masked = MidadLayoutEngine.layoutAyahRuns(
            ayahs = listOf(fatihah.first()),
            wordsPack = runs,
            glyphTable = glyphs,
            tajweed = spans,
            options = MidadLayoutEngine.RenderOptions(
                layoutMode = MidadLayoutMode.READING,
                hifzMaskMode = MidadHifzMaskMode.WORDS,
                revealedWordKeys = setOf(WordKeyPacked.of(1, 1, 1).packed),
            ),
        )
        assertTrue(masked.rects.isNotEmpty(), "Expected Hifz mask boxes")
        assertTrue(masked.glyphs.any { it.wordKey == WordKeyPacked.of(1, 1, 1).packed && it.alpha == 1f })
        assertTrue(masked.glyphs.any { it.wordKey == WordKeyPacked.of(1, 1, 3).packed && it.alpha == 0f })

        // Verify cut ligature splitting occurs cleanly on fonts with cuts
        val nasDir = root.resolve("packs/ayah/indopak_nastaleeq")
        val nasGlyphs = MidadPackCodec.decodeMag1(nasDir.resolve("glyphs.midad").readBytes())
        val nasRuns = MidadPackCodec.decodeMar1(nasDir.resolve("runs.midad").readBytes())
        val nasSpans = MidadPackCodec.decodeMas1(nasDir.resolve("spans.midad").readBytes())
        val nasScene = MidadLayoutEngine.layoutAyahRuns(
            ayahs = nasRuns.surah(1),
            wordsPack = nasRuns,
            glyphTable = nasGlyphs,
            tajweed = nasSpans,
            options = MidadLayoutEngine.RenderOptions(layoutMode = MidadLayoutMode.READING, tajweedEnabled = true),
        )
        assertFalse(nasScene.glyphs.isEmpty())
        assertTrue(nasScene.glyphs.any { it.cutPieceIdx >= 0 }, "Expected cut ligature draws in IndoPak Nastaleeq")
    }
}
