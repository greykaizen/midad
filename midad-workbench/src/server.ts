import { existsSync, statSync } from "fs";
import { extname, join, resolve } from "path";

const WORKBENCH_ROOT = resolve(import.meta.dir, "..");
const REPO_ROOT = resolve(WORKBENCH_ROOT, "..");
const MIDAD_JS_DIR = resolve(
  REPO_ROOT,
  "midad-core/build/compileSync/js/main/productionLibrary/kotlin"
);
const PACKS_DIR = resolve(REPO_ROOT, "packs");
const ASSETS_DIR = resolve(REPO_ROOT, "assets");
const PUBLIC_DIR = resolve(WORKBENCH_ROOT, "public");
const PORT = Number(process.env.PORT ?? "4180");

const MIME_MAP: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".midad": "application/octet-stream",
  ".mpage": "application/octet-stream",
  ".mst1": "application/octet-stream",
  ".mst2": "application/octet-stream",
  ".mjuz": "application/octet-stream",
  ".qvp": "application/octet-stream",
  ".qvo2": "application/octet-stream",
  ".mat1": "application/octet-stream",
  ".mrm1": "application/octet-stream",
  ".slg1": "application/octet-stream",
  ".wasm": "application/wasm",
  ".zdict": "application/octet-stream",
  ".matx": "application/octet-stream",
  ".mwbw": "application/octet-stream",
  ".mblk": "application/octet-stream",
  ".mmor": "application/octet-stream",
  ".mtrf": "application/octet-stream",
  ".qvo3": "application/octet-stream",
};

let cachedAppBundle: { js: string; builtAt: number } | null = null;

async function buildAppJs(): Promise<string> {
  const srcPath = resolve(WORKBENCH_ROOT, "src/app.ts");
  const slugPath = resolve(WORKBENCH_ROOT, "src/slug_renderer.ts");
  const c2dPath = resolve(WORKBENCH_ROOT, "src/cached_2d_renderer.ts");
  const mtime = Math.max(
    statSync(srcPath).mtimeMs,
    existsSync(slugPath) ? statSync(slugPath).mtimeMs : 0,
    existsSync(c2dPath) ? statSync(c2dPath).mtimeMs : 0
  );
  if (cachedAppBundle && cachedAppBundle.builtAt >= mtime) {
    return cachedAppBundle.js;
  }
  const result = await Bun.build({
    entrypoints: [srcPath],
    target: "browser",
    format: "esm",
    external: ["/midad-js/*"],
    minify: false,
  });
  if (!result.success) {
    throw new Error(result.logs.map((l) => l.message).join("\n"));
  }
  const js = await result.outputs[0].text();
  cachedAppBundle = { js, builtAt: mtime };
  return js;
}

function serveStaticUnder(baseDir: string, relPath: string): Response {
  const cleanRel = relPath.replace(/^\/+/, "");
  const full = resolve(baseDir, cleanRel);
  if (!full.startsWith(baseDir) || !existsSync(full) || statSync(full).isDirectory()) {
    return new Response("Not Found", { status: 404 });
  }
  const ext = extname(full);
  return new Response(Bun.file(full), {
    headers: {
      "Content-Type": MIME_MAP[ext] ?? "application/octet-stream",
      "Cache-Control": "no-store",
    },
  });
}

const server = Bun.serve({
  hostname: "127.0.0.1",
  port: PORT,
  async fetch(req) {
    const url = new URL(req.url);
    const p = url.pathname;

    if (p === "/" || p === "/index.html") {
      return serveStaticUnder(PUBLIC_DIR, "index.html");
    }
    if (p === "/app.js") {
      try {
        const js = await buildAppJs();
        return new Response(js, {
          headers: { "Content-Type": "application/javascript; charset=utf-8", "Cache-Control": "no-store" },
        });
      } catch (err) {
        return new Response(String(err), { status: 500 });
      }
    }
    if (p === "/api/catalog") {
      const catPath = join(PACKS_DIR, "catalog.json");
      const catalog = existsSync(catPath) ? await Bun.file(catPath).json() : { ayah: [], mushaf: [], ornaments: null };
      const fullQvpDir = join(ASSETS_DIR, "qvp_external", "full_pages");
      const qvpSamples = existsSync(join(fullQvpDir, "001.qvp"))
        ? ["001", "002", "003", "042", "255", "604"]
        : ["001", "002", "042"].filter((x) => existsSync(join(ASSETS_DIR, "qvp_external", `${x}.qvp`)));
      return Response.json({ ...catalog, qvpSamples });
    }
    if (p === "/api/slg1") {
      const relPackDir = (url.searchParams.get("dir") ?? "").replace(/^\/+/, "");
      const packDir = resolve(PACKS_DIR, relPackDir);
      if (!packDir.startsWith(PACKS_DIR) || !existsSync(join(packDir, "glyphs.midad"))) {
        return new Response("Pack not found", { status: 404 });
      }
      const slgFile = join(packDir, "glyphs.slg1");
      if (!existsSync(slgFile)) {
        return new Response("Prebuilt SLG1 not present; client builds compact SLG1 in-memory", { status: 404 });
      }
      return new Response(Bun.file(slgFile), {
        headers: { "Content-Type": "application/octet-stream", "Cache-Control": "no-store" },
      });
    }
    if (p === "/zstd.wasm") {
      return serveStaticUnder(
        resolve(WORKBENCH_ROOT, "node_modules/@bokuweb/zstd-wasm/dist/esm"),
        "zstd.wasm"
      );
    }
    if (p === "/midad_rt.wasm") {
      return serveStaticUnder(PUBLIC_DIR, "midad_rt.wasm");
    }
    if (p.startsWith("/midad-js/")) {
      return serveStaticUnder(MIDAD_JS_DIR, p.slice("/midad-js/".length));
    }
    if (p.startsWith("/packs/")) {
      return serveStaticUnder(PACKS_DIR, p.slice("/packs/".length));
    }
    if (p.startsWith("/assets/")) {
      return serveStaticUnder(ASSETS_DIR, p.slice("/assets/".length));
    }
    return new Response("Not Found", { status: 404 });
  },
});

console.log(`MIDAD Workbench listening on http://127.0.0.1:${server.port}`);
