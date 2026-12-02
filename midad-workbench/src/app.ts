import { MidadJsBridge } from "/midad-js/midad-midad-core.mjs";

const bridge = MidadJsBridge.getInstance();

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
    pagedGlyphs?: boolean;
    pageCount: number;
  }>;
  ornaments: {
    bismillahGlyphIdx: number | null;
    titleFrameGlyphIdx: number | null;
    surahPrefixGlyphIdx: number | null;
    surahGlyphs: Record<string, number>;
  } | null;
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
const marCache = new Map<string, any>();
const masCache = new Map<string, any>();
const pageCache = new Map<string, any>();
const path2dCache = new Map<string, Path2D>();

let catalog: CatalogMeta;
let ornamentsHandle: any = null;
let ornamentsTableHandle: any = null;

type SurfaceMode = "mushaf" | "ayah" | "qvp";

const state = {
  surface: "mushaf" as SurfaceMode,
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
  tajweed: true,
  ruledLines: false,
  mutashabihat: false,
  hifzMask: "NONE",
  activeWord: { surah: 0, ayah: 0, wordPos: 0 },
  revealedWordKeys: new Set<number>(),
  reciteIdx: -1,
  reciteTimer: 0 as number,
};

let lastScene: any = null;
let lastPrimaryTableKey = "";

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

async function getMag(key: string, url: string) {
  let h = magCache.get(key);
  if (!h) {
    const bytes = await fetchBytes(url);
    h = bridge.decodeMag1(bytes);
    magCache.set(key, h);
  }
  return h;
}

async function getMar(fontId: string) {
  let h = marCache.get(fontId);
  if (!h) {
    h = bridge.decodeMar1(await fetchBytes(`/packs/ayah/${fontId}/runs.midad`));
    marCache.set(fontId, h);
  }
  return h;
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

async function getPage(editionId: string, page: number) {
  const key = `${editionId}:${page}`;
  let h = pageCache.get(key);
  if (!h) {
    const pad = String(page).padStart(3, "0");
    h = bridge.decodeMap1(await fetchBytes(`/packs/mushaf/${editionId}/pages/p${pad}.mpage`));
    pageCache.set(key, h);
  }
  return h;
}

function getPath2D(tableKey: string, tableHandle: any, glyphIdx: number, cutPieceIdx: number, clusterLetters: number): Path2D {
  const k = `${tableKey}:${glyphIdx}:${cutPieceIdx}:${clusterLetters}`;
  let p2d = path2dCache.get(k);
  if (!p2d) {
    const d = cutPieceIdx >= 0
      ? tableHandle.cutPieceSvgPath(glyphIdx, clusterLetters, cutPieceIdx)
      : tableHandle.glyphSvgPath(glyphIdx);
    p2d = new Path2D(d);
    path2dCache.set(k, p2d);
  }
  return p2d;
}

function drawRoundedRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, Math.min(r, w * 0.5, h * 0.5));
  ctx.fill();
}

function paintScene(scene: any, primaryKey: string, primaryTable: any) {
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

  // Rules (IndoPak calligraphy lines)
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

  // Highlights / Hifz Masks / Mutashabihat accents
  const rectCoords = scene.rectCoords;
  const rectColors = scene.rectColors;
  for (let i = 0; i < scene.rectCount; i++) {
    const o = i * 5;
    ctx.fillStyle = rectColors[i];
    drawRoundedRect(ctx, rectCoords[o], rectCoords[o + 1], rectCoords[o + 2], rectCoords[o + 3], rectCoords[o + 4]);
  }

  // Crisp vector glyph paths
  const kinds = scene.glyphSourceKinds;
  const indices = scene.glyphIndices;
  const cuts = scene.glyphCutPieces;
  const clusters = scene.glyphClusterLetters;
  const xforms = scene.glyphTransforms;
  const colors = scene.glyphColors;

  for (let i = 0; i < scene.glyphCount; i++) {
    const o = i * 4;
    const alpha = xforms[o + 3];
    if (alpha <= 0.005) continue;
    const useOrn = kinds[i] === 1 && ornamentsTableHandle;
    const tHandle = useOrn ? ornamentsTableHandle : primaryTable;
    const tKey = useOrn ? "ornaments" : primaryKey;
    const path = getPath2D(tKey, tHandle, indices[i], cuts[i], clusters[i]);
    const scale = xforms[o + 2];

    ctx.save();
    ctx.translate(xforms[o], xforms[o + 1]);
    ctx.scale(scale, scale);
    ctx.globalAlpha = alpha;
    ctx.fillStyle = colors[i];
    ctx.fill(path);
    ctx.restore();
  }
}

async function renderCurrent() {
  const t0 = performance.now();
  const revealedArr = Float64Array.from(state.revealedWordKeys);
  const mutArr = state.mutashabihat ? Int32Array.from([1001, 1002, 2255, 112001]) : new Int32Array(0);

  let scene: any;
  let primaryKey: string;
  let primaryTable: any;
  let tDecodeEnd = t0;

  if (state.surface === "mushaf") {
    const meta = catalog.mushaf.find((m) => m.editionId === state.edition);
    const pad = String(state.page).padStart(3, "0");
    primaryKey = meta?.pagedGlyphs ? `mushaf:${state.edition}:p${pad}` : `mushaf:${state.edition}`;
    const magUrl = meta?.pagedGlyphs
      ? `/packs/mushaf/${state.edition}/pages/p${pad}.glyphs.midad`
      : `/packs/mushaf/${state.edition}/glyphs.midad`;
    primaryTable = await getMag(primaryKey, magUrl);
    const pageHandle = await getPage(state.edition, state.page);
    const tajHandle = meta?.supportsTajweed ? await getMas(`/packs/mushaf/${state.edition}/spans.midad`) : null;
    tDecodeEnd = performance.now();

    scene = bridge.layoutMushafPage(
      pageHandle,
      primaryTable,
      tajHandle,
      ornamentsHandle,
      state.layoutMode,
      state.theme,
      state.viewportWidth,
      0,
      state.tajweed,
      state.hifzMask,
      state.activeWord.surah,
      state.activeWord.ayah,
      state.activeWord.wordPos,
      state.scale,
      state.ruledLines,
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
    const runsHandle = await getMar(state.fontId);
    const tajHandle = meta?.supportsTajweed ? await getMas(`/packs/ayah/${state.fontId}/spans.midad`) : null;
    tDecodeEnd = performance.now();

    scene = bridge.layoutAyahSurahRange(
      runsHandle,
      primaryTable,
      tajHandle,
      state.surah,
      state.startAyah,
      state.endAyah,
      state.theme,
      state.viewportWidth,
      state.tajweed,
      state.hifzMask,
      state.activeWord.surah,
      state.activeWord.ayah,
      state.activeWord.wordPos,
      Math.round(32 * state.scale),
      1.9,
      state.ruledLines,
      revealedArr,
      mutArr
    );
  } else {
    const pad = String(state.page).padStart(3, "0");
    const qvpBytes = await fetchBytes(`/assets/qvp_external/${pad}.qvp`);
    const tajHandle = await getMas(`/packs/ayah/uthmani_hafs/spans.midad`);
    tDecodeEnd = performance.now();
    scene = bridge.layoutRawQvpPage(
      qvpBytes,
      tajHandle,
      state.layoutMode,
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
    primaryKey = `qvp:${pad}`;
    primaryTable = {
      glyphSvgPath: (g: number) => {
        // Export SVG fallback extracts from scene directly if needed; raw QVP decodes per call
        return "";
      },
      cutPieceSvgPath: () => "",
    };
    // For raw QVP, draw straight from SVG exported scene when cache misses cleanly via SVG Image or extract handles:
    // Better yet: paint via SVG Data URI image OR decode path! Wait — let's expose SVG -> crisp Path2D parsing for QVP paths too:
    const svgText = scene.exportSvg();
    await paintQvpSvg(svgText, scene.width, scene.height);
    const tEnd = performance.now();
    updateHud(tDecodeEnd - t0, 0, tEnd - tDecodeEnd, scene);
    lastScene = scene;
    lastPrimaryTableKey = primaryKey;
    (window as any).__midadReady = true;
    return;
  }

  const tLayoutEnd = performance.now();
  paintScene(scene, primaryKey, primaryTable);
  const tPaintEnd = performance.now();
  updateHud(tDecodeEnd - t0, tLayoutEnd - tDecodeEnd, tPaintEnd - tLayoutEnd, scene);
  lastScene = scene;
  lastPrimaryTableKey = primaryKey;
  (window as any).__midadReady = true;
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

function updateHud(decMs: number, layMs: number, paintMs: number, scene: any) {
  document.getElementById("tDecode")!.textContent = `${decMs.toFixed(1)}ms`;
  document.getElementById("tLayout")!.textContent = `${layMs.toFixed(1)}ms`;
  document.getElementById("tPaint")!.textContent = `${paintMs.toFixed(1)}ms`;
  document.getElementById("tPaths")!.textContent = String(scene.glyphCount);
  document.getElementById("tWords")!.textContent = String(scene.hitBoxCount);
}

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
      opt.textContent = `quran.ws Raw QVP1 Page ${Number(q)}`;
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
  if (p.has("ruled")) state.ruledLines = p.get("ruled") === "1";
  if (p.has("mutashabihat")) state.mutashabihat = p.get("mutashabihat") === "1";
  if (p.has("hifz")) state.hifzMask = p.get("hifz")!;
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
    const surahIds = Int32Array.from(entries.map(([k]) => Number(k)));
    const surahGlyphIdxs = Int32Array.from(entries.map(([, v]) => Number(v)));
    ornamentsHandle = bridge.createOrnaments(
      ornamentsTableHandle,
      catalog.ornaments.bismillahGlyphIdx ?? -1,
      catalog.ornaments.titleFrameGlyphIdx ?? -1,
      catalog.ornaments.surahPrefixGlyphIdx ?? -1,
      surahIds,
      surahGlyphIdxs
    );
  }

  applyUrlParams();
  if (!new URLSearchParams(location.search).has("ruled")) {
    const mMeta = catalog.mushaf.find((m) => m.editionId === state.edition);
    state.ruledLines = Boolean(mMeta?.ruledLines);
  }

  // Reflect state in controls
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
  document.getElementById("nextPageBtn")!.onclick = () => { state.page = Math.min(604, state.page + 1); pageIn.value = String(state.page); renderCurrent(); };
  document.querySelectorAll<HTMLButtonElement>("#pagePresets .chip").forEach((b) => {
    b.onclick = () => { state.page = Number(b.dataset.page); pageIn.value = String(state.page); renderCurrent(); };
  });

  const sIn = document.getElementById("surahInput") as HTMLInputElement;
  const a1In = document.getElementById("startAyahInput") as HTMLInputElement;
  const a2In = document.getElementById("endAyahInput") as HTMLInputElement;
  sIn.value = String(state.surah); a1In.value = String(state.startAyah); a2In.value = String(state.endAyah);
  const updateAyahRange = () => {
    state.surah = Number(sIn.value);
    state.startAyah = Number(a1In.value);
    state.endAyah = Math.max(state.startAyah, Number(a2In.value));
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
  lSel.onchange = () => { state.layoutMode = lSel.value; renderCurrent(); };

  const tSel = document.getElementById("themeSelect") as HTMLSelectElement;
  tSel.value = state.theme;
  tSel.onchange = () => { state.theme = tSel.value; renderCurrent(); };

  const wRange = document.getElementById("widthRange") as HTMLInputElement;
  wRange.value = String(state.viewportWidth);
  document.getElementById("widthVal")!.textContent = String(state.viewportWidth);
  wRange.oninput = () => { state.viewportWidth = Number(wRange.value); document.getElementById("widthVal")!.textContent = wRange.value; renderCurrent(); };

  const scRange = document.getElementById("scaleRange") as HTMLInputElement;
  scRange.value = String(state.scale);
  document.getElementById("scaleVal")!.textContent = state.scale.toFixed(2);
  scRange.oninput = () => { state.scale = Number(scRange.value); document.getElementById("scaleVal")!.textContent = Number(scRange.value).toFixed(2); renderCurrent(); };

  const tjChk = document.getElementById("tajweedToggle") as HTMLInputElement;
  tjChk.checked = state.tajweed;
  tjChk.onchange = () => { state.tajweed = tjChk.checked; renderCurrent(); };

  const ruChk = document.getElementById("ruledToggle") as HTMLInputElement;
  ruChk.checked = state.ruledLines;
  ruChk.onchange = () => { state.ruledLines = ruChk.checked; renderCurrent(); };

  const mutChk = document.getElementById("mutashabihatToggle") as HTMLInputElement;
  mutChk.checked = state.mutashabihat;
  mutChk.onchange = () => { state.mutashabihat = mutChk.checked; renderCurrent(); };

  const hSel = document.getElementById("hifzSelect") as HTMLSelectElement;
  hSel.value = state.hifzMask;
  hSel.onchange = () => { state.hifzMask = hSel.value; state.revealedWordKeys.clear(); renderCurrent(); };

  document.getElementById("reciteClearBtn")!.onclick = () => {
    if (state.reciteTimer) { clearInterval(state.reciteTimer); state.reciteTimer = 0; }
    state.activeWord = { surah: 0, ayah: 0, wordPos: 0 };
    renderCurrent();
  };
  const stepRecite = (dir: number) => {
    if (!lastScene || lastScene.hitBoxCount === 0) return;
    // Step sequential hit by picking words via scene grid
    state.reciteIdx = (state.reciteIdx + dir + 1000) % lastScene.hitBoxCount;
    // Use hitTest along row fallback or track last word: simpler, iterate center points of hitboxes if exposed, or parse from hitTest on active word!
    if (state.activeWord.surah === 0) state.activeWord = { surah: state.surah, ayah: state.startAyah, wordPos: 1 };
    else state.activeWord.wordPos = Math.max(1, state.activeWord.wordPos + dir);
    renderCurrent();
  };
  document.getElementById("reciteNextBtn")!.onclick = () => stepRecite(1);
  document.getElementById("recitePrevBtn")!.onclick = () => stepRecite(-1);
  document.getElementById("recitePlayBtn")!.onclick = () => {
    if (state.reciteTimer) {
      clearInterval(state.reciteTimer); state.reciteTimer = 0;
      return;
    }
    state.reciteTimer = window.setInterval(() => stepRecite(1), 650);
  };

  document.getElementById("exportSvgBtn")!.onclick = () => {
    if (!lastScene) return;
    const svg = lastScene.exportSvg();
    const blob = new Blob([svg], { type: "image/svg+xml" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `midad_${state.surface}_${state.surface === "mushaf" ? state.edition + "_p" + state.page : state.fontId + "_s" + state.surah}.svg`;
    a.click();
  };

  document.getElementById("midadCanvas")!.onclick = (ev) => {
    if (!lastScene) return;
    const rect = (ev.currentTarget as HTMLCanvasElement).getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const y = ev.clientY - rect.top;
    const raw = lastScene.hitTestJson(x, y);
    const insp = document.getElementById("wordInspector")!;
    if (!raw) {
      insp.innerHTML = `<span style="color:var(--muted)">Tapped empty space (${Math.round(x)}, ${Math.round(y)})</span>`;
      return;
    }
    const hit = JSON.parse(raw);
    if (state.hifzMask !== "NONE") {
      if (state.revealedWordKeys.has(hit.wordKey)) state.revealedWordKeys.delete(hit.wordKey);
      else state.revealedWordKeys.add(hit.wordKey);
      state.activeWord = { surah: hit.surah, ayah: hit.ayah, wordPos: hit.wordPos };
      renderCurrent();
    } else {
      state.activeWord = { surah: hit.surah, ayah: hit.ayah, wordPos: hit.wordPos };
      renderCurrent();
    }
    const tjHtml = hit.tajweed
      ? `<span style="color:${hit.tajweed.darkHex};font-weight:600">${hit.tajweed.name}</span> — ${hit.tajweed.description}`
      : `<span style="color:var(--muted)">No Tajweed rule span on this word</span>`;
    insp.innerHTML = `<div><strong style="font-size:20px;margin-right:10px" dir="rtl">${hit.text}</strong> <span>[${hit.surah}:${hit.ayah}:${hit.wordPos}] (${hit.tokenType})</span></div><div>${tjHtml}</div>`;
  };

  await renderCurrent();
}

init().catch((err) => {
  console.error(err);
  document.getElementById("wordInspector")!.textContent = `Init error: ${err}`;
});
