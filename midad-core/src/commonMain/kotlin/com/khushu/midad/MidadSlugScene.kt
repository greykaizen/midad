package com.khushu.midad

/**
 * Expands a laid-out [MidadLayoutEngine.RenderScene] + [MidadGlyphTable] (`MAG2` atoms)
 * into atom-granular GPU instances for Eric Lengyel's WebGL2 *Slug* Bezier shader
 * (`MidadSlugRenderer`) or the cached `OffscreenCanvas` compositor (`Cached2DRenderer`).
 */
object MidadSlugScene {

    data class AtomDrawInstance(
        val atomIdx: Int,
        val atomKind: Int,
        val x: Float,
        val y: Float,
        val width: Float,
        val height: Float,
        val scaleX: Float,
        val scaleY: Float,
        val colorHex: String,
        val alpha: Float,
        val progress: Float,
    )

    fun expandToAtomInstances(
        scene: MidadLayoutEngine.RenderScene,
        primaryTable: MidadGlyphTable,
    ): List<AtomDrawInstance> {
        if (primaryTable.atoms.isEmpty() && primaryTable.sharedAtoms.isEmpty()) return emptyList()
        val out = ArrayList<AtomDrawInstance>(scene.glyphs.size * 2)
        for (gd in scene.glyphs) {
            if (gd.sourceKind != 0 || gd.alpha <= 0.005f || gd.cutPieceIdx >= 0) continue
            val glyph = primaryTable.glyphs.getOrNull(gd.glyphIdx) ?: continue
            if (glyph.atomRefs.isEmpty()) continue
            for (ref in glyph.atomRefs) {
                val atom = primaryTable.resolveAtom(ref.atomIdx, ref.isShared) ?: continue
                val aw = (atom.path.maxX - atom.path.minX).coerceAtLeast(1e-3f)
                val ah = (atom.path.maxY - atom.path.minY).coerceAtLeast(1e-3f)
                out.add(
                    AtomDrawInstance(
                        atomIdx = ref.atomIdx,
                        atomKind = atom.kind.code,
                        x = gd.x + ref.offsetX * gd.scaleX,
                        y = gd.y + ref.offsetY * gd.scale,
                        width = aw,
                        height = ah,
                        scaleX = gd.scaleX * ref.scaleX,
                        scaleY = gd.scale * ref.scaleY,
                        colorHex = gd.colorHex,
                        alpha = gd.alpha,
                        progress = gd.progress,
                    )
                )
            }
        }
        return out
    }
}
