// Per-route JS budget (brotli), measured from the production build. Fails when exceeded,
// so bundle size can't regress one dependency at a time. Run after `next build`.
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { brotliCompressSync } from "node:zlib";

const NEXT = resolve(import.meta.dirname, "..", ".next-build");
const BUDGET_KB = {
  "/page": 110,         // landing steps
  "/plan/page": 115,    // stop-by-stop form
  "/p/[slug]/atlas/page": 126, // three.js (about 130 kB more) is code-split and loads after the page is up
  "/p/[slug]/page": 120 // plan page, 94.5 kB at first build (the Leaflet map is code-split and loads on demand)
};

const manifestPath = join(NEXT, "app-build-manifest.json");
if (!existsSync(manifestPath)) {
  console.error("✗ .next-build/app-build-manifest.json not found — run `npm run build` first");
  process.exit(1);
}
const pages = JSON.parse(readFileSync(manifestPath, "utf8")).pages;
const size = (f) => brotliCompressSync(readFileSync(join(NEXT, f))).length;

let failed = false;
for (const [route, budget] of Object.entries(BUDGET_KB)) {
  const layout = pages["/layout"] ?? [];
  const files = [...new Set([...layout, ...(pages[route] ?? [])])].filter((f) => f.endsWith(".js"));
  if (!files.length) {
    console.error(`✗ ${route}: not found in build manifest`);
    failed = true;
    continue;
  }
  const kb = files.reduce((s, f) => s + size(f), 0) / 1024;
  const ok = kb <= budget;
  failed ||= !ok;
  console.log(`${ok ? "✓" : "✗"} ${route.padEnd(18)} ${kb.toFixed(1).padStart(6)} kB br  (budget ${budget} kB)`);
}
process.exit(failed ? 1 : 0);
