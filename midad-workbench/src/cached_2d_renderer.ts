/**
 * Cached OffscreenCanvas Static-Layer Renderer:
 * Composites background rules + unhighlighted ink glyphs once into an `OffscreenCanvas`
 * keyed by structural scene signature, reducing 120fps karaoke/pan repaints to 1 `drawImage()` + dynamic overlay!
 */

export interface ScenePathResolver {
  (sourceKind: number, glyphIdx: number, cutPieceIdx: number, clusterLetters: number): Path2D;
}

/**
 * Direct zero-string path builder from numeric MIDAD path ops/coords (`0=M, 1=L, 2=Q, 3=C, 4=Z`).
 */
export function buildPath2DFromOpsCoords(ops: Int8Array, coords: Float32Array): Path2D {
  const p = new Path2D();
  let c = 0;
  for (let i = 0; i < ops.length; i++) {
    switch (ops[i]) {
      case 0:
        p.moveTo(coords[c], coords[c + 1]);
        c += 2;
        break;
      case 1:
        p.lineTo(coords[c], coords[c + 1]);
        c += 2;
        break;
      case 2:
        p.quadraticCurveTo(coords[c], coords[c + 1], coords[c + 2], coords[c + 3]);
        c += 4;
        break;
      case 3:
        p.bezierCurveTo(coords[c], coords[c + 1], coords[c + 2], coords[c + 3], coords[c + 4], coords[c + 5]);
        c += 6;
        break;
      case 4:
        p.closePath();
        break;
    }
  }
  return p;
}

export class Cached2DRenderer {
  private staticLayer: OffscreenCanvas | null = null;
  private lastStaticKey = "";

  paintScene(
    canvas: HTMLCanvasElement,
    scene: any,
    primaryKey: string,
    getPath: ScenePathResolver,
    staticKey: string,
    parchmentGrain = false
  ): { cacheHit: boolean } {
    const dpr = window.devicePixelRatio || 1;
    const w = Math.ceil(scene.width);
    const h = Math.ceil(scene.height);
    canvas.style.width = `${w}px`;
    canvas.style.height = `${h}px`;
    canvas.width = Math.ceil(w * dpr);
    canvas.height = Math.ceil(h * dpr);

    let cacheHit = true;
    if (!this.staticLayer || this.lastStaticKey !== staticKey || this.staticLayer.width !== canvas.width || this.staticLayer.height !== canvas.height) {
      cacheHit = false;
      this.lastStaticKey = staticKey;
      this.staticLayer = new OffscreenCanvas(canvas.width, canvas.height);
      const sctx = this.staticLayer.getContext("2d")!;
      sctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      sctx.fillStyle = scene.backgroundHex;
      sctx.fillRect(0, 0, w, h);

      if (parchmentGrain) {
        sctx.fillStyle = "rgba(120, 95, 50, 0.03)";
        for (let gy = 0; gy < h; gy += 6) {
          for (let gx = (gy % 12 === 0 ? 0 : 3); gx < w; gx += 12) {
            sctx.fillRect(gx, gy, 1.5, 1.5);
          }
        }
      }

      // Rules (IndoPak lines, QVO2 frames, book spine)
      const rCoords = scene.ruleCoords;
      const rCols = scene.ruleColors;
      for (let i = 0; i < scene.ruleCount; i++) {
        const o = i * 5;
        sctx.strokeStyle = rCols[i];
        sctx.lineWidth = rCoords[o + 4];
        sctx.beginPath();
        sctx.moveTo(rCoords[o], rCoords[o + 1]);
        sctx.lineTo(rCoords[o + 2], rCoords[o + 3]);
        sctx.stroke();
      }

      // Vector glyphs (primary glyphs + cut pieces + QVO2 chrome)
      const kinds = scene.glyphSourceKinds;
      const indices = scene.glyphIndices;
      const cuts = scene.glyphCutPieces;
      const clusters = scene.glyphClusterLetters;
      const xforms = scene.glyphTransforms;
      const scaleXs = scene.glyphScaleXs ?? null;
      const colors = scene.glyphColors;

      for (let i = 0; i < scene.glyphCount; i++) {
        const o = i * 4;
        const alpha = xforms[o + 3];
        if (alpha <= 0.005) continue;
        const p2d = getPath(kinds[i], indices[i], cuts[i], clusters[i]);
        const sy = xforms[o + 2];
        const sx = scaleXs ? scaleXs[i] : sy;
        sctx.save();
        sctx.translate(xforms[o], xforms[o + 1]);
        sctx.scale(sx, sy);
        sctx.globalAlpha = alpha;
        sctx.fillStyle = colors[i];
        sctx.fill(p2d);
        sctx.restore();
      }
    }

    const ctx = canvas.getContext("2d")!;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    // Blit cached glyph raster surface
    ctx.drawImage(this.staticLayer, 0, 0);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Draw dynamic highlights / karaoke bars / masks on top cleanly
    const rectCoords = scene.rectCoords;
    const rectColors = scene.rectColors;
    for (let i = 0; i < scene.rectCount; i++) {
      const o = i * 5;
      ctx.fillStyle = rectColors[i];
      const rx = rectCoords[o];
      const ry = rectCoords[o + 1];
      const rw = rectCoords[o + 2];
      const rh = rectCoords[o + 3];
      const rr = Math.min(rectCoords[o + 4], rw * 0.5, rh * 0.5);
      ctx.beginPath();
      ctx.roundRect(rx, ry, rw, rh, rr);
      ctx.fill();
    }

    return { cacheHit };
  }
}
