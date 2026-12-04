import { mkdirSync, rmSync, writeFileSync } from "fs";
import { resolve } from "path";

const WORKBENCH_ROOT = resolve(import.meta.dir, "..");
const SHOTS_DIR = resolve(WORKBENCH_ROOT, "screenshots");
mkdirSync(SHOTS_DIR, { recursive: true });

interface ShotCase {
  name: string;
  query: string;
  clipCanvas?: boolean;
}

const CASES: ShotCase[] = [
  { name: "01_mushaf_dk_madina_v2_p1_paper", query: "mode=mushaf&edition=dk_madina_v2&page=1&layout=FITTED&theme=paper&tajweed=1" },
  { name: "02_mushaf_dk_madina_v2_p42_kursi", query: "mode=mushaf&edition=dk_madina_v2&page=42&layout=FITTED&theme=paper&tajweed=1&width=640" },
  { name: "03_mushaf_dk_madina_v2_adaptive_dark", query: "mode=mushaf&edition=dk_madina_v2&page=42&layout=ADAPTIVE&theme=dark&tajweed=1&width=460&scale=1.3" },
  { name: "04_mushaf_uthmani_hafs_p42", query: "mode=mushaf&edition=uthmani_hafs&page=42&layout=FITTED&theme=sepia&tajweed=1&width=620" },
  { name: "05_mushaf_indopak_nastaleeq_p1", query: "mode=mushaf&edition=indopak_15_nastaleeq&page=1&layout=FITTED&theme=paper&tajweed=1&ruled=1&width=620" },
  { name: "06_mushaf_indopak_dk_p42", query: "mode=mushaf&edition=indopak_15_dk&page=42&layout=FITTED&theme=paper&tajweed=1&ruled=1&width=620" },
  { name: "07_mushaf_kfqpc_v1_p1", query: "mode=mushaf&edition=kfqpc_v1&page=1&layout=FITTED&theme=paper&width=620" },
  { name: "08_mushaf_madani_1441_qvp_p1", query: "mode=mushaf&edition=madani_1441&page=1&layout=FITTED&theme=paper&tajweed=1&width=620" },
  { name: "09_ayah_dk_madina_fatihah", query: "mode=ayah&font=dk_madina_v2&surah=1&startAyah=1&endAyah=7&theme=paper&tajweed=1&width=600&scale=1.25&active=1:1:3" },
  { name: "10_ayah_indopak_nastaleeq_fatihah", query: "mode=ayah&font=indopak_nastaleeq&surah=1&startAyah=1&endAyah=7&theme=sepia&tajweed=1&ruled=1&width=600&scale=1.2" },
  { name: "11_ayah_amiri_quran_kursi", query: "mode=ayah&font=amiri_quran&surah=2&startAyah=255&endAyah=255&theme=amoled&tajweed=1&width=640&scale=1.2" },
  { name: "12_ayah_scheherazade_clean_hifz", query: "mode=ayah&font=scheherazade_clean&surah=1&startAyah=1&endAyah=7&theme=paper&hifz=WORDS&width=600&scale=1.2" },
  { name: "13_ayah_me_quran_kursi", query: "mode=ayah&font=me_quran&surah=2&startAyah=255&endAyah=255&theme=paper&tajweed=1&width=620&scale=1.2" },
  { name: "14_mushaf_madani_1441_p42", query: "mode=mushaf&edition=madani_1441&page=42&layout=FITTED&theme=paper&tajweed=1&width=640" },
  { name: "15_ayah_indopak_nastaleeq_kursi", query: "mode=ayah&font=indopak_nastaleeq&surah=2&startAyah=255&endAyah=255&theme=paper&tajweed=1&ruled=1&width=620&scale=1.15" },
  { name: "16_mushaf_indopak_nastaleeq_p604", query: "mode=mushaf&edition=indopak_15_nastaleeq&page=604&layout=FITTED&theme=paper&tajweed=1&ruled=1&width=620" },
  { name: "17_mushaf_indopak_nastaleeq_p3", query: "mode=mushaf&edition=indopak_15_nastaleeq&page=3&layout=FITTED&theme=paper&tajweed=1&ruled=1&width=620" },
  { name: "18_mushaf_kfqpc_v4_p1_tajweed", query: "mode=mushaf&edition=kfqpc_v4&page=1&layout=FITTED&theme=paper&tajweed=1&width=620" },
  { name: "19_mushaf_kfqpc_v4_p3_tajweed", query: "mode=mushaf&edition=kfqpc_v4&page=3&layout=FITTED&theme=paper&tajweed=1&width=620" },
  { name: "20_ayah_dk_old_madina_fatihah", query: "mode=ayah&font=dk_old_madina&surah=1&startAyah=1&endAyah=7&theme=paper&tajweed=1&width=600&scale=1.2" },
  { name: "21_ayah_noto_nastaliq_fatihah", query: "mode=ayah&font=noto_nastaliq_clean&surah=1&startAyah=1&endAyah=7&theme=paper&ruled=1&width=600&scale=1.2" },
  { name: "22_ayah_kfgqpc_uthman_taha_sajdah", query: "mode=ayah&font=kfgqpc_uthman_taha&surah=96&startAyah=19&endAyah=19&theme=paper&width=600&scale=1.2" },
  { name: "23_v2_book_spread_dk_madina_v2", query: "mode=mushaf&edition=dk_madina_v2&page=1&layout=RTL_FACING_SPREAD&theme=paper&tajweed=1&width=980" },
  { name: "24_v2_webgl2_slug_dk_madina", query: "mode=ayah&backend=slug&font=dk_madina_v2&surah=1&startAyah=1&endAyah=7&theme=paper&tajweed=1&width=640&scale=1.2" },
  { name: "25_v2_amiri_colored_emerald", query: "mode=ayah&font=amiri_quran_colored&surah=1&startAyah=1&endAyah=7&theme=emerald&tajweed=1&width=640&scale=1.2" },
  { name: "26_v2_kfgqpc_warsh_p1", query: "mode=mushaf&edition=madinah_warsh&page=1&layout=FITTED&theme=paper&width=640" },
  { name: "27_v2_lpmq_indonesia_accessible", query: "mode=ayah&font=lpmq_indonesia&surah=1&startAyah=1&endAyah=7&theme=paper&tajweed=1&accessible=1&twoTone=1&harakat=0.75&width=640&scale=1.2" },
  { name: "28_v2_bare_rasm_noor_e_huda", query: "mode=ayah&font=noor_e_huda&surah=112&startAyah=1&endAyah=4&theme=sepia&harakat=0.0&width=600&scale=1.25" },
  { name: "29_v2_pdms_saleem_kursi", query: "mode=ayah&font=pdms_saleem&surah=2&startAyah=255&endAyah=255&theme=paper&tajweed=1&ruled=1&width=640&scale=1.2" },
  { name: "30_v2_indopak_13_dk_p1", query: "mode=mushaf&edition=indopak_13_dk&page=1&layout=FITTED&theme=paper&ruled=1&width=640" },
  { name: "31_v3_webgl2_slug_kfqpc_v4_p3", query: "mode=mushaf&backend=slug&edition=kfqpc_v4&page=3&layout=FITTED&theme=paper&tajweed=1&width=620" },
  { name: "32_v3_webgl2_slug_madani_1441_p42", query: "mode=mushaf&backend=slug&edition=madani_1441&page=42&layout=FITTED&theme=paper&tajweed=1&width=640" },
  { name: "33_v4_webgl2_unified_kfqpc_v1_p1", query: "mode=mushaf&backend=slug&edition=kfqpc_v1&page=1&layout=FITTED&theme=paper&width=620" },
  { name: "34_v4_madani_1441_qvl4_letter_p1", query: "mode=mushaf&backend=slug&edition=madani_1441&page=1&layout=FITTED&theme=paper&qvlLetter=4&width=620" },
  { name: "35_v4_matx_search_kursi", query: "mode=mushaf&backend=slug&edition=madani_1441&page=42&layout=FITTED&theme=paper&search=%D8%A7%D9%84%D8%AD%D9%8A%20%D8%A7%D9%84%D9%82%D9%8A%D9%88%D9%85&width=640" },
  { name: "36_v4_hifz_hide_ayah_and_heatmap", query: "mode=mushaf&backend=slug&edition=dk_madina_v2&page=1&layout=FITTED&theme=paper&hideAyah=1&hifzHeatmap=1&width=620" },
  { name: "37_v4_ucamera_gpu_zoom_kfqpc_v4", query: "mode=mushaf&backend=slug&edition=kfqpc_v4&page=3&layout=FITTED&theme=paper&tajweed=1&zoom=1.35&width=620" },
  { name: "38_v5_adaptive_knuth_plass_sclx", query: "mode=mushaf&backend=slug&edition=dk_madina_v2&page=42&layout=ADAPTIVE&theme=paper&tajweed=1&width=440&scale=1.25" },
  { name: "39_v5_qvo3_spread_borders_p1", query: "mode=mushaf&backend=slug&edition=madani_1441&page=1&layout=RTL_FACING_SPREAD&theme=paper&tajweed=1&width=980" },
  { name: "40_v5_tajweed_isolator_qalqalah", query: "mode=mushaf&backend=slug&edition=kfqpc_v4&page=3&layout=FITTED&theme=paper&tajweed=1&isoRule=2&width=620" },
  { name: "41_v5_mblk5_uthmani_hafs_amoled", query: "mode=mushaf&backend=slug&edition=uthmani_hafs&page=1&layout=FITTED&theme=amoled&tajweed=1&width=620" },
  { name: "42_v5_study_word_tap_ur_tafsir", query: "mode=mushaf&backend=slug&edition=madani_1441&page=1&layout=FITTED&theme=paper&tajweed=1&wbwLang=ur&tafsir=muyassar_ar&width=620" },
];

class CdpClient {
  private ws: WebSocket;
  private id = 1;
  private pending = new Map<number, { res: (v: any) => void; rej: (e: any) => void }>();
  public errors: string[] = [];

  private constructor(ws: WebSocket) {
    this.ws = ws;
    ws.onmessage = (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && this.pending.has(msg.id)) {
        const p = this.pending.get(msg.id)!;
        this.pending.delete(msg.id);
        if (msg.error) p.rej(new Error(JSON.stringify(msg.error)));
        else p.res(msg.result);
      } else if (msg.method === "Runtime.exceptionThrown") {
        this.errors.push(JSON.stringify(msg.params));
      } else if (msg.method === "Runtime.consoleAPICalled" && msg.params?.type === "error") {
        this.errors.push(JSON.stringify(msg.params.args));
      }
    };
  }

  static async connect(url: string): Promise<CdpClient> {
    const ws = new WebSocket(url);
    await new Promise<void>((res, rej) => {
      ws.onopen = () => res();
      ws.onerror = (e) => rej(e);
    });
    return new CdpClient(ws);
  }

  call(method: string, params: Record<string, any> = {}): Promise<any> {
    const id = this.id++;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evalJs(expr: string): Promise<any> {
    const out = await this.call("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    return out?.result?.value;
  }

  close() {
    this.ws.close();
  }
}

async function main() {
  const port = 4189;
  const serverProc = Bun.spawn(["bun", "run", "src/server.ts"], {
    cwd: WORKBENCH_ROOT,
    env: { ...process.env, PORT: String(port) },
    stdout: "pipe",
    stderr: "pipe",
  });

  // Wait for HTTP server
  for (let i = 0; i < 40; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/api/catalog`);
      if (r.ok) break;
    } catch {}
    await Bun.sleep(100);
  }

  const profileDir = "/tmp/midad-chromium-verify";
  rmSync(profileDir, { recursive: true, force: true });
  const cdpPort = 9231;
  const chromeProc = Bun.spawn(
    [
      "/usr/bin/chromium",
      "--headless=new",
      "--no-sandbox",
      "--enable-webgl",
      "--use-gl=angle",
      "--use-angle=swiftshader-webgl",
      "--enable-unsafe-swiftshader",
      `--remote-debugging-port=${cdpPort}`,
      `--user-data-dir=${profileDir}`,
      "--window-size=1280,1080",
      "about:blank",
    ],
    { stdout: "pipe", stderr: "pipe" }
  );

  let wsUrl = "";
  for (let i = 0; i < 50; i++) {
    try {
      const list = (await fetch(`http://127.0.0.1:${cdpPort}/json/list`).then((r) => r.json())) as any[];
      const page = list.find((t) => t.type === "page");
      if (page?.webSocketDebuggerUrl) {
        wsUrl = page.webSocketDebuggerUrl;
        break;
      }
    } catch {}
    await Bun.sleep(100);
  }
  if (!wsUrl) throw new Error("Failed to connect to headless Chromium CDP");

  const cdp = await CdpClient.connect(wsUrl);
  await cdp.call("Page.enable");
  await cdp.call("Runtime.enable");
  await cdp.call("Emulation.setDeviceMetricsOverride", {
    width: 1280,
    height: 1080,
    deviceScaleFactor: 2,
    mobile: false,
  });

  const telemetryLog: Record<string, any> = {};
  const benchLog: Record<string, any> = {};

  try {
    for (const c of CASES) {
      await cdp.evalJs("window.__midadReady = false");
      await cdp.call("Page.navigate", { url: `http://127.0.0.1:${port}/?${c.query}` });
      let ready = false;
      for (let t = 0; t < 80; t++) {
        await Bun.sleep(100);
        ready = Boolean(await cdp.evalJs("Boolean(window.__midadReady)"));
        if (ready) break;
      }
      if (!ready) {
        const insp = await cdp.evalJs("document.getElementById('wordInspector')?.textContent ?? ''");
        throw new Error(`Timeout waiting for __midadReady on ${c.name}. Inspector=${insp} Errors=${cdp.errors.join(" | ")}`);
      }
      await Bun.sleep(80);

      if (c.name === "42_v5_study_word_tap_ur_tafsir") {
        // Click centered Ayah word on canvas to trigger MMOR + MTRF + Urdu MWBW lookup in inspector
        const box = await cdp.evalJs("(() => { const r = document.getElementById('midadCanvas').getBoundingClientRect(); return { x: r.left + r.width * 0.52, y: r.top + r.height * 0.48 }; })()");
        await cdp.call("Input.dispatchMouseEvent", { type: "mousePressed", x: box.x, y: box.y, button: "left", clickCount: 1 });
        await cdp.call("Input.dispatchMouseEvent", { type: "mouseReleased", x: box.x, y: box.y, button: "left", clickCount: 1 });
        await Bun.sleep(350);
        const inspHtml = String(await cdp.evalJs("document.getElementById('wordInspector')?.innerHTML ?? ''"));
        if (!inspHtml.includes("WBW") && !inspHtml.includes("POS:") && !inspHtml.includes("Tapped empty")) {
          throw new Error(`Expected interactive inspector response on 42_v5_study_word_tap_ur_tafsir, got: ${inspHtml}`);
        }
      }

      const rect = await cdp.evalJs(
        "(() => { const r = document.getElementById('midadCanvas').getBoundingClientRect(); return {x: r.left, y: r.top, w: r.width, h: r.height}; })()"
      );
      const tel = await cdp.evalJs("window.__midadTelemetry ?? null");
      telemetryLog[c.name] = tel;

      const fullShot = c.name === "01_mushaf_dk_madina_v2_p1_paper" || c.name === "42_v5_study_word_tap_ur_tafsir";
      const shot = await cdp.call(
        "Page.captureScreenshot",
        fullShot
          ? { format: "png", captureBeyondViewport: true }
          : {
              format: "png",
              captureBeyondViewport: true,
              clip: {
                x: Math.max(0, rect.x - 8),
                y: Math.max(0, rect.y - 8),
                width: Math.min(1280, rect.w + 16),
                height: rect.h + 16,
                scale: 1,
              },
            }
      );
      const outPath = resolve(SHOTS_DIR, `${c.name}.png`);
      writeFileSync(outPath, Buffer.from(shot.data, "base64"));
      if (c.name.includes("webgl2_slug")) {
        const slugTelemetry = await cdp.evalJs("document.getElementById('tBackend')?.textContent ?? ''");
        if (!String(slugTelemetry).includes("WebGL2 Slug")) {
          throw new Error(`Expected WebGL2 Slug active on ${c.name}, got ${slugTelemetry}`);
        }
        benchLog[c.name] = await cdp.evalJs("window.runMidadBench60()");
      } else if (c.name === "02_mushaf_dk_madina_v2_p42_kursi" || c.name === "14_mushaf_madani_1441_p42") {
        benchLog[c.name] = await cdp.evalJs("window.runMidadBench60()");
      } else if (c.name === "37_v4_ucamera_gpu_zoom_kfqpc_v4") {
        const slugTelemetry = await cdp.evalJs("document.getElementById('tBackend')?.textContent ?? ''");
        if (!String(slugTelemetry).includes("WebGL2 Slug")) {
          throw new Error(`Expected WebGL2 Slug active on ${c.name}, got ${slugTelemetry}`);
        }
        benchLog["37_v4_ucamera_zoom60"] = await cdp.evalJs("window.runMidadZoom60()");
      }
      console.log(`Captured ${c.name}.png (${Math.round(rect.w)}x${Math.round(rect.h)}) dec=${tel?.decodeMs ?? "?"}ms lay=${tel?.layoutMs ?? "?"}ms paint=${tel?.paintMs ?? "?"}ms`);
    }

    writeFileSync(resolve(SHOTS_DIR, "benchmarks.json"), JSON.stringify({ telemetry: telemetryLog, bench60: benchLog }, null, 2));
    console.log("Bench60 summary:", JSON.stringify(benchLog));

    if (cdp.errors.length > 0) {
      throw new Error(`Browser console/runtime errors:\n${cdp.errors.join("\n")}`);
    }
    console.log("ALL VISUAL CHECKS CAPTURED WITH 0 BROWSER ERRORS!");
  } finally {
    cdp.close();
    chromeProc.kill();
    serverProc.kill();
    rmSync(profileDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
