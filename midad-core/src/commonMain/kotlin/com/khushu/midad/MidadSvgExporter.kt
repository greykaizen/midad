package com.khushu.midad

import kotlin.math.round

/**
 * Pure Kotlin SVG exporter for [MidadLayoutEngine.RenderScene].
 * Produces self-contained, sharp vector SVGs for share cards, golden checks, and workbench downloads.
 */
object MidadSvgExporter {

    fun pathToSvgD(path: MidadPathData): String {
        if (path.ops.isEmpty()) return ""
        val sb = StringBuilder(path.ops.size * 14)
        var ci = 0
        for (opByte in path.ops) {
            when (opByte.toInt()) {
                0 -> {
                    appendNum(sb, "M", path.coords[ci++], path.coords[ci++])
                }
                1 -> {
                    appendNum(sb, "L", path.coords[ci++], path.coords[ci++])
                }
                2 -> {
                    sb.append('Q')
                    appendCoord(sb, path.coords[ci++]); sb.append(',')
                    appendCoord(sb, path.coords[ci++]); sb.append(' ')
                    appendCoord(sb, path.coords[ci++]); sb.append(',')
                    appendCoord(sb, path.coords[ci++])
                }
                3 -> {
                    sb.append('C')
                    appendCoord(sb, path.coords[ci++]); sb.append(',')
                    appendCoord(sb, path.coords[ci++]); sb.append(' ')
                    appendCoord(sb, path.coords[ci++]); sb.append(',')
                    appendCoord(sb, path.coords[ci++]); sb.append(' ')
                    appendCoord(sb, path.coords[ci++]); sb.append(',')
                    appendCoord(sb, path.coords[ci++])
                }
                else -> sb.append('Z')
            }
        }
        return sb.toString()
    }

    fun exportSvg(
        scene: MidadLayoutEngine.RenderScene,
        primaryGlyphs: MidadGlyphTable,
        ornaments: MidadGlyphTable? = null,
        chromePack: MidadChromePack? = null,
    ): String {
        val sb = StringBuilder(32_768)
        val wStr = fmt(scene.width)
        val hStr = fmt(scene.height)
        val bg = normalizeColorHex(scene.backgroundHex)
        sb.append("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 ")
            .append(wStr).append(' ').append(hStr)
            .append("\" width=\"").append(wStr).append("\" height=\"").append(hStr).append("\">\n")
        sb.append("  <rect width=\"").append(wStr).append("\" height=\"").append(hStr)
            .append("\" fill=\"").append(bg.first).append("\"")
        if (bg.second < 0.999f) sb.append(" fill-opacity=\"").append(fmt(bg.second)).append("\"")
        sb.append("/>\n")

        for (r in scene.rules) {
            val col = normalizeColorHex(r.colorHex)
            sb.append("  <line x1=\"").append(fmt(r.x1)).append("\" y1=\"").append(fmt(r.y1))
                .append("\" x2=\"").append(fmt(r.x2)).append("\" y2=\"").append(fmt(r.y2))
                .append("\" stroke=\"").append(col.first).append("\" stroke-width=\"").append(fmt(r.strokeWidth)).append("\"")
            if (col.second < 0.999f) sb.append(" stroke-opacity=\"").append(fmt(col.second)).append("\"")
            sb.append("/>\n")
        }

        for (rect in scene.rects) {
            val col = normalizeColorHex(rect.colorHex)
            sb.append("  <rect x=\"").append(fmt(rect.x)).append("\" y=\"").append(fmt(rect.y))
                .append("\" width=\"").append(fmt(rect.width)).append("\" height=\"").append(fmt(rect.height))
                .append("\" rx=\"").append(fmt(rect.cornerRadius))
                .append("\" fill=\"").append(col.first).append("\"")
            if (col.second < 0.999f) sb.append(" fill-opacity=\"").append(fmt(col.second)).append("\"")
            sb.append("/>\n")
        }

        val primaryCache = HashMap<Int, String>()
        val ornamentCache = HashMap<Int, String>()
        val chromeCache = HashMap<Int, String>()
        val cutCache = HashMap<Long, String>()

        for (gd in scene.glyphs) {
            if (gd.alpha <= 0.005f) continue
            val d = if (gd.sourceKind == 2 && chromePack != null) {
                chromeCache.getOrPut(gd.glyphIdx) {
                    val item = chromePack.items.getOrNull(gd.glyphIdx)
                    if (item != null) pathToSvgD(item.path) else ""
                }
            } else if (gd.sourceKind == 1 && ornaments != null) {
                ornamentCache.getOrPut(gd.glyphIdx) { pathToSvgD(ornaments.glyphs[gd.glyphIdx].path) }
            } else if (gd.cutPieceIdx >= 0) {
                val ck = (MidadGlyphTable.cutKey(gd.glyphIdx, gd.clusterLetterCount) shl 8) or gd.cutPieceIdx.toLong()
                cutCache.getOrPut(ck) {
                    val pieces = primaryGlyphs.cutPieces(gd.glyphIdx, gd.clusterLetterCount)
                    val p = pieces?.getOrNull(gd.cutPieceIdx) ?: primaryGlyphs.glyphs[gd.glyphIdx].path
                    pathToSvgD(p)
                }
            } else {
                primaryCache.getOrPut(gd.glyphIdx) {
                    val g = primaryGlyphs.glyphs[gd.glyphIdx]
                    pathToSvgD(g.interpolatePath(gd.sclx))
                }
            }
            if (d.isEmpty()) continue
            val col = normalizeColorHex(gd.colorHex)
            val totalAlpha = col.second * gd.alpha
            sb.append("  <path transform=\"translate(").append(fmt(gd.x)).append(',')
                .append(fmt(gd.y)).append(") scale(").append(fmt4(gd.scaleX)).append(',').append(fmt4(gd.scale))
                .append(")\" fill=\"").append(col.first).append("\"")
            if (totalAlpha < 0.999f) sb.append(" fill-opacity=\"").append(fmt(totalAlpha)).append("\"")
            sb.append(" d=\"").append(d).append("\"/>\n")
        }

        sb.append("</svg>\n")
        return sb.toString()
    }

    /** Export a framed calligraphic Ayah citation card SVG for social/study sharing. */
    fun exportQuoteCardSvg(
        scene: MidadLayoutEngine.RenderScene,
        primaryGlyphs: MidadGlyphTable,
        surahName: String,
        ayahRangeLabel: String,
        ornaments: MidadGlyphTable? = null,
        chromePack: MidadChromePack? = null,
    ): String {
        val footerH = 44f
        val pad = 16f
        val innerSvg = exportSvg(scene, primaryGlyphs, ornaments, chromePack)
            .substringAfter('\n')
            .substringBeforeLast("</svg>")
        val cardW = fmt(scene.width + pad * 2f)
        val cardH = fmt(scene.height + pad * 2f + footerH)
        val bg = normalizeColorHex(scene.backgroundHex).first
        val ink = normalizeColorHex(scene.inkHex).first
        return buildString(innerSvg.length + 1024) {
            append("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 $cardW $cardH\" width=\"$cardW\" height=\"$cardH\">\n")
            append("  <rect width=\"$cardW\" height=\"$cardH\" rx=\"16\" fill=\"$bg\"/>\n")
            append("  <rect x=\"8\" y=\"8\" width=\"${fmt(scene.width + pad * 2f - 16f)}\" height=\"${fmt(scene.height + pad * 2f + footerH - 16f)}\" rx=\"12\" fill=\"none\" stroke=\"$ink\" stroke-opacity=\"0.22\" stroke-width=\"1.2\"/>\n")
            append("  <g transform=\"translate(${fmt(pad)},${fmt(pad)})\">\n")
            append(innerSvg)
            append("  </g>\n")
            append("  <text x=\"${fmt((scene.width + pad * 2f) * 0.5f)}\" y=\"${fmt(scene.height + pad + footerH * 0.65f)}\" text-anchor=\"middle\" font-family=\"Georgia, serif\" font-size=\"14\" fill=\"$ink\" fill-opacity=\"0.78\">$surahName • $ayahRangeLabel</text>\n")
            append("</svg>\n")
        }
    }

    /** Converts `#AARRGGBB` or `#RRGGBB` into (`#RRGGBB`, alpha 0..1). */
    fun normalizeColorHex(hex: String): Pair<String, Float> {
        val clean = hex.removePrefix("#")
        return if (clean.length == 8) {
            val a = clean.substring(0, 2).toIntOrNull(16) ?: 255
            "#${clean.substring(2)}" to (a / 255f)
        } else {
            "#${clean}" to 1f
        }
    }

    private fun appendNum(sb: StringBuilder, op: String, x: Float, y: Float) {
        sb.append(op)
        appendCoord(sb, x)
        sb.append(',')
        appendCoord(sb, y)
    }

    private fun appendCoord(sb: StringBuilder, v: Float) {
        val r = round(v * 100f) / 100f
        if (r == r.toInt().toFloat()) {
            sb.append(r.toInt())
        } else {
            sb.append(r)
        }
    }

    private fun fmt(v: Float): String {
        val r = round(v * 100f) / 100f
        return if (r == r.toInt().toFloat()) r.toInt().toString() else r.toString()
    }

    private fun fmt4(v: Float): String {
        val r = round(v * 10000f) / 10000f
        return r.toString()
    }
}
