package com.khushu.midad

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class MidadPackCodecTest {

    private fun packsRoot(): File {
        val direct = File("packs")
        if (direct.isDirectory) return direct
        val parent = File("../packs")
        if (parent.isDirectory) return parent
        error("Could not locate packs directory from ${File(".").absolutePath}")
    }

    @Test
    fun decodesUthmaniHafsAyahPack() {
        val dir = packsRoot().resolve("ayah/uthmani_hafs")
        val glyphs = MidadPackCodec.decodeMag1(dir.resolve("glyphs.midad").readBytes())
        val runs = MidadPackCodec.decodeMar1(dir.resolve("runs.midad").readBytes())
        val spans = MidadPackCodec.decodeMas1(dir.resolve("spans.midad").readBytes())

        assertTrue(glyphs.quant >= 4, "Expected quant >= 4")
        assertTrue(glyphs.unitsPerEm > 0f)
        assertTrue(glyphs.glyphs.isNotEmpty(), "Expected decoded glyphs")
        assertTrue(glyphs.cutLigatures.size >= 40, "Expected >= 40 cut ligatures for uthmani_hafs, got ${glyphs.cutLigatures.size}")
        assertTrue(glyphs.glyphs.any { it.path.ops.isNotEmpty() && it.path.coords.isNotEmpty() })

        assertEquals("uthmani_hafs", runs.fontId)
        assertEquals("uthmani", runs.scriptCode)
        assertEquals(64, runs.textSha256.length)
        assertEquals(6236, runs.ayahs.size)

        val fatihah1 = runs.ayah(1, 1)
        assertNotNull(fatihah1)
        assertTrue(fatihah1.tokens.isNotEmpty())
        val firstWord = runs.uniqueWords[fatihah1.tokens.first().uniqueWordIdx]
        assertTrue(firstWord.steps.isNotEmpty())
        assertTrue(firstWord.advance > 0f)
        assertTrue(firstWord.steps.all { it.glyphIdx in glyphs.glyphs.indices })

        assertEquals(49688, spans.spansByWord.size)
        val rahmanSpans = spans.spansFor(1, 1, 3)
        assertFalse(rahmanSpans.isEmpty(), "Expected tajweed spans on 1:1:3")
        assertTrue(rahmanSpans.all { it.charEnd > it.charStart && it.ruleId in 1..10 })
    }

    @Test
    fun decodesDkMadinaMushafPack() {
        val dir = packsRoot().resolve("mushaf/dk_madina_v2")
        val glyphs = MidadPackCodec.decodeMag1(dir.resolve("glyphs.midad").readBytes())
        val runs = MidadPackCodec.decodeMar1(dir.resolve("runs.midad").readBytes())
        val page1 = MidadPackCodec.decodeMap2(dir.resolve("pages/p001.mpage").readBytes(), runs)
        val page42 = MidadPackCodec.decodeMap2(dir.resolve("pages/p042.mpage").readBytes(), runs)

        assertTrue(glyphs.glyphs.isNotEmpty())
        assertTrue(glyphs.atoms.isNotEmpty(), "Expected MAG2 atoms on dk_madina_v2")
        assertEquals(1, page1.pageNumber)
        assertTrue(page1.pageWidth > 0f && page1.pageHeight > 0f)
        assertTrue(page1.lines.isNotEmpty())
        assertTrue(page1.words.isNotEmpty())
        assertTrue(page1.glyphs.isNotEmpty())
        assertTrue(page1.glyphs.all { it.glyphIdx in glyphs.glyphs.indices })

        assertEquals(42, page42.pageNumber)
        assertEquals(15, page42.lines.size, "Madani page 42 must have 15 lines")
        assertTrue(page42.words.any { it.surahNo == 2 && it.ayahNo == 255 }, "Ayat al-Kursi is on page 42")
    }

    @Test
    fun decodesIndoPakNastaleeqCutLigaturesAndPage() {
        val ayahDir = packsRoot().resolve("ayah/indopak_nastaleeq")
        val ayahGlyphs = MidadPackCodec.decodeMag1(ayahDir.resolve("glyphs.midad").readBytes())
        assertTrue(ayahGlyphs.cutLigatures.isNotEmpty(), "Expected Nastaleeq cut ligatures")
        ayahGlyphs.cutLigatures.values.forEach { pieces ->
            assertTrue(pieces.size >= 2)
            assertTrue(pieces.all { it.ops.isNotEmpty() && it.coords.isNotEmpty() })
        }

        val mushafDir = packsRoot().resolve("mushaf/indopak_15_nastaleeq")
        val mGlyphs = MidadPackCodec.decodeMag1(mushafDir.resolve("glyphs.midad").readBytes())
        val mRuns = MidadPackCodec.decodeMar1(mushafDir.resolve("runs.midad").readBytes())
        val p1 = MidadPackCodec.decodeMap2(mushafDir.resolve("pages/p001.mpage").readBytes(), mRuns)
        assertTrue(mGlyphs.glyphs.isNotEmpty())
        assertTrue(p1.words.isNotEmpty())
        assertTrue(p1.glyphs.isNotEmpty())
    }
}
