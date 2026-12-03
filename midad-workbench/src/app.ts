import { decompress as fzstdDecompress } from "fzstd";
import { MidadJsBridge } from "/midad-js/midad-midad-core.mjs";
import { Cached2DRenderer, buildPath2DFromOpsCoords } from "./cached_2d_renderer";
import { WebGL2SlugRenderer } from "./slug_renderer";

const bridge = MidadJsBridge.getInstance();
bridge.registerZstdDecoder((bytes: Int8Array) => {
  const u8 = new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const out = fzstdDecompress(u8);
  return new Int8Array(out.buffer, out.byteOffset, out.byteLength);
});

interface CatalogMeta {
  ayah: Array<{ fontId: string; displayName: string; tradition: string; scriptCode: string; supportsTajweed: boolean; sharedGlyphsMushaf?: string; pagedGlyphs?: boolean }>;
  mushaf: Array<{
    editionId: string;
    mushafCode: string;
    fontId: string;
    displayName: string;
    tradition: string;
    scriptCode: string;
    ruledLines: boolean;
    supportsTajweed: boolean;
    wordRefMode?: boolean;
    pagedGlyphs?: boolean;
    chunkMode?: string;
    pageCount: number;
  }>;
  ornaments: {
    bismillahGlyphIdx: number | null;
    titleFrameGlyphIdx: number | null;
    surahPrefixGlyphIdx: number | null;
    surahGlyphs: Record<string, number>;
  } | null;
  study?: { timings: Array<{ reciter: string; displayName: string }> } | null;
  qvpSamples: string[];
}

const TAJWEED_LEGEND = [
  { name: "Ghunnah", color: "#00A360" },
  { name: "Qalqalah", color: "#2563EB" },
  { name: "Iqlab", color: "#EA580C" },
  { name: "Idgham (w/ Gh)", color: "#DB2777" },
  { name: "Idgham (no Gh)", color: "#DC2626" },
  { name: "Ikhfa", color: "#CA8A04" },
  { name: "Madd 2–5", color: "#0D9488" },
  { name: "Madd Lazim", color: "#9333EA" },
  { name: "Laam Shamsiyah", color: "#6B7280" },
  { name: "Silent / Wasl", color: "#9CA3AF" },
];

const binCache = new Map<string, Int8Array>();
const magCache = new Map<string, any>();
const mst2Cache = new Map<string, any>();
const juzCache = new Map<string, any>();
const marCache = new Map<string, any>();
const masCache = new Map<string, any>();
const pageCache = new Map<string, any>();
const slgCache = new Map<string, any>();
const matCache = new Map<string, any>();
const path2dCache = new Map<string, Path2D>();
const sharedArena = bridge.createArena();

let catalog: CatalogMeta;
let ornamentsHandle: any = null;
let ornamentsTableHandle: any = null;
let chromeHandle: any = null;
let studyHandle: any = null;
let waqfGlossary: Record<number, { symbol: string; name: string; rule: string }> = {};

const cached2D = new Cached2DRenderer();
let slugRenderer: WebGL2SlugRenderer | null = null;

type SurfaceMode = "mushaf" | "ayah" | "qvp";
type BackendMode = "cached2d" | "slug" | "canvas2d";

const state = {
  surface: "mushaf" as SurfaceMode,
  backend: "cached2d" as BackendMode,
  edition: "dk_madina_v2",
  fontId: "uthmani_hafs",
  page: 1,
  surah: 1,
  startAyah: 1,
  endAyah: 7,
  layoutMode: "FITTED",
  theme: "paper",
  viewportWidth: 540,
  scale: 1.05,
  stemWeight: 0.0,
  harakatOpacity: 1.0,
  tajweed: true,
  accessibleTajweed: false,
  twoToneHarakat: false,
  knuthPlassDp: true,
  ruledLines: false,
  mutashabihat: false,
  loupeEnabled: false,
  hifzMask: "NONE",
  hifzPacerCutoff: -1,
  compareRiwayah: "",
  reciter: "al_afasy",
  activeAudioMs: -1,
  activeRootStr: "",
  activeWord: { surah: 0, ayah: 0, wordPos: 0 },
  revealedWordKeys: new Set<number>(),
  audioPlaying: false,
  audioRafId: 0,
  audioOriginPerf: 0,
  audioStartMs: 0,
  audioEndMs: 0,
};

let lastScene: any = null;
let lastPrimaryTableKey = "";
let lastPrimaryTable: any = null;

async function fetchBytes(url: string): Promise<Int8Array> {
  const cached = binCache.get(url);
  if (cached) return cached;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} fetching ${url}`);
  const ab = await res.arrayBuffer();
  const arr = new Int8Array(ab);
  binCache.set(url, arr);
  return arr;
}

async function getMag(key: string, url: string, masterTable: any = null) {
  let h = magCache.get(key);
  if (!h) {
    h = bridge.decodeMag3(await fetchBytes(url), masterTable);
    magCache.set(key, h);
  }
  return h;
}

async function getMst2(scriptCode: string) {
  if (!scriptCode) return null;
  let h = mst2Cache.get(scriptCode);
  if (h !== undefined) return h;
  try {
    const bytes = await fetchBytes(`/packs/scripts/${scriptCode}.mst2`);
    bridge.registerScriptTableBytes(scriptCode, bytes);
    h = bridge.decodeMst2(bytes);
  } catch {
    h = null;
  }
  mst2Cache.set(scriptCode, h);
  return h;
}

async function getMar(key: string, url: string, scriptCode = "") {
  let h = marCache.get(key);
  if (!h) {
    const mst2 = scriptCode ? await getMst2(scriptCode) : null;
    h = bridge.decodeMar3(await fetchBytes(url), mst2);
    marCache.set(key, h);
  }
  return h;
}

async function getJuzArchive(editionId: string, juzNo: number) {
  const key = `${editionId}:juz${juzNo}`;
  let h = juzCache.get(key);
  if (!h) {
    const pad = String(juzNo).padStart(2, "0");
    h = bridge.decodeMjuz(await fetchBytes(`/packs/mushaf/${editionId}/juz/juz${pad}.mjuz`));
    if (juzCache.size >= 6) {
      const oldest = juzCache.keys().next().value;
      if (oldest) juzCache.delete(oldest);
    }
    juzCache.set(key, h);
  }
  return h;
}

async function loadJuz30PageBundle(editionId: string, page: number, runsHandle: any) {
  const masterKey = `mushaf:${editionId}:master`;
  const masterTable = await getMag(masterKey, `/packs/mushaf/${editionId}/master_atoms.midad`, null);
  const est = Math.max(1, Math.min(30, 1 + Math.floor((page - 1) / 20)));
  const candidates = [est, est - 1, est + 1, est + 2, est - 2].filter((j) => j >= 1 && j <= 30);
  let archive: any = null;
  for (const j of candidates) {
    try {
      const cand = await getJuzArchive(editionId, j);
      if (cand.hasPage(page)) {
        archive = cand;
        break;
      }
    } catch {}
  }
  if (!archive) {
    for (let j = 1; j <= 30; j++) {
      const cand = await getJuzArchive(editionId, j);
      if (cand.hasPage(page)) {
        archive = cand;
        break;
      }
    }
  }
  if (!archive) throw new Error(`Page ${page} not found in any MJUZ chunk for ${editionId}`);
  const pageHandle = archive.decodePageMap(page, runsHandle);
  const pageMag = archive.decodePageMag(page, masterTable);
  return { pageHandle, pageMag, masterTable, masterKey };
}

async function getMas(url: string) {
  let h = masCache.get(url);
  if (!h) {
    try {
      h = bridge.decodeMas1(await fetchBytes(url));
    } catch {
      h = null;
    }
    masCache.set(url, h);
  }
  return h;
}

async function getPage(editionId: string, page: number, runsHandle: any) {
  const key = `${editionId}:${page}:${Boolean(runsHandle)}`;
  let h = pageCache.get(key);
  if (!h) {
    const pad = String(page).padStart(3, "0");
    const bytes = await fetchBytes(`/packs/mushaf/${editionId}/pages/p${pad}.mpage`);
    h = runsHandle ? bridge.decodeMap2(bytes, runsHandle) : bridge.decodeMap1(bytes);
    pageCache.set(key, h);
  }
  return h;
}

async function getSlg1(packRelDir: string): Promise<any | null> {
  let h = slgCache.get(packRelDir);
  if (!h) {
    try {
      const bytes = await fetchBytes(`/api/slg1?dir=${encodeURIComponent(packRelDir)}`);
      h = bridge.decodeSlg1(bytes);
    } catch {
      h = null;
    }
    slgCache.set(packRelDir, h);
  }
  return h;
}

async function getTimings(reciter: string) {
  if (!reciter) return null;
  let h = matCache.get(reciter);
  if (!h) {
    try {
      h = bridge.decodeMat1(await fetchBytes(`/packs/study/timings/${reciter}.mat1`));
    } catch {
      h = null;
    }
    matCache.set(reciter, h);
  }
  return h;
}

function getPath2D(primaryKey: string, primaryTable: any, sourceKind: number, glyphIdx: number, cutPieceIdx: number, clusterLetters: number): Path2D {
  const tKey = sourceKind === 2 ? "chrome" : sourceKind === 1 ? "ornaments" : primaryKey;
  const k = `${tKey}:${glyphIdx}:${cutPieceIdx}:${clusterLetters}`;
  let p2d = path2dCache.get(k);
  if (!p2d) {
    if (sourceKind === 2 && chromeHandle) {
      p2d = buildPath2DFromOpsCoords(chromeHandle.itemOps(glyphIdx), chromeHandle.itemCoords(glyphIdx));
    } else {
      const tHandle = sourceKind === 1 && ornamentsTableHandle ? ornamentsTableHandle : primaryTable;
      const ops = cutPieceIdx >= 0
        ? tHandle.cutPieceOps(glyphIdx, clusterLetters, cutPieceIdx)
        : tHandle.glyphOps(glyphIdx);
      const coords = cutPieceIdx >= 0
        ? tHandle.cutPieceCoords(glyphIdx, clusterLetters, cutPieceIdx)
        : tHandle.glyphCoords(glyphIdx);
      p2d = buildPath2DFromOpsCoords(ops, coords);
    }
    path2dCache.set(k, p2d);
  }
  return p2d;
}

function paintCanvasDirect(scene: any, primaryKey: string, primaryTable: any, skipAtomGlyphs = false) {
  const canvas = document.getElementById("midadCanvas") as HTMLCanvasElement;
  const dpr = window.devicePixelRatio || 1;
  const w = Math.ceil(scene.width);
  const h = Math.ceil(scene.height);
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
  canvas.width = Math.ceil(w * dpr);
  canvas.height = Math.ceil(h * dpr);

  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = scene.backgroundHex;
  ctx.fillRect(0, 0, w, h);

  if (state.loupeEnabled) {
    ctx.fillStyle = "rgba(120, 95, 50, 0.035)";
    for (let gy = 0; gy < h; gy += 6) {
      for (let gx = (gy % 12 === 0 ? 0 : 3); gx < w; gx += 12) ctx.fillRect(gx, gy, 1.5, 1.5);
    }
  }

  const rCoords = scene.ruleCoords;
  const rCols = scene.ruleColors;
  for (let i = 0; i < scene.ruleCount; i++) {
    const o = i * 5;
    ctx.strokeStyle = rCols[i];
    ctx.lineWidth = rCoords[o + 4];
    ctx.beginPath();
    ctx.moveTo(rCoords[o], rCoords[o + 1]);
    ctx.lineTo(rCoords[o + 2], rCoords[o + 3]);
    ctx.stroke();
  }

  const rectCoords = scene.rectCoords;
  const rectColors = scene.rectColors;
  for (let i = 0; i < scene.rectCount; i++) {
    const o = i * 5;
    ctx.fillStyle = rectColors[i];
    const rw = rectCoords[o + 2];
    const rh = rectCoords[o + 3];
    ctx.beginPath();
    ctx.roundRect(rectCoords[o], rectCoords[o + 1], rw, rh, Math.min(rectCoords[o + 4], rw * 0.5, rh * 0.5));
    ctx.fill();
  }

  const kinds = scene.glyphSourceKinds;
  const indices = scene.glyphIndices;
  const cuts = scene.glyphCutPieces;
  const clusters = scene.glyphClusterLetters;
  const xforms = scene.glyphTransforms;
  const scaleXs = scene.glyphScaleXs ?? null;
  const colors = scene.glyphColors;

  for (let i = 0; i < scene.glyphCount; i++) {
    if (skipAtomGlyphs && kinds[i] === 0 && cuts[i] < 0) continue;
    const o = i * 4;
    const alpha = xforms[o + 3];
    if (alpha <= 0.005) continue;
    const path = getPath2D(primaryKey, primaryTable, kinds[i], indices[i], cuts[i], clusters[i]);
    const sy = xforms[o + 2];
    const sx = scaleXs ? scaleXs[i] : sy;
    ctx.save();
    ctx.translate(xforms[o], xforms[o + 1]);
    ctx.scale(sx, sy);
    ctx.globalAlpha = alpha;
    ctx.fillStyle = colors[i];
    ctx.fill(path);
    ctx.restore();
  }
}

async function paintQvpSvg(svgText: string, width: number, height: number) {
  const canvas = document.getElementById("midadCanvas") as HTMLCanvasElement;
  const dpr = window.devicePixelRatio || 1;
  canvas.style.width = `${Math.ceil(width)}px`;
  canvas.style.height = `${Math.ceil(height)}px`;
  canvas.width = Math.ceil(width * dpr);
  canvas.height = Math.ceil(height * dpr);
  const blob = new Blob([svgText], { type: "image/svg+xml" });
  const url = URL.createObjectURL(blob);
  const img = new Image();
  await new Promise<void>((res, rej) => {
    img.onload = () => res();
    img.onerror = rej;
    img.src = url;
  });
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.drawImage(img, 0, 0, width, height);
  URL.revokeObjectURL(url);
}

async function renderCurrent() {
  const t0 = performance.now();
  const revealedArr = Float64Array.from(state.revealedWordKeys);
  const mutList = state.mutashabihat && studyHandle && state.activeWord.surah > 0
    ? Array.from(studyHandle.mutashabihatAyahKeysForAyah(state.activeWord.surah, state.activeWord.ayah))
    : state.mutashabihat
      ? [1001, 1002, 2255, 112001]
      : [];
  const mutArr = Int32Array.from(mutList);
  const timingsHandle = state.activeAudioMs >= 0 ? await getTimings(state.reciter) : null;

  let scene: any;
  let primaryKey = "";
  let primaryTable: any = null;
  let slugSourceTable: any = null;
  let slgPackDir: string | null = null;
  let tDecodeEnd = t0;

  if (state.surface === "mushaf") {
    const meta = catalog.mushaf.find((m) => m.editionId === state.edition);
    const pad = String(state.page).padStart(3, "0");
    const runsHandle = meta?.wordRefMode
      ? await getMar(`mushaf:${state.edition}`, `/packs/mushaf/${state.edition}/runs.midad`, meta?.scriptCode ?? "")
      : null;

    let pageHandle: any;
    let leftPageHandle: any = null;
    if (meta?.chunkMode === "juz30") {
      const bundle = await loadJuz30PageBundle(state.edition, state.page, runsHandle);
      primaryKey = `mushaf:${state.edition}:p${pad}`;
      primaryTable = bundle.pageMag;
      slugSourceTable = bundle.masterTable;
      slgPackDir = bundle.masterKey;
      pageHandle = bundle.pageHandle;
      if (state.layoutMode === "RTL_FACING_SPREAD" && state.page + 1 <= (meta?.pageCount ?? 604)) {
        const lBundle = await loadJuz30PageBundle(state.edition, state.page + 1, runsHandle);
        leftPageHandle = lBundle.pageHandle;
      }
    } else {
      primaryKey = meta?.pagedGlyphs ? `mushaf:${state.edition}:p${pad}` : `mushaf:${state.edition}`;
      const magUrl = meta?.pagedGlyphs
        ? `/packs/mushaf/${state.edition}/pages/p${pad}.glyphs.midad`
        : `/packs/mushaf/${state.edition}/glyphs.midad`;
      primaryTable = await getMag(primaryKey, magUrl);
      slugSourceTable = primaryTable;
      pageHandle = await getPage(state.edition, state.page, runsHandle);
      if (state.layoutMode === "RTL_FACING_SPREAD" && state.page + 1 <= (meta?.pageCount ?? 604)) {
        leftPageHandle = await getPage(state.edition, state.page + 1, runsHandle);
      }
      if (!meta?.pagedGlyphs) slgPackDir = `mushaf/${state.edition}`;
    }
    const tajHandle = meta?.supportsTajweed ? await getMas(`/packs/mushaf/${state.edition}/spans.midad`) : null;
    tDecodeEnd = performance.now();

    scene = bridge.layoutMushafPageV2(
      pageHandle,
      leftPageHandle,
      primaryTable,
      tajHandle,
      ornamentsHandle,
      chromeHandle,
      studyHandle,
      timingsHandle,
      state.layoutMode,
      state.theme,
      state.viewportWidth,
      0,
      state.tajweed,
      state.accessibleTajweed,
      state.harakatOpacity,
      state.twoToneHarakat,
      state.hifzMask,
      state.activeWord.surah,
      state.activeWord.ayah,
      state.activeWord.wordPos,
      state.activeAudioMs,
      state.activeRootStr || null,
      state.compareRiwayah || null,
      state.scale,
      state.ruledLines,
      true,
      revealedArr,
      mutArr
    );
  } else if (state.surface === "ayah") {
    const meta = catalog.ayah.find((a) => a.fontId === state.fontId);
    primaryKey = `ayah:${state.fontId}`;
    const magUrl = meta?.sharedGlyphsMushaf
      ? `/packs/mushaf/${meta.sharedGlyphsMushaf}/glyphs.midad`
      : `/packs/ayah/${state.fontId}/glyphs.midad`;
    primaryTable = await getMag(primaryKey, magUrl);
    slugSourceTable = primaryTable;
    const runsHandle = await getMar(`ayah:${state.fontId}`, `/packs/ayah/${state.fontId}/runs.midad`, meta?.scriptCode ?? "");
    const tajHandle = meta?.supportsTajweed ? await getMas(`/packs/ayah/${state.fontId}/spans.midad`) : null;
    if (!meta?.sharedGlyphsMushaf) slgPackDir = `ayah/${state.fontId}`;
    tDecodeEnd = performance.now();

    scene = bridge.layoutAyahSurahRangeV2(
      runsHandle,
      primaryTable,
      tajHandle,
      chromeHandle,
      studyHandle,
      timingsHandle,
      state.surah,
      state.startAyah,
      state.endAyah,
      state.theme,
      state.viewportWidth,
      state.tajweed,
      state.accessibleTajweed,
      state.knuthPlassDp,
      state.harakatOpacity,
      state.twoToneHarakat,
      state.hifzMask,
      state.hifzPacerCutoff,
      state.activeWord.surah,
      state.activeWord.ayah,
      state.activeWord.wordPos,
      state.activeAudioMs,
      state.activeRootStr || null,
      state.compareRiwayah || null,
      Math.round(32 * state.scale),
      1.9,
      state.ruledLines,
      revealedArr,
      mutArr
    );
  } else {
    const pad = String(state.page).padStart(3, "0");
    let qvpBytes: Int8Array;
    try {
      qvpBytes = await fetchBytes(`/assets/qvp_external/full_pages/${pad}.qvp`);
    } catch {
      qvpBytes = await fetchBytes(`/assets/qvp_external/${pad}.qvp`);
    }
    const tajHandle = await getMas(`/packs/ayah/uthmani_hafs/spans.midad`);
    tDecodeEnd = performance.now();
    scene = bridge.layoutRawQvpPage(
      qvpBytes,
      tajHandle,
      state.layoutMode === "RTL_FACING_SPREAD" ? "FITTED" : state.layoutMode,
      state.theme,
      state.viewportWidth,
      0,
      state.tajweed,
      state.hifzMask,
      state.activeWord.surah,
      state.activeWord.ayah,
      state.activeWord.wordPos,
      state.scale,
      revealedArr,
      mutArr
    );
    const svgText = scene.exportSvg();
    await paintQvpSvg(svgText, scene.width, scene.height);
    const tEnd = performance.now();
    updateHud("SVG Direct", tDecodeEnd - t0, 0, tEnd - tDecodeEnd, "-", scene, 0);
    lastScene = scene;
    lastPrimaryTableKey = `qvp:${pad}`;
    lastPrimaryTable = null;
    (window as any).__midadReady = true;
    return;
  }

  const tLayoutEnd = performance.now();
  const slugCanvas = document.getElementById("slugCanvas") as HTMLCanvasElement;
  let usedBackend = state.backend.toUpperCase();
  let gpuLabel = "-";

  if (state.backend === "slug" && slugSourceTable && (slugSourceTable.effectiveAtomCount > 0 || slgPackDir)) {
    const useCompactPerPage = primaryTable && primaryTable.atomCount === 0 && primaryTable.sharedAtomCount > 0;
    const slgKey = useCompactPerPage ? primaryKey : (slgPackDir ?? primaryKey);
    let slgHandle = slgCache.get(slgKey);
    if (!slgHandle) {
      if (useCompactPerPage) {
        slgHandle = bridge.buildCompactSlugForPage(primaryTable);
      } else {
        if (slgPackDir && !slgPackDir.includes(":master")) {
          slgHandle = await getSlg1(slgPackDir);
        }
        if (!slgHandle && slugSourceTable.effectiveAtomCount > 0) {
          slgHandle = bridge.buildSlugFromAtoms(slugSourceTable);
        }
      }
      if (slgHandle) {
        if (slgCache.size >= 24) {
          const oldest = slgCache.keys().next().value;
          if (oldest) slgCache.delete(oldest);
        }
        slgCache.set(slgKey, slgHandle);
      }
    }
    if (slgHandle) {
      try {
        if (!slugRenderer) slugRenderer = new WebGL2SlugRenderer(slugCanvas);
        slugRenderer.uploadSlugPack(slgKey, slgHandle);
        scene.fillArena(sharedArena);
        slgHandle.remapArenaIds(sharedArena);
        paintCanvasDirect(scene, primaryKey, primaryTable, true);
        slugCanvas.style.display = "block";
        const stats = slugRenderer.renderArena(
          slgKey,
          scene.width,
          scene.height,
          window.devicePixelRatio || 1,
          sharedArena,
          state.stemWeight,
          state.loupeEnabled ? 1.0 : 0.0
        );
        usedBackend = `WebGL2 Slug v3 (${stats.renderedAtoms} atoms)`;
        gpuLabel = `${stats.uploadMs.toFixed(2)}/${stats.drawMs.toFixed(2)}ms`;
      } catch (e) {
        console.warn("WebGL2 Slug fallback -> Cached2D", e);
        slugCanvas.style.display = "none";
        scene.fillArena(sharedArena);
        cached2D.paintScene(
          document.getElementById("midadCanvas") as HTMLCanvasElement,
          scene,
          primaryKey,
          (sk, gi, ci, cl) => getPath2D(primaryKey, primaryTable, sk, gi, ci, cl),
          `${primaryKey}:${state.layoutMode}:${state.page}:${state.surah}:${state.startAyah}-${state.endAyah}:${state.theme}:${state.viewportWidth}:${state.scale}:${state.tajweed}:${state.harakatOpacity}:${state.twoToneHarakat}:${state.accessibleTajweed}:${state.knuthPlassDp}:${state.ruledLines}:${state.hifzMask}:${state.hifzPacerCutoff}`,
          state.loupeEnabled
        );
        usedBackend = "Cached2D (Fallback)";
      }
    } else {
      scene.fillArena(sharedArena);
      slugCanvas.style.display = "none";
      paintCanvasDirect(scene, primaryKey, primaryTable, false);
      usedBackend = "Canvas2D (Paged)";
    }
  } else if (state.backend === "cached2d") {
    scene.fillArena(sharedArena);
    slugCanvas.style.display = "none";
    const staticKey = `${primaryKey}:${state.layoutMode}:${state.page}:${state.surah}:${state.startAyah}-${state.endAyah}:${state.theme}:${state.viewportWidth}:${state.scale}:${state.tajweed}:${state.harakatOpacity}:${state.twoToneHarakat}:${state.accessibleTajweed}:${state.knuthPlassDp}:${state.ruledLines}:${state.hifzMask}:${state.hifzPacerCutoff}:${state.loupeEnabled}`;
    const res = cached2D.paintScene(
      document.getElementById("midadCanvas") as HTMLCanvasElement,
      scene,
      primaryKey,
      (sk, gi, ci, cl) => getPath2D(primaryKey, primaryTable, sk, gi, ci, cl),
      staticKey,
      state.loupeEnabled
    );
    usedBackend = res.cacheHit ? "Cached2D v3 (HIT)" : "Cached2D v3 (Build)";
  } else {
    scene.fillArena(sharedArena);
    slugCanvas.style.display = "none";
    paintCanvasDirect(scene, primaryKey, primaryTable, false);
    usedBackend = "Canvas2D v3";
  }

  const tPaintEnd = performance.now();
  const decMs = tDecodeEnd - t0;
  const layMs = tLayoutEnd - tDecodeEnd;
  const paintMs = tPaintEnd - tLayoutEnd;
  updateHud(usedBackend, decMs, layMs, paintMs, gpuLabel, scene, sharedArena.atomCount);
  (window as any).__midadTelemetry = {
    backend: usedBackend,
    decodeMs: Number(decMs.toFixed(2)),
    layoutMs: Number(layMs.toFixed(2)),
    paintMs: Number(paintMs.toFixed(2)),
    gpuLabel,
    glyphCount: scene.glyphCount,
    atomCount: sharedArena.atomCount,
    hitBoxCount: scene.hitBoxCount,
    heapMB: (performance as any).memory ? Number(((performance as any).memory.usedJSHeapSize / (1024 * 1024)).toFixed(1)) : null,
  };
  lastScene = scene;
  lastPrimaryTableKey = primaryKey;
  lastPrimaryTable = primaryTable;
  (window as any).__midadReady = true;
}

function updateHud(backendLabel: string, decMs: number, layMs: number, paintMs: number, gpuLabel: string, scene: any, atomCnt = 0) {
  document.getElementById("tBackend")!.textContent = backendLabel;
  document.getElementById("tDecode")!.textContent = `${decMs.toFixed(1)}ms`;
  document.getElementById("tLayout")!.textContent = `${layMs.toFixed(1)}ms`;
  document.getElementById("tPaint")!.textContent = `${paintMs.toFixed(1)}ms`;
  const gpuEl = document.getElementById("tGpu");
  if (gpuEl) gpuEl.textContent = gpuLabel;
  document.getElementById("tPaths")!.textContent = String(scene.glyphCount);
  const atEl = document.getElementById("tAtoms");
  if (atEl) atEl.textContent = String(atomCnt);
  document.getElementById("tWords")!.textContent = String(scene.hitBoxCount);
  document.getElementById("tAudio")!.textContent = state.activeAudioMs >= 0 ? `${(state.activeAudioMs / 1000).toFixed(2)}s` : "-";
}

async function runBench60Frames(): Promise<{ medianMs: number; p99Ms: number; minMs: number; frames: number; backend: string }> {
  const times: number[] = [];
  for (let f = 0; f < 60; f++) {
    const t0 = performance.now();
    await renderCurrent();
    times.push(performance.now() - t0);
  }
  const sorted = [...times].sort((a, b) => a - b);
  const res = {
    frames: 60,
    minMs: Number(sorted[0].toFixed(2)),
    medianMs: Number(sorted[Math.floor(sorted.length / 2)].toFixed(2)),
    p99Ms: Number(sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.99))].toFixed(2)),
    backend: (window as any).__midadTelemetry?.backend ?? state.backend,
  };
  const gpuEl = document.getElementById("tGpu");
  if (gpuEl) gpuEl.textContent = `med=${res.medianMs}ms p99=${res.p99Ms}ms`;
  return res;
}
(window as any).runMidadBench60 = runBench60Frames;

function populateEditionDropdown() {
  const sel = document.getElementById("editionSelect") as HTMLSelectElement;
  sel.innerHTML = "";
  if (state.surface === "mushaf") {
    for (const m of catalog.mushaf) {
      const opt = document.createElement("option");
      opt.value = m.editionId;
      opt.textContent = `${m.displayName} (${m.pageCount}p)`;
      sel.appendChild(opt);
    }
    sel.value = state.edition;
  } else if (state.surface === "ayah") {
    for (const a of catalog.ayah) {
      const opt = document.createElement("option");
      opt.value = a.fontId;
      opt.textContent = a.displayName;
      sel.appendChild(opt);
    }
    sel.value = state.fontId;
  } else {
    for (const q of catalog.qvpSamples) {
      const opt = document.createElement("option");
      opt.value = q;
      opt.textContent = `quran.ws QVP1 Page ${Number(q)}`;
      sel.appendChild(opt);
    }
  }
}

function syncVisibility() {
  document.getElementById("pageGroup")!.style.display = state.surface === "ayah" ? "none" : "flex";
  document.getElementById("ayahRangeGroup")!.style.display = state.surface === "ayah" ? "flex" : "none";
  const layoutSel = document.getElementById("layoutModeSelect") as HTMLSelectElement;
  layoutSel.disabled = state.surface === "ayah";
}

function applyUrlParams() {
  const p = new URLSearchParams(location.search);
  if (p.has("mode")) state.surface = p.get("mode") as SurfaceMode;
  if (p.has("backend")) state.backend = p.get("backend") as BackendMode;
  if (p.has("edition")) state.edition = p.get("edition")!;
  if (p.has("font")) state.fontId = p.get("font")!;
  if (p.has("page")) state.page = Number(p.get("page"));
  if (p.has("surah")) state.surah = Number(p.get("surah"));
  if (p.has("startAyah")) state.startAyah = Number(p.get("startAyah"));
  if (p.has("endAyah")) state.endAyah = Number(p.get("endAyah"));
  if (p.has("layout")) state.layoutMode = p.get("layout")!;
  if (p.has("theme")) state.theme = p.get("theme")!;
  if (p.has("width")) state.viewportWidth = Number(p.get("width"));
  if (p.has("scale")) state.scale = Number(p.get("scale"));
  if (p.has("tajweed")) state.tajweed = p.get("tajweed") !== "0";
  if (p.has("accessible")) state.accessibleTajweed = p.get("accessible") === "1";
  if (p.has("twoTone")) state.twoToneHarakat = p.get("twoTone") === "1";
  if (p.has("harakat")) state.harakatOpacity = Number(p.get("harakat"));
  if (p.has("ruled")) state.ruledLines = p.get("ruled") === "1";
  if (p.has("mutashabihat")) state.mutashabihat = p.get("mutashabihat") === "1";
  if (p.has("hifz")) state.hifzMask = p.get("hifz")!;
  if (p.has("riwayah")) state.compareRiwayah = p.get("riwayah")!;
  if (p.has("audioMs")) state.activeAudioMs = Number(p.get("audioMs"));
  if (p.has("active")) {
    const [s, a, w] = p.get("active")!.split(":").map(Number);
    if (s && a && w) state.activeWord = { surah: s, ayah: a, wordPos: w };
  }
}

async function init() {
  const legend = document.getElementById("tajweedLegend")!;
  for (const item of TAJWEED_LEGEND) {
    const el = document.createElement("div");
    el.className = "legend-item";
    el.innerHTML = `<span class="swatch" style="background:${item.color}"></span><span>${item.name}</span>`;
    legend.appendChild(el);
  }

  catalog = await fetch("/api/catalog").then((r) => r.json());
  if (catalog.ornaments) {
    ornamentsTableHandle = await getMag("ornaments", "/packs/ornaments/glyphs.midad");
    const entries = Object.entries(catalog.ornaments.surahGlyphs || {});
    ornamentsHandle = bridge.createOrnaments(
      ornamentsTableHandle,
      catalog.ornaments.bismillahGlyphIdx ?? -1,
      catalog.ornaments.titleFrameGlyphIdx ?? -1,
      catalog.ornaments.surahPrefixGlyphIdx ?? -1,
      Int32Array.from(entries.map(([k]) => Number(k))),
      Int32Array.from(entries.map(([, v]) => Number(v)))
    );
  }

  // Optional v2 packs: QVO2 chrome banners, MRM1 study overlays, Waqf glossary
  try {
    chromeHandle = bridge.decodeQvo2(await fetchBytes("/packs/ornaments/chrome.qvo2"));
  } catch {}
  try {
    studyHandle = bridge.decodeMrm1(await fetchBytes("/packs/study/study.mrm1"));
  } catch {}
  try {
    const wList: Array<{ code: number; symbol: string; name: string; rule: string }> = await fetch("/packs/study/waqf_glossary.json").then((r) => r.json());
    wList.forEach((w) => { waqfGlossary[w.code] = w; });
  } catch {}

  const recSel = document.getElementById("reciterSelect") as HTMLSelectElement;
  for (const t of catalog.study?.timings ?? []) {
    const opt = document.createElement("option");
    opt.value = t.reciter;
    opt.textContent = t.displayName;
    recSel.appendChild(opt);
  }
  if (recSel.options.length > 0) recSel.value = state.reciter;

  applyUrlParams();
  if (!new URLSearchParams(location.search).has("ruled")) {
    const mMeta = catalog.mushaf.find((m) => m.editionId === state.edition);
    state.ruledLines = Boolean(mMeta?.ruledLines);
  }

  document.querySelectorAll<HTMLButtonElement>("#surfaceModeChips .chip").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.surface === state.surface);
    btn.onclick = () => {
      state.surface = btn.dataset.surface as SurfaceMode;
      document.querySelectorAll("#surfaceModeChips .chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      populateEditionDropdown();
      syncVisibility();
      renderCurrent();
    };
  });

  populateEditionDropdown();
  syncVisibility();

  const bSel = document.getElementById("backendSelect") as HTMLSelectElement;
  bSel.value = state.backend;
  bSel.onchange = () => { state.backend = bSel.value as BackendMode; renderCurrent(); };

  const edSel = document.getElementById("editionSelect") as HTMLSelectElement;
  edSel.onchange = () => {
    if (state.surface === "mushaf") {
      state.edition = edSel.value;
      const mMeta = catalog.mushaf.find((m) => m.editionId === state.edition);
      state.ruledLines = Boolean(mMeta?.ruledLines);
      (document.getElementById("ruledToggle") as HTMLInputElement).checked = state.ruledLines;
    } else if (state.surface === "ayah") {
      state.fontId = edSel.value;
    } else {
      state.page = Number(edSel.value);
      (document.getElementById("pageInput") as HTMLInputElement).value = String(state.page);
    }
    renderCurrent();
  };

  const pageIn = document.getElementById("pageInput") as HTMLInputElement;
  pageIn.value = String(state.page);
  pageIn.onchange = () => { state.page = Number(pageIn.value); renderCurrent(); };
  document.getElementById("prevPageBtn")!.onclick = () => { state.page = Math.max(1, state.page - 1); pageIn.value = String(state.page); renderCurrent(); };
  document.getElementById("nextPageBtn")!.onclick = () => { state.page = Math.min(847, state.page + 1); pageIn.value = String(state.page); renderCurrent(); };
  document.querySelectorAll<HTMLButtonElement>("#pagePresets .chip").forEach((b) => {
    b.onclick = () => { state.page = Number(b.dataset.page); pageIn.value = String(state.page); renderCurrent(); };
  });

  document.getElementById("khatmahLink")!.onclick = (e) => {
    e.preventDefault();
    const saved = localStorage.getItem("midad_khatmah");
    if (saved && confirm(`Jump to saved Khatmah bookmark (${saved})? Cancel to overwrite with current p.${state.page}.`)) {
      const p = Number(saved.replace("p.", ""));
      if (p > 0) { state.page = p; pageIn.value = String(p); renderCurrent(); }
    } else {
      localStorage.setItem("midad_khatmah", `p.${state.page}`);
      document.getElementById("khatmahLink")!.textContent = `Saved p.${state.page}`;
    }
  };

  const sIn = document.getElementById("surahInput") as HTMLInputElement;
  const a1In = document.getElementById("startAyahInput") as HTMLInputElement;
  const a2In = document.getElementById("endAyahInput") as HTMLInputElement;
  sIn.value = String(state.surah); a1In.value = String(state.startAyah); a2In.value = String(state.endAyah);
  const updateAyahRange = () => {
    state.surah = Number(sIn.value); state.startAyah = Number(a1In.value); state.endAyah = Math.max(state.startAyah, Number(a2In.value));
    renderCurrent();
  };
  sIn.onchange = updateAyahRange; a1In.onchange = updateAyahRange; a2In.onchange = updateAyahRange;
  document.querySelectorAll<HTMLButtonElement>("#ayahPresets .chip").forEach((b) => {
    b.onclick = () => {
      state.surah = Number(b.dataset.s); state.startAyah = Number(b.dataset.a1); state.endAyah = Number(b.dataset.a2);
      sIn.value = String(state.surah); a1In.value = String(state.startAyah); a2In.value = String(state.endAyah);
      renderCurrent();
    };
  });

  const lSel = document.getElementById("layoutModeSelect") as HTMLSelectElement;
  lSel.value = state.layoutMode;
  lSel.onchange = () => {
    state.layoutMode = lSel.value;
    if (state.layoutMode === "RTL_FACING_SPREAD" && state.viewportWidth < 800) {
      state.viewportWidth = 980;
      (document.getElementById("widthRange") as HTMLInputElement).value = "980";
      document.getElementById("widthVal")!.textContent = "980";
    }
    renderCurrent();
  };

  const tSel = document.getElementById("themeSelect") as HTMLSelectElement;
  tSel.value = state.theme;
  tSel.onchange = () => { state.theme = tSel.value; renderCurrent(); };

  const rSel = document.getElementById("riwayahSelect") as HTMLSelectElement;
  rSel.value = state.compareRiwayah;
  rSel.onchange = () => { state.compareRiwayah = rSel.value; renderCurrent(); };

  const wRange = document.getElementById("widthRange") as HTMLInputElement;
  wRange.value = String(state.viewportWidth);
  document.getElementById("widthVal")!.textContent = String(state.viewportWidth);
  wRange.oninput = () => { state.viewportWidth = Number(wRange.value); document.getElementById("widthVal")!.textContent = wRange.value; renderCurrent(); };

  const scRange = document.getElementById("scaleRange") as HTMLInputElement;
  scRange.value = String(state.scale);
  document.getElementById("scaleVal")!.textContent = state.scale.toFixed(2);
  scRange.oninput = () => { state.scale = Number(scRange.value); document.getElementById("scaleVal")!.textContent = Number(scRange.value).toFixed(2); renderCurrent(); };

  const stRange = document.getElementById("stemWeightRange") as HTMLInputElement;
  stRange.value = String(state.stemWeight);
  stRange.oninput = () => { state.stemWeight = Number(stRange.value); document.getElementById("stemVal")!.textContent = state.stemWeight.toFixed(2); renderCurrent(); };

  const hRange = document.getElementById("harakatRange") as HTMLInputElement;
  hRange.value = String(state.harakatOpacity);
  hRange.oninput = () => { state.harakatOpacity = Number(hRange.value); document.getElementById("harakatVal")!.textContent = state.harakatOpacity.toFixed(2); renderCurrent(); };

  const bindChk = (id: string, prop: keyof typeof state) => {
    const el = document.getElementById(id) as HTMLInputElement;
    el.checked = Boolean(state[prop]);
    el.onchange = () => { (state as any)[prop] = el.checked; renderCurrent(); };
  };
  bindChk("tajweedToggle", "tajweed");
  bindChk("accessibleToggle", "accessibleTajweed");
  bindChk("twoToneToggle", "twoToneHarakat");
  bindChk("kpToggle", "knuthPlassDp");
  bindChk("ruledToggle", "ruledLines");
  bindChk("mutashabihatToggle", "mutashabihat");

  const lpChk = document.getElementById("loupeToggle") as HTMLInputElement;
  lpChk.checked = state.loupeEnabled;
  lpChk.onchange = () => {
    state.loupeEnabled = lpChk.checked;
    if (!state.loupeEnabled) (document.getElementById("loupeCanvas") as HTMLCanvasElement).style.display = "none";
    renderCurrent();
  };

  const hSel = document.getElementById("hifzSelect") as HTMLSelectElement;
  hSel.value = state.hifzMask;
  hSel.onchange = () => { state.hifzMask = hSel.value; state.revealedWordKeys.clear(); renderCurrent(); };

  const pRange = document.getElementById("pacerRange") as HTMLInputElement;
  pRange.oninput = () => { state.hifzPacerCutoff = Number(pRange.value); renderCurrent(); };

  recSel.onchange = () => { state.reciter = recSel.value; };
  document.getElementById("reciteClearBtn")!.onclick = () => {
    state.audioPlaying = false;
    if (state.audioRafId) cancelAnimationFrame(state.audioRafId);
    state.activeAudioMs = -1;
    state.activeWord = { surah: 0, ayah: 0, wordPos: 0 };
    state.activeRootStr = "";
    renderCurrent();
  };
  document.getElementById("recitePlayBtn")!.onclick = async () => {
    if (state.audioPlaying) {
      state.audioPlaying = false;
      cancelAnimationFrame(state.audioRafId);
      return;
    }
    const timings = await getTimings(state.reciter);
    if (!timings) return;
    const s = state.surface === "ayah" ? state.surah : 1;
    const a1 = state.surface === "ayah" ? state.startAyah : 1;
    const a2 = state.surface === "ayah" ? state.endAyah : 7;
    const msStart = timings.verseStartMs(s, a1);
    const msEnd = timings.verseEndMs(s, a2);
    if (msStart < 0 || msEnd <= msStart) return;
    state.audioPlaying = true;
    state.audioStartMs = msStart;
    state.audioEndMs = msEnd;
    state.audioOriginPerf = performance.now();
    const tick = async () => {
      if (!state.audioPlaying) return;
      const elapsed = performance.now() - state.audioOriginPerf;
      const span = state.audioEndMs - state.audioStartMs;
      state.activeAudioMs = state.audioStartMs + (elapsed % span);
      const benchBtn = document.getElementById("bench60Btn");
  if (benchBtn) benchBtn.onclick = () => { runBench60Frames(); };

  await renderCurrent();
      state.audioRafId = requestAnimationFrame(tick);
    };
    state.audioRafId = requestAnimationFrame(tick);
  };

  document.getElementById("exportSvgBtn")!.onclick = () => {
    if (!lastScene) return;
    const svg = lastScene.exportSvg();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    a.download = `midad_${state.surface}_v2.svg`;
    a.click();
  };
  document.getElementById("exportCardBtn")!.onclick = () => {
    if (!lastScene) return;
    const label = state.surface === "ayah" ? `${state.surah}:${state.startAyah}-${state.endAyah}` : `Page ${state.page}`;
    const svg = lastScene.exportQuoteCardSvg(`Surah ${state.surah}`, label);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    a.download = `midad_quote_card_${state.surah}_${state.page}.svg`;
    a.click();
  };

  // 8x Split Magnifier Loupe tracking
  const mainCanvas = document.getElementById("midadCanvas") as HTMLCanvasElement;
  const slugCanvas = document.getElementById("slugCanvas") as HTMLCanvasElement;
  const loupeCanvas = document.getElementById("loupeCanvas") as HTMLCanvasElement;
  mainCanvas.onmousemove = (ev) => {
    if (!state.loupeEnabled) return;
    const rect = mainCanvas.getBoundingClientRect();
    const cx = ev.clientX - rect.left;
    const cy = ev.clientY - rect.top;
    const dpr = window.devicePixelRatio || 1;
    loupeCanvas.style.display = "block";
    loupeCanvas.style.left = `${ev.clientX + 20}px`;
    loupeCanvas.style.top = `${ev.clientY - 90}px`;
    const lctx = loupeCanvas.getContext("2d")!;
    lctx.imageSmoothingEnabled = false;
    lctx.clearRect(0, 0, 180, 180);
    const srcW = 24 * dpr;
    const sx = Math.max(0, cx * dpr - srcW * 0.5);
    const sy = Math.max(0, cy * dpr - srcW * 0.5);
    lctx.drawImage(mainCanvas, sx, sy, srcW, srcW, 0, 0, 180, 180);
    if (slugCanvas.style.display === "block") {
      lctx.drawImage(slugCanvas, sx, sy, srcW, srcW, 0, 0, 180, 180);
    }
  };
  mainCanvas.onmouseleave = () => { loupeCanvas.style.display = "none"; };

  mainCanvas.onclick = (ev) => {
    if (!lastScene) return;
    const rect = mainCanvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const y = ev.clientY - rect.top;
    const raw = lastScene.hitTestJson(x, y);
    const subRaw = lastScene.subLetterHitTestJson ? lastScene.subLetterHitTestJson(x, y) : null;
    const insp = document.getElementById("wordInspector")!;
    if (!raw) {
      insp.innerHTML = `<span style="color:var(--muted)">Tapped empty space (${Math.round(x)}, ${Math.round(y)})</span>`;
      return;
    }
    const hit = JSON.parse(raw);
    const sub = subRaw ? JSON.parse(subRaw) : null;
    if (state.hifzMask !== "NONE") {
      if (state.revealedWordKeys.has(hit.wordKey)) state.revealedWordKeys.delete(hit.wordKey);
      else state.revealedWordKeys.add(hit.wordKey);
    }
    state.activeWord = { surah: hit.surah, ayah: hit.ayah, wordPos: hit.wordPos };
    state.activeRootStr = state.mutashabihat && hit.root ? hit.root : "";
    renderCurrent();

    const waqf = hit.waqfCode && waqfGlossary[hit.waqfCode] ? ` | <strong style="color:#f59e0b">Waqf ${waqfGlossary[hit.waqfCode].symbol}:</strong> ${waqfGlossary[hit.waqfCode].name}` : "";
    const rootInfo = hit.root ? ` | <strong>Root:</strong> <span dir="rtl">${hit.root}</span>` : "";
    const makhrajInfo = sub ? ` | <strong>Slot #${sub.letterSlot + 1}</strong> (chars ${sub.charStart}..${sub.charEnd})` : "";
    const riwayahInfo = hit.riwayahDiff > 0 ? ` | <span style="color:#ef4444">Riwayah Variant</span>` : "";
    const tjHtml = hit.tajweed
      ? `<span style="color:${hit.tajweed.darkHex};font-weight:600">${hit.tajweed.name}</span> — ${hit.tajweed.description}`
      : `<span style="color:var(--muted)">No Tajweed rule</span>`;
    insp.innerHTML = `<div><strong style="font-size:20px;margin-right:10px" dir="rtl">${hit.text}</strong> [${hit.surah}:${hit.ayah}:${hit.wordPos}] (${hit.tokenType})${makhrajInfo}${rootInfo}${waqf}${riwayahInfo}</div><div>${tjHtml}</div>`;
  };

  const benchBtn = document.getElementById("bench60Btn");
  if (benchBtn) benchBtn.onclick = () => { runBench60Frames(); };

  await renderCurrent();
}

init().catch((err) => {
  console.error(err);
  document.getElementById("wordInspector")!.textContent = `Init error: ${err}`;
});
