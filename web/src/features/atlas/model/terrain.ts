/** Real terrain for any part of India: elevation tiles → a height grid, with rivers worked out from the heights. */

export type LonLat = [number, number];
export interface Bounds { w: number; s: number; e: number; n: number }
export interface Grid { b: Bounds; nx: number; ny: number; h: Float32Array; river: Float32Array; lo: number; hi: number }

const rad = Math.PI / 180;
const mercX = (lon: number, z: number) => ((lon + 180) / 360) * 256 * 2 ** z;
const mercY = (lat: number, z: number) => ((1 - Math.asinh(Math.tan(lat * rad)) / Math.PI) / 2) * 256 * 2 ** z;

export function kmBetween(a: LonLat, b: LonLat): number {
  const h = Math.sin(((b[1] - a[1]) * rad) / 2) ** 2 + Math.cos(a[1] * rad) * Math.cos(b[1] * rad) * Math.sin(((b[0] - a[0]) * rad) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}

/** A box around the points with `pad` on every side, at least `min` degrees of latitude, not longer than `ratio`:1. */
export function frame(pts: LonLat[], pad: number, min: number, ratio = 1.7): Bounds {
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2, k = Math.cos(cy * rad);
  let hh = Math.max((Math.max(...ys) - Math.min(...ys)) * (0.5 + pad), min / 2);
  let ww = Math.max((Math.max(...xs) - Math.min(...xs)) * k * (0.5 + pad), min / 2); // in latitude-sized degrees
  hh = Math.max(hh, ww / ratio);
  ww = Math.max(ww, hh / ratio);
  return { w: cx - ww / k, e: cx + ww / k, s: cy - hh, n: cy + hh };
}

/** Stops close enough to share one close-up (within `km` of any other in the group). */
export function clusters<T extends { at: LonLat }>(items: T[], km: number): T[][] {
  const out: T[][] = [];
  for (const it of items) {
    const near = out.filter((g) => g.some((o) => kmBetween(o.at, it.at) <= km));
    const merged = [it, ...near.flat()];
    for (const g of near) out.splice(out.indexOf(g), 1);
    out.push(merged);
  }
  return out;
}

async function tile(z: number, x: number, y: number): Promise<Uint8ClampedArray> {
  // The public source is slow at times; one late tile must not cost the whole map.
  let res = await fetch(`/terrain/${z}/${x}/${y}`);
  for (let again = 0; again < 2 && res.status >= 500; again++) res = await fetch(`/terrain/${z}/${x}/${y}`);
  if (!res.ok) throw new Error(`terrain tile ${res.status}`);
  // Pixels are numbers here, not colours: no colour profile or alpha maths may touch them.
  const bmp = await createImageBitmap(await res.blob(), { colorSpaceConversion: "none", premultiplyAlpha: "none" });
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d", { willReadFrequently: true })!;
  g.drawImage(bmp, 0, 0);
  bmp.close();
  return g.getImageData(0, 0, 256, 256).data;
}

/** Heights of single places from the most detailed tiles (about 30 m), for the numbers on the labels. */
export async function pointHeights(points: LonLat[], z = 12): Promise<(number | null)[]> {
  const tiles = new Map<string, Promise<Uint8ClampedArray>>();
  return Promise.all(points.map(async ([lon, lat]) => {
    const X = mercX(lon, z), Y = mercY(lat, z), tx = Math.floor(X / 256), ty = Math.floor(Y / 256), key = `${tx}/${ty}`;
    if (!tiles.has(key)) tiles.set(key, tile(z, tx, ty));
    try {
      const d = await tiles.get(key)!, p = (Math.floor(Y - ty * 256) * 256 + Math.floor(X - tx * 256)) * 4;
      return Math.max(0, Math.round(d[p] * 256 + d[p + 1] + d[p + 2] / 256 - 32768));
    } catch {
      return null;
    }
  }));
}

/** Height grid over `b`, about `cells` points in total. */
export async function loadGrid(b: Bounds, cells = 52_000): Promise<Grid> {
  const k = Math.cos(((b.s + b.n) / 2) * rad), aspect = ((b.e - b.w) * k) / (b.n - b.s);
  const nx = Math.round(Math.sqrt(cells * aspect)), ny = Math.round(Math.sqrt(cells / aspect));
  const z = Math.min(Math.max(Math.round(Math.log2((nx * 1.5 * 360) / (b.e - b.w) / 256)), 4), 12);
  const x0 = Math.floor(mercX(b.w, z) / 256), x1 = Math.floor(mercX(b.e, z) / 256), y0 = Math.floor(mercY(b.n, z) / 256), y1 = Math.floor(mercY(b.s, z) / 256);
  const W = (x1 - x0 + 1) * 256, H = (y1 - y0 + 1) * 256, M = new Float32Array(W * H);
  await Promise.all(Array.from({ length: (x1 - x0 + 1) * (y1 - y0 + 1) }, async (_, i) => {
    const tx = i % (x1 - x0 + 1), ty = Math.floor(i / (x1 - x0 + 1)), d = await tile(z, x0 + tx, y0 + ty);
    for (let y = 0; y < 256; y++) for (let x = 0; x < 256; x++) {
      const p = (y * 256 + x) * 4;
      M[(ty * 256 + y) * W + tx * 256 + x] = d[p] * 256 + d[p + 1] + d[p + 2] / 256 - 32768;
    }
  }));
  const h = new Float32Array(nx * ny), span = Math.max((mercX(b.e, z) - mercX(b.w, z)) / nx, 1), r = Math.max(0, Math.round(span / 2 - 0.5));
  for (let j = 0; j < ny; j++) {
    const Y = mercY(b.n - ((b.n - b.s) * j) / (ny - 1), z) - y0 * 256 - 0.5;
    for (let i = 0; i < nx; i++) {
      const X = mercX(b.w + ((b.e - b.w) * i) / (nx - 1), z) - x0 * 256 - 0.5;
      let sum = 0, n = 0;
      for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
        const px = Math.min(Math.max(X + dx, 0), W - 1.01), py = Math.min(Math.max(Y + dy, 0), H - 1.01), a = px | 0, c = py | 0, f = px - a, g = py - c, q = c * W + a;
        sum += (M[q] * (1 - f) + M[q + 1] * f) * (1 - g) + (M[q + W] * (1 - f) + M[q + W + 1] * f) * g;
        n++;
      }
      h[j * nx + i] = sum / n;
    }
  }
  const land = Float32Array.from(h).filter((v) => v > 0).sort();
  const at = (p: number) => land[Math.min(Math.floor(land.length * p), land.length - 1)] ?? 0;
  return { b, nx, ny, h, river: rivers(h, nx, ny), lo: at(0.02), hi: at(0.985) };
}

/** 0–1 river strength per cell: water is followed downhill from every cell (priority flood), so rivers run where they
 *  really do, in the valleys of this terrain. Flat plains get only their largest rivers. */
export function rivers(h: ArrayLike<number>, nx: number, ny: number): Float32Array {
  const n = nx * ny, fill = Float32Array.from(h), seen = new Uint8Array(n), parent = new Int32Array(n).fill(-1), order = new Int32Array(n);
  const heap = new Int32Array(n + 1);
  let size = 0, done = 0;
  const push = (c: number) => {
    let i = size++;
    while (i > 0) { const p = (i - 1) >> 1; if (fill[heap[p]] <= fill[c]) break; heap[i] = heap[p]; i = p; }
    heap[i] = c;
  };
  const pop = () => {
    const top = heap[0], last = heap[--size];
    let i = 0;
    for (;;) { let c = 2 * i + 1; if (c >= size) break; if (c + 1 < size && fill[heap[c + 1]] < fill[heap[c]]) c++; if (fill[heap[c]] >= fill[last]) break; heap[i] = heap[c]; i = c; }
    heap[i] = last;
    return top;
  };
  for (let c = 0; c < n; c++) { const i = c % nx, j = (c / nx) | 0; if (!i || !j || i === nx - 1 || j === ny - 1) { seen[c] = 1; push(c); } }
  while (size) {
    const c = pop(), ci = c % nx, cj = (c / nx) | 0;
    order[done++] = c;
    for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
      const i = ci + di, j = cj + dj;
      if (i < 0 || j < 0 || i >= nx || j >= ny) continue;
      const q = j * nx + i;
      if (seen[q]) continue;
      seen[q] = 1; parent[q] = c; fill[q] = Math.max(fill[q], fill[c] + 1e-3); push(q);
    }
  }
  const flow = new Float32Array(n).fill(1);
  for (let k = done - 1; k >= 0; k--) { const c = order[k]; if (parent[c] >= 0) flow[parent[c]] += flow[c]; }
  const t = Float32Array.from(flow).sort()[Math.floor(n * 0.975)], top = Math.log(flow.reduce((a, b) => Math.max(a, b), 1) / t) || 1;
  let r = flow.map((f, c) => (f > t && h[c] > 0 ? 0.35 + (0.65 * Math.log(f / t)) / top : 0));
  for (let pass = 0; pass < 2; pass++) r = r.map((v, c) => {
    const i = c % nx, j = (c / nx) | 0;
    if (!i || !j || i === nx - 1 || j === ny - 1) return v;
    return (v * 4 + (r[c - 1] + r[c + 1] + r[c - nx] + r[c + nx]) * 2 + r[c - nx - 1] + r[c - nx + 1] + r[c + nx - 1] + r[c + nx + 1]) / 16;
  });
  return r;
}

export function heightAt(g: Grid, [lon, lat]: LonLat): number {
  const X = Math.min(Math.max(((lon - g.b.w) / (g.b.e - g.b.w)) * (g.nx - 1), 0), g.nx - 1.01), Y = Math.min(Math.max(((g.b.n - lat) / (g.b.n - g.b.s)) * (g.ny - 1), 0), g.ny - 1.01);
  const i = X | 0, j = Y | 0, f = X - i, k = Y - j, c = j * g.nx + i;
  return (g.h[c] * (1 - f) + g.h[c + 1] * f) * (1 - k) + (g.h[c + g.nx] * (1 - f) + g.h[c + g.nx + 1] * f) * k;
}

/** Roughly where snow lies that month (m). Only the Himalaya has any. */
export function snowline(lat: number, month: number): number {
  if (lat < 27) return 99_999;
  const winter = [12, 1, 2, 3].includes(month) ? 2750 : [4, 11].includes(month) ? 3500 : [5, 10].includes(month) ? 4200 : 4900;
  return lat < 28.8 ? winter + 700 : winter; // Sikkim and Arunachal are further south, and warmer
}
