// Enforces the architecture rules (fails CI instead of relying on a convention doc):
//   1. src/features/<a> must not import src/features/<b>  → move shared code to src/shared
//   2. src/shared must not import from src/features        → shared stays feature-agnostic
//   3. no barrel files (index.ts re-exports)               → import from the source module
// Dependency-free on purpose (keeps the dependency count low).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";

const SRC = resolve(import.meta.dirname, "..", "src");
const IMPORT_RE = /(?:import|export)\s[^'"]*?from\s*['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)/g;

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : /\.(ts|tsx)$/.test(name) ? [p] : [];
  });
}

function area(file) {
  const parts = relative(SRC, file).split(sep);
  if (parts[0] === "features") return `features/${parts[1]}`;
  return parts[0]; // app | shared
}

function resolveSpec(file, spec) {
  if (spec.startsWith("@/")) return join(SRC, spec.slice(2));
  if (spec.startsWith(".")) return resolve(dirname(file), spec);
  return null; // package import
}

const errors = [];
for (const file of walk(SRC)) {
  const rel = relative(SRC, file);
  if (/(^|\/)index\.tsx?$/.test(rel)) errors.push(`${rel}: barrel/index files are not allowed — import from the source module`);
  const from = area(file);
  const code = readFileSync(file, "utf8");
  for (const m of code.matchAll(IMPORT_RE)) {
    const spec = m[1] ?? m[2];
    const target = resolveSpec(file, spec);
    if (!target) continue;
    const to = area(target);
    if (from.startsWith("features/") && to.startsWith("features/") && to !== from) {
      errors.push(`${rel}: imports ${spec} — features must not import each other; move it to src/shared`);
    }
    if (from === "shared" && to.startsWith("features/")) {
      errors.push(`${rel}: imports ${spec} — src/shared must not depend on a feature`);
    }
  }
}

if (errors.length) {
  console.error(`✗ ${errors.length} architecture violation(s):\n  ` + errors.join("\n  "));
  process.exit(1);
}
console.log("✓ module boundaries OK");
