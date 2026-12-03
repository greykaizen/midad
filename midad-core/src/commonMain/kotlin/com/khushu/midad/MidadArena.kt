package com.khushu.midad

import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

/**
 * Reusable zero-GC primitive buffers for layout scenes and atom-granular WebGL2 Slug instances.
 * Reused across frames and page turns without allocating boxed draw records or JSON strings.
 */
class MidadSceneBuffer(
    initialGlyphs: Int = 1024,
    initialAtoms: Int = 2048,
    initialRects: Int = 64,
    initialRules: Int = 64,
) {
    var width: Float = 0f
    var height: Float = 0f
    var backgroundArgb: Int = 0xFFFFFFFF.toInt()
    var inkArgb: Int = 0xFF151515.toInt()

    var rectCount: Int = 0
        private set
    var rectCoords: FloatArray = FloatArray(initialRects * 5) // x, y, w, h, radius
        private set
    var rectColors: IntArray = IntArray(initialRects)
        private set

    var ruleCount: Int = 0
        private set
    var ruleCoords: FloatArray = FloatArray(initialRules * 5) // x1, y1, x2, y2, strokeW
        private set
    var ruleColors: IntArray = IntArray(initialRules)
        private set

    var glyphCount: Int = 0
        private set
    var glyphSourceKinds: IntArray = IntArray(initialGlyphs)
        private set
    var glyphIndices: IntArray = IntArray(initialGlyphs)
        private set
    var glyphCutPieces: IntArray = IntArray(initialGlyphs)
        private set
    var glyphClusterLetters: IntArray = IntArray(initialGlyphs)
        private set
    var glyphTransforms: FloatArray = FloatArray(initialGlyphs * 5) // x, y, scaleX, scaleY, alpha
        private set
    var glyphSclxs: FloatArray = FloatArray(initialGlyphs)
        private set
    var glyphRoles: IntArray = IntArray(initialGlyphs)
        private set
    var glyphColors: IntArray = IntArray(initialGlyphs)
        private set
    var glyphProgress: FloatArray = FloatArray(initialGlyphs)
        private set

    var atomCount: Int = 0
        private set
    var atomIds: IntArray = IntArray(initialAtoms)
        private set
    var atomShared: ByteArray = ByteArray(initialAtoms)
        private set
    var atomKinds: IntArray = IntArray(initialAtoms)
        private set
    // Interleaved [x, y, width, height, scaleX, scaleY, alpha, progress] per atom instance.
    var atomTransforms: FloatArray = FloatArray(initialAtoms * 8)
        private set
    var atomColors: IntArray = IntArray(initialAtoms)
        private set

    fun clear() {
        rectCount = 0
        ruleCount = 0
        glyphCount = 0
        atomCount = 0
    }

    private fun ensureRectCap(need: Int) {
        if (need <= rectColors.size) return
        val next = max(rectColors.size * 2, need)
        rectCoords = rectCoords.copyOf(next * 5)
        rectColors = rectColors.copyOf(next)
    }

    private fun ensureRuleCap(need: Int) {
        if (need <= ruleColors.size) return
        val next = max(ruleColors.size * 2, need)
        ruleCoords = ruleCoords.copyOf(next * 5)
        ruleColors = ruleColors.copyOf(next)
    }

    private fun ensureGlyphCap(need: Int) {
        if (need <= glyphIndices.size) return
        val next = max(glyphIndices.size * 2, need)
        glyphSourceKinds = glyphSourceKinds.copyOf(next)
        glyphIndices = glyphIndices.copyOf(next)
        glyphCutPieces = glyphCutPieces.copyOf(next)
        glyphClusterLetters = glyphClusterLetters.copyOf(next)
        glyphTransforms = glyphTransforms.copyOf(next * 5)
        glyphSclxs = glyphSclxs.copyOf(next)
        glyphRoles = glyphRoles.copyOf(next)
        glyphColors = glyphColors.copyOf(next)
        glyphProgress = glyphProgress.copyOf(next)
    }

    private fun ensureAtomCap(need: Int) {
        if (need <= atomIds.size) return
        val next = max(atomIds.size * 2, need)
        atomIds = atomIds.copyOf(next)
        atomShared = atomShared.copyOf(next)
        atomKinds = atomKinds.copyOf(next)
        atomTransforms = atomTransforms.copyOf(next * 8)
        atomColors = atomColors.copyOf(next)
    }

    fun addRect(x: Float, y: Float, w: Float, h: Float, radius: Float, argb: Int) {
        val i = rectCount
        ensureRectCap(i + 1)
        val o = i * 5
        rectCoords[o] = x
        rectCoords[o + 1] = y
        rectCoords[o + 2] = w
        rectCoords[o + 3] = h
        rectCoords[o + 4] = radius
        rectColors[i] = argb
        rectCount = i + 1
    }

    fun addRule(x1: Float, y1: Float, x2: Float, y2: Float, strokeW: Float, argb: Int) {
        val i = ruleCount
        ensureRuleCap(i + 1)
        val o = i * 5
        ruleCoords[o] = x1
        ruleCoords[o + 1] = y1
        ruleCoords[o + 2] = x2
        ruleCoords[o + 3] = y2
        ruleCoords[o + 4] = strokeW
        ruleColors[i] = argb
        ruleCount = i + 1
    }

    fun addGlyph(
        sourceKind: Int,
        glyphIdx: Int,
        cutPieceIdx: Int,
        clusterLetterCount: Int,
        x: Float,
        y: Float,
        scaleX: Float,
        scaleY: Float,
        alpha: Float,
        sclx: Float,
        role: Int,
        argb: Int,
        progress: Float,
    ) {
        val i = glyphCount
        ensureGlyphCap(i + 1)
        glyphSourceKinds[i] = sourceKind
        glyphIndices[i] = glyphIdx
        glyphCutPieces[i] = cutPieceIdx
        glyphClusterLetters[i] = clusterLetterCount
        val o = i * 5
        glyphTransforms[o] = x
        glyphTransforms[o + 1] = y
        glyphTransforms[o + 2] = scaleX
        glyphTransforms[o + 3] = scaleY
        glyphTransforms[o + 4] = alpha
        glyphSclxs[i] = sclx
        glyphRoles[i] = role
        glyphColors[i] = argb
        glyphProgress[i] = progress
        glyphCount = i + 1
    }

    fun addAtom(
        atomIdx: Int,
        isShared: Boolean,
        kind: Int,
        x: Float,
        y: Float,
        w: Float,
        h: Float,
        scaleX: Float,
        scaleY: Float,
        alpha: Float,
        progress: Float,
        argb: Int,
    ) {
        val i = atomCount
        ensureAtomCap(i + 1)
        atomIds[i] = atomIdx
        atomShared[i] = if (isShared) 1 else 0
        atomKinds[i] = kind
        val o = i * 8
        atomTransforms[o] = x
        atomTransforms[o + 1] = y
        atomTransforms[o + 2] = w
        atomTransforms[o + 3] = h
        atomTransforms[o + 4] = scaleX
        atomTransforms[o + 5] = scaleY
        atomTransforms[o + 6] = alpha
        atomTransforms[o + 7] = progress
        atomColors[i] = argb
        atomCount = i + 1
    }

    fun populateFromScene(scene: MidadLayoutEngine.RenderScene, primaryTable: MidadGlyphTable) {
        clear()
        width = scene.width
        height = scene.height
        backgroundArgb = parseHexArgb(scene.backgroundHex)
        inkArgb = parseHexArgb(scene.inkHex)

        val rects = scene.rects
        ensureRectCap(rects.size)
        for (i in rects.indices) {
            val r = rects[i]
            addRect(r.x, r.y, r.width, r.height, r.cornerRadius, parseHexArgb(r.colorHex))
        }

        val rules = scene.rules
        ensureRuleCap(rules.size)
        for (i in rules.indices) {
            val r = rules[i]
            addRule(r.x1, r.y1, r.x2, r.y2, r.strokeWidth, parseHexArgb(r.colorHex))
        }

        val glyphs = scene.glyphs
        ensureGlyphCap(glyphs.size)
        val hasLocal = primaryTable.atoms.isNotEmpty()
        val hasShared = primaryTable.sharedAtoms.isNotEmpty()

        for (i in glyphs.indices) {
            val gd = glyphs[i]
            val col = parseHexArgb(gd.colorHex)
            addGlyph(
                gd.sourceKind, gd.glyphIdx, gd.cutPieceIdx, gd.clusterLetterCount,
                gd.x, gd.y, gd.scaleX, gd.scale, gd.alpha, gd.sclx, gd.role, col, gd.progress,
            )
            if (gd.sourceKind != 0 || gd.alpha <= 0.005f || gd.cutPieceIdx >= 0 || (!hasLocal && !hasShared)) continue
            val g = primaryTable.glyphs.getOrNull(gd.glyphIdx) ?: continue
            val refs = g.atomRefs
            for (rIdx in refs.indices) {
                val ref = refs[rIdx]
                val atom = if (ref.isShared && hasShared) {
                    primaryTable.sharedAtoms.getOrNull(ref.atomIdx)
                } else {
                    primaryTable.atoms.getOrNull(ref.atomIdx)
                } ?: continue
                val ap = atom.path
                val aw = max(1e-3f, ap.maxX - ap.minX)
                val ah = max(1e-3f, ap.maxY - ap.minY)
                addAtom(
                    atomIdx = ref.atomIdx,
                    isShared = ref.isShared,
                    kind = atom.kind.code,
                    x = gd.x + ref.offsetX * gd.scaleX,
                    y = gd.y + ref.offsetY * gd.scale,
                    w = aw,
                    h = ah,
                    scaleX = gd.scaleX * ref.scaleX,
                    scaleY = gd.scale * ref.scaleY,
                    alpha = gd.alpha,
                    progress = gd.progress,
                    argb = col,
                )
            }
        }
    }

    companion object {
        fun parseHexArgb(hex: String): Int {
            val start = if (hex.isNotEmpty() && hex[0] == '#') 1 else 0
            val len = hex.length - start
            var acc = 0
            for (i in start until hex.length) {
                val ch = hex[i]
                val d = when (ch) {
                    in '0'..'9' -> ch - '0'
                    in 'a'..'f' -> 10 + (ch - 'a')
                    in 'A'..'F' -> 10 + (ch - 'A')
                    else -> 0
                }
                acc = (acc shl 4) or d
            }
            return if (len == 6) (0xFF shl 24) or acc else acc
        }
    }
}

/**
 * Pure Kotlin builder that packs ANY [MidadAtom] list (`MAG2` / `MAG3` / `master_atoms.midad`)
 * into Eric Lengyel horizontal/vertical quadratic curve bands ([MidadSlugBuffer]) on device.
 */
object MidadSlugBuilder {

    fun buildFromAtoms(atoms: List<MidadAtom>, hBands: Int = 8, vBands: Int = 8): MidadSlugBuffer {
        val descList = ArrayList<MidadSlugAtomDesc>(atoms.size)
        var curvesCap = max(256, atoms.size * 12)
        var curveFloats = FloatArray(curvesCap * 6)
        var curveCount = 0

        val bandsCap = max(16, atoms.size * (hBands + vBands))
        val bandStarts = IntArray(bandsCap)
        val bandCounts = IntArray(bandsCap)
        var refsCap = max(512, atoms.size * 24)
        var refs = IntArray(refsCap)
        var refCount = 0

        var scratch = IntArray(128)
        var bandIdx = 0

        for (ai in atoms.indices) {
            val ap = atoms[ai].path
            val w = max(1e-3f, ap.maxX - ap.minX)
            val h = max(1e-3f, ap.maxY - ap.minY)

            val firstCurve = curveCount
            val ops = ap.ops
            val coords = ap.coords
            var cp = 0
            var sx = 0f
            var sy = 0f
            var px = 0f
            var py = 0f

            fun emitQuad(x0: Float, y0: Float, x1: Float, y1: Float, x2: Float, y2: Float) {
                if (curveCount >= curvesCap) {
                    curvesCap *= 2
                    curveFloats = curveFloats.copyOf(curvesCap * 6)
                }
                val o = curveCount * 6
                curveFloats[o] = x0
                curveFloats[o + 1] = y0
                curveFloats[o + 2] = x1
                curveFloats[o + 3] = y1
                curveFloats[o + 4] = x2
                curveFloats[o + 5] = y2
                curveCount++
            }

            for (oi in ops.indices) {
                when (ops[oi].toInt()) {
                    0 -> { // M
                        px = coords[cp]
                        py = coords[cp + 1]
                        sx = px
                        sy = py
                        cp += 2
                    }
                    1 -> { // L -> exact collinear quadratic
                        val x2 = coords[cp]
                        val y2 = coords[cp + 1]
                        cp += 2
                        if (x2 != px || y2 != py) {
                            emitQuad(px, py, 0.5f * (px + x2), 0.5f * (py + y2), x2, y2)
                            px = x2
                            py = y2
                        }
                    }
                    2 -> { // Q
                        val x1 = coords[cp]
                        val y1 = coords[cp + 1]
                        val x2 = coords[cp + 2]
                        val y2 = coords[cp + 3]
                        cp += 4
                        emitQuad(px, py, x1, y1, x2, y2)
                        px = x2
                        py = y2
                    }
                    3 -> { // C -> midpoint quadratic approximation
                        val x1 = coords[cp]
                        val y1 = coords[cp + 1]
                        val x2 = coords[cp + 2]
                        val y2 = coords[cp + 3]
                        val x3 = coords[cp + 4]
                        val y3 = coords[cp + 5]
                        cp += 6
                        emitQuad(px, py, 0.5f * (x1 + x2), 0.5f * (y1 + y2), x3, y3)
                        px = x3
                        py = y3
                    }
                    4 -> { // Z
                        if (px != sx || py != sy) {
                            emitQuad(px, py, 0.5f * (px + sx), 0.5f * (py + sy), sx, sy)
                            px = sx
                            py = sy
                        }
                    }
                }
            }

            val endCurve = curveCount
            val hStart = bandIdx
            val invH = hBands / h
            for (b in 0 until hBands) {
                val yLo = (b / invH) - 1e-3f
                val yHi = ((b + 1) / invH) + 1e-3f
                var cnt = 0
                for (ci in firstCurve until endCurve) {
                    val o = ci * 6
                    val cMinY = min(curveFloats[o + 1], min(curveFloats[o + 3], curveFloats[o + 5]))
                    val cMaxY = max(curveFloats[o + 1], max(curveFloats[o + 3], curveFloats[o + 5]))
                    if (cMaxY >= yLo && cMinY <= yHi && (cMaxY - cMinY) > 1e-5f) {
                        if (cnt >= scratch.size) scratch = scratch.copyOf(scratch.size * 2)
                        scratch[cnt++] = ci
                    }
                }
                // Sort descending by max X so early shader break triggers accurately
                sortCurvesDesc(scratch, cnt, curveFloats, xAxis = true)
                bandStarts[bandIdx] = refCount
                bandCounts[bandIdx] = cnt
                if (refCount + cnt > refsCap) {
                    refsCap = max(refsCap * 2, refCount + cnt)
                    refs = refs.copyOf(refsCap)
                }
                scratch.copyInto(refs, refCount, 0, cnt)
                refCount += cnt
                bandIdx++
            }

            val vStart = bandIdx
            val invV = vBands / w
            for (b in 0 until vBands) {
                val xLo = (b / invV) - 1e-3f
                val xHi = ((b + 1) / invV) + 1e-3f
                var cnt = 0
                for (ci in firstCurve until endCurve) {
                    val o = ci * 6
                    val cMinX = min(curveFloats[o], min(curveFloats[o + 2], curveFloats[o + 4]))
                    val cMaxX = max(curveFloats[o], max(curveFloats[o + 2], curveFloats[o + 4]))
                    if (cMaxX >= xLo && cMinX <= xHi && (cMaxX - cMinX) > 1e-5f) {
                        if (cnt >= scratch.size) scratch = scratch.copyOf(scratch.size * 2)
                        scratch[cnt++] = ci
                    }
                }
                sortCurvesDesc(scratch, cnt, curveFloats, xAxis = false)
                bandStarts[bandIdx] = refCount
                bandCounts[bandIdx] = cnt
                if (refCount + cnt > refsCap) {
                    refsCap = max(refsCap * 2, refCount + cnt)
                    refs = refs.copyOf(refsCap)
                }
                scratch.copyInto(refs, refCount, 0, cnt)
                refCount += cnt
                bandIdx++
            }

            descList.add(MidadSlugAtomDesc(w, h, hBands, vBands, hStart, vStart))
        }

        return MidadSlugBuffer(
            atoms = descList,
            bandRefStarts = bandStarts.copyOf(bandIdx),
            bandRefCounts = bandCounts.copyOf(bandIdx),
            curveFloats = curveFloats.copyOf(curveCount * 6),
            bandRefs = refs.copyOf(refCount),
        )
    }

    /**
     * Build a compact GPU Slug buffer containing only the unique atoms referenced by [table]'s glyphs,
     * paired with a map from sparse `(atomIdx)` to dense `0..K-1` Slug atom indices.
     */
    fun buildCompactForTable(table: MidadGlyphTable): Pair<MidadSlugBuffer, HashMap<Int, Int>> {
        val denseAtoms = ArrayList<MidadAtom>(512)
        val remap = HashMap<Int, Int>(512)
        for (g in table.glyphs) {
            for (ref in g.atomRefs) {
                if (remap.containsKey(ref.atomIdx)) continue
                val atom = table.resolveAtom(ref.atomIdx, ref.isShared) ?: continue
                remap[ref.atomIdx] = denseAtoms.size
                denseAtoms.add(atom)
            }
        }
        return buildFromAtoms(denseAtoms) to remap
    }

    private fun sortCurvesDesc(indices: IntArray, count: Int, curveFloats: FloatArray, xAxis: Boolean) {
        val off = if (xAxis) 0 else 1
        for (i in 1 until count) {
            val key = indices[i]
            val ko = key * 6 + off
            val keyMax = max(curveFloats[ko], max(curveFloats[ko + 2], curveFloats[ko + 4]))
            var j = i - 1
            while (j >= 0) {
                val jo = indices[j] * 6 + off
                val jMax = max(curveFloats[jo], max(curveFloats[jo + 2], curveFloats[jo + 4]))
                if (jMax >= keyMax) break
                indices[j + 1] = indices[j]
                j--
            }
            indices[j + 1] = key
        }
    }
}
