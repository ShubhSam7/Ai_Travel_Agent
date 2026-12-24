/** The terrain as stacked sheets: one flat sheet per height, cut along its contour line, like a card model of the land. */

const STEPS = [5, 10, 20, 25, 50, 100, 150, 200, 250, 400, 500];
// On a map running from the plains to the Himalaya, even steps would leave the plains blank.
const TALL = [100, 200, 300, 450, 650, 900, 1200, 1600, 2000, 2500, 3000, 3500, 4000, 4600, 5200, 5800, 6500];

/** Heights (m) to cut at, lowest first. The base plate below them (the sea, on a coast) is not included. */
export function levels(lo: number, hi: number, about = 14, coast = false): number[] {
  const from = Math.max(lo, 0), span = Math.max(hi - from, 1);
  const cuts = span > 2600 && from < 700 ? TALL : (() => { const s = STEPS.find((x) => span / x <= about) ?? 500; return Array.from({ length: Math.ceil(hi / s) + 1 }, (_, i) => i * s); })();
  const out = cuts.filter((c) => c > from && c < hi);
  return coast ? [1, ...out] : out; // the coast is a cut of its own
}

/** Averages each height with its neighbours, so the sheets are cut in calm curves and not around every boulder. */
export function soften(h: Float32Array, nx: number, ny: number, passes = 2): Float32Array {
  let a = h;
  for (let p = 0; p < passes; p++) {
    const b = new Float32Array(a);
    for (let j = 1; j < ny - 1; j++) for (let i = 1; i < nx - 1; i++) {
      const c = j * nx + i;
      b[c] = (a[c] * 4 + (a[c - 1] + a[c + 1] + a[c - nx] + a[c + nx]) * 2 + a[c - nx - 1] + a[c - nx + 1] + a[c + nx - 1] + a[c + nx + 1]) / 16;
    }
    a = b;
  }
  return a;
}

/** One sheet, in grid coordinates: `top` is triangles (x, z), `rim` is wall pieces (x, z, x, z) with the land on the left.
 *  The edge of the map counts as below the cut, so every sheet is closed. */
export function sheet(h: ArrayLike<number>, nx: number, ny: number, cut: number): { top: number[]; rim: number[] } {
  const top: number[] = [], rim: number[] = [];
  const at = (i: number, j: number) => (i <= 0 || j <= 0 || i >= nx - 1 || j >= ny - 1 ? cut - 1e6 : h[j * nx + i] - cut);
  const di = [0, 0, 1, 1], dj = [0, 1, 1, 0]; // around a cell, counter-clockwise seen from above
  for (let j = 0; j < ny - 1; j++) {
    let run = -1;
    const close = (i: number) => { if (run >= 0) { top.push(run, j, run, j + 1, i, j + 1, run, j, i, j + 1, i, j); run = -1; } };
    for (let i = 0; i < nx - 1; i++) {
      const v = di.map((d, k) => at(i + d, j + dj[k]));
      const inside = v.filter((x) => x >= 0).length;
      if (inside === 4) { if (run < 0) run = i; continue; } // whole cells join into one long strip
      close(i);
      if (!inside) continue;
      const poly: number[] = [];
      let out: [number, number] | null = null, first: [number, number] | null = null;
      for (let k = 0; k < 4; k++) {
        const n = (k + 1) % 4, a = v[k], b = v[n];
        if (a >= 0) poly.push(i + di[k], j + dj[k]);
        if (a >= 0 === b >= 0) continue;
        const t = a / (a - b), p: [number, number] = [i + di[k] + (di[n] - di[k]) * t, j + dj[k] + (dj[n] - dj[k]) * t];
        poly.push(...p);
        if (a >= 0) out = p;
        else if (out) { rim.push(...out, ...p); out = null; } else first = p;
      }
      if (out && first) rim.push(...out, ...first);
      for (let k = 2; k < poly.length / 2; k++) top.push(poly[0], poly[1], poly[2 * k - 2], poly[2 * k - 1], poly[2 * k], poly[2 * k + 1]);
    }
    close(nx - 1);
  }
  return { top, rim };
}
