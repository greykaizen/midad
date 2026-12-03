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
};

let cachedAppBundle: { js: string; builtAt: number } | null = null;

async function buildAppJs(): Promise<string> {
  const srcPath = resolve(WORKBENCH_ROOT, "src/app.ts");
  const mtime = statSync(srcPath).mtimeMs;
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
        const proc = Bun.spawnSync(
          ["uv", "run", "python", "-c", `from pathlib import Path; from midad_compile.slug_packer import compile_slg1_for_pack_dir; print(compile_slg1_for_pack_dir(Path(${JSON.stringify(packDir)})))`],
          { cwd: resolve(REPO_ROOT, "midad-compile") }
        );
        if (proc.exitCode !== 0 || !existsSync(slgFile)) {
          return new Response(Buffer.from(proc.stderr).toString() || "SLG1 compile failed", { status: 500 });
        }
      }
      return new Response(Bun.file(slgFile), {
        headers: { "Content-Type": "application/octet-stream", "Cache-Control": "no-store" },
      });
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
