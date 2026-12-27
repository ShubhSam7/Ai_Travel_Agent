import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import type { Theme } from "@/shared/ui/theme";
import type { Segment, TripNode } from "../model/nodes";
import { levels, sheet, soften } from "../model/layers";
import { clusters, frame, heightAt, loadGrid, snowline, type Grid, type LonLat } from "../model/terrain";

/** The 3D atlas: one wide world for the whole route and a close-up of each valley or town, drawn with plain three.js. */

type RouteMode = "train" | "road" | "flight" | "walk";
interface Palette { bg: string; ramp: string[]; snow: string; river: string; sea: string; edge: string; shade: string; tree: string; train: string; road: string; flight: string; walk: string }
const THEMES: Record<Theme, Palette> = {
  dark: { bg: "#0B101B", ramp: ["#3D568C", "#48639C", "#5974A8", "#7A8FBB", "#A3B2D2"], snow: "#D3DCF2", river: "#2C86B5", sea: "#0B2133", edge: "#F2F5FF", shade: "#33457F", tree: "#3B7F7A", road: "#67E8F9", train: "#38BDF8", flight: "#818CF8", walk: "#CBD5E1" },
  light: { bg: "#F6F8FB", ramp: ["#DCE6E2", "#D3E0D6", "#DDDDCB", "#DAD3C6", "#E4E2E0"], snow: "#F7F9FE", river: "#4F86D9", sea: "#D3E3F4", edge: "#FFFFFF", shade: "#8E9BBC", tree: "#4C8076", road: "#0E7490", train: "#1D4ED8", flight: "#6366F1", walk: "#475569" },
};
const PLATE = 0.12; // thickness of the base the sheets stand on
const RAMP = ["r0", "r1", "r2", "r3", "r4"] as const;

export interface Placed { id: string; x: number; y: number; visible: boolean }
export interface Free { left: number; top: number; right: number; bottom: number } // px of the canvas covered by panels
interface World { name: string; grid: Grid; group: THREE.Group; routes: THREE.Group; size: number; rise: { value: number }; p3: (p: LonLat, lift?: number) => THREE.Vector3; inside: (p: LonLat, m?: number) => boolean; ids: Set<string>; trees?: THREE.MeshLambertMaterial; dispose: () => void }
type Tube = THREE.Mesh<THREE.TubeGeometry, THREE.ShaderMaterial>;

export interface Atlas {
  setPlan(nodes: TripNode[], segments: Segment[], month: number): Promise<void>;
  go(id: string, ms?: number): Promise<void>;
  drawRoute(): void;
  setTheme(t: Theme): void;
  setFree(f: Free): void;
  zoom(k: number): void;
  start(): void;
  stop(): void;
  dispose(): void;
}

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);

export function createAtlas(canvas: HTMLCanvasElement, opts: {
  theme: Theme; reduced: boolean; onGrab: () => void; onVeil: (on: boolean) => void; onFrame: (m: Placed[], world: string) => void;
}): Atlas {
  THREE.ColorManagement.enabled = false;
  const gl = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
  gl.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  gl.outputColorSpace = THREE.LinearSRGBColorSpace;
  const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(34, 1, 0.05, 160), ctl = new OrbitControls(cam, canvas);
  Object.assign(ctl, { enableDamping: true, dampingFactor: 0.07, minDistance: 1.6, maxDistance: 60, maxPolarAngle: 1.32, minPolarAngle: 0.2, rotateSpeed: 0.5, zoomSpeed: 0.7, panSpeed: 0.6 });
  scene.add(new THREE.AmbientLight(0xffffff, 2.3));
  const sun = new THREE.DirectionalLight(0xffffff, 2.6);
  sun.position.set(-5, 6, -5);
  scene.add(sun);

  const col = (hex: string) => new THREE.Color(hex);
  const uni = {
    bg: { value: col(THEMES[opts.theme].bg) }, r0: { value: col("#000") }, r1: { value: col("#000") }, r2: { value: col("#000") }, r3: { value: col("#000") }, r4: { value: col("#000") },
    snow: { value: col("#000") }, river: { value: col("#000") }, sea: { value: col("#000") }, edge: { value: col("#000") }, shade: { value: col("#000") },
  };
  let theme: Theme = opts.theme, from: Palette | null = null, fade = 1;
  let worlds: World[] = [], cur: World | null = null, tubes: Tube[] = [], nodes: TripNode[] = [], segs: Segment[] = [], month = 1, gen = 0;
  let markers: { id: string; world: World; p: THREE.Vector3; ring: THREE.MeshBasicMaterial; gateway: boolean }[] = [];
  let free: Free = { left: 0, top: 0, right: 0, bottom: 0 }, flight: { p0: THREE.Vector3; t0: THREE.Vector3; p1: THREE.Vector3; t1: THREE.Vector3; at: number; ms: number } | null = null;
  let drawn = 1, drawStart = 0, live = false, last = 0, selected = "overview";
  const pending = new Map<string, Promise<World>>();

  // ---------------------------------------------------------------- terrain
  /** The land as stacked sheets, each cut along its own contour, with the shadow it throws on the sheets below. */
  function buildWorld(name: string, raw: Grid, ids: string[]): World {
    const grid = { ...raw, h: soften(raw.h, raw.nx, raw.ny) }, { b, nx, ny, h, river } = grid, wide = name === "route", lat = (b.s + b.n) / 2, k = Math.cos((lat * Math.PI) / 180);
    const kmX = (b.e - b.w) * 111.32 * k, kmY = (b.n - b.s) * 111.32, unit = 15 / Math.max(kmX, kmY), size = kmX * unit, depth = kmY * unit;
    // Heights are exaggerated so relief reads at this scale: a lot on the wide map, little close up.
    const relief = Math.max((grid.hi - grid.lo) / 1000, 0.05), up = Math.min(Math.max((wide ? 1.3 : 2.4) / (relief * unit), wide ? 2 : 1), wide ? 24 : 5) * unit / 1000;
    const coast = h.reduce((n, m) => n + (m <= 0 ? 1 : 0), 0) > h.length * 0.004, floor = coast ? 0 : Math.max(grid.lo, 0), y = (m: number) => (Math.max(m, 0) - floor) * up, dx = size / (nx - 1), dz = depth / (ny - 1);
    const cuts = levels(floor, h.reduce((p, c) => Math.max(p, c), 0), wide ? 12 : 22, coast), pos: number[] = [], nor: number[] = [], lvl: number[] = [];
    const X = (i: number) => i * dx - size / 2, Z = (j: number) => j * dz - depth / 2;
    for (let c = cuts.length - 1; c >= 0; c--) { // highest first: what they hide is then never shaded
      const { top, rim } = sheet(h, nx, ny, cuts[c]), yy = y(cuts[c]), under = c ? y(cuts[c - 1]) : -PLATE, next = cuts[c + 1] ?? 1e5;
      for (let q = 0; q < top.length; q += 2) { pos.push(X(top[q]), yy, Z(top[q + 1])); nor.push(0, 1, 0); lvl.push(cuts[c], next, c); }
      for (let q = 0; q < rim.length; q += 4) {
        const x0 = X(rim[q]), z0 = Z(rim[q + 1]), x1 = X(rim[q + 2]), z1 = Z(rim[q + 3]), l = Math.hypot(x1 - x0, z1 - z0) || 1, n = [-(z1 - z0) / l, 0, (x1 - x0) / l];
        pos.push(x0, yy, z0, x0, under, z0, x1, under, z1, x0, yy, z0, x1, under, z1, x1, yy, z1);
        for (let v = 0; v < 6; v++) { nor.push(...n); lvl.push(cuts[c], next, c); }
      }
    }
    const [x1, z1] = [size / 2 - dx, depth / 2 - dz];
    for (const [x, z] of [[-x1, -z1], [-x1, z1], [x1, z1], [-x1, -z1], [x1, z1], [x1, -z1]]) { pos.push(x, -PLATE, z); nor.push(0, 1, 0); lvl.push(floor, cuts[0] ?? 1e5, -1); }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
    geo.setAttribute("lvl", new THREE.Float32BufferAttribute(lvl, 3));
    const half = new Uint16Array(nx * ny * 2);
    for (let c = 0; c < nx * ny; c++) { half[c * 2] = THREE.DataUtils.toHalfFloat(h[c]); half[c * 2 + 1] = THREE.DataUtils.toHalfFloat(river[c]); }
    const land = new THREE.DataTexture(half, nx, ny, THREE.RGFormat, THREE.HalfFloatType);
    Object.assign(land, { minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, needsUpdate: true });
    const rise = { value: 1 };
    const mat = new THREE.ShaderMaterial({
      side: THREE.DoubleSide,
      uniforms: { ...uni, land: { value: land }, rise, count: { value: cuts.length }, lo: { value: grid.lo }, hi: { value: Math.max(grid.hi, grid.lo + (wide ? 900 : 350)) }, up: { value: up }, floorM: { value: floor }, coast: { value: coast ? 1 : 0 }, snowAt: { value: snowline(lat, month) + (wide ? 550 : 0) },
        wide: { value: wide ? new THREE.Vector3(0.2, 0.62, 0.6) : new THREE.Vector3(0.1, 0.5, 0.85) }, extent: { value: new THREE.Vector2(size, depth) }, grid: { value: new THREE.Vector2(nx, ny) } },
      vertexShader: `attribute vec3 lvl; uniform float rise,count; varying vec3 vL,vN,vP;
        void main(){ vL=lvl; vN=normal; vP=position; vec3 p=position;
          float t=clamp(rise*2.-max(lvl.z,0.)/max(count,1.),0.,1.); p.y+=pow(1.-t,3.)*(1.2+max(lvl.z,0.)*.22); // the sheets settle one after another
          gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.); }`,
      fragmentShader: `varying vec3 vL,vN,vP; uniform sampler2D land; uniform vec3 r0,r1,r2,r3,r4,snow,river,sea,edge,shade,wide; uniform float lo,hi,up,floorM,coast,snowAt; uniform vec2 extent,grid;
        vec2 at(vec2 xz){ return texture2D(land,((xz/extent+.5)*(grid-1.)+.5)/grid).rg; }
        float yOf(float m){ return (max(m,0.)-floorM)*up; }
        void main(){
          vec2 e=at(vP.xz); float t=clamp((vL.x-lo)/(hi-lo),0.,1.);
          vec3 c=t<.25?mix(r0,r1,t*4.):t<.5?mix(r1,r2,(t-.25)*4.):t<.75?mix(r2,r3,(t-.5)*4.):mix(r3,r4,(t-.75)*4.);
          c=mix(c,snow,smoothstep(snowAt-150.,snowAt+350.,vL.x)*.8*(.55+.45*t));
          vec2 sun=normalize(vec2(-.86,.34)); float slope=.7;
          float dark=0., d=.04;
          for(int i=0;i<9;i++){ // walk towards the sun: does a higher sheet stand in the way?
            float m=at(vP.xz+sun*d).r, top=yOf(m)-(yOf(vL.y)-yOf(vL.x))*.5;
            dark=max(dark,smoothstep(vL.y-(vL.y-vL.x)*.04,vL.y+(vL.y-vL.x)*.04,m)*smoothstep(0.,.07+d*.22,max(top,min(yOf(vL.y),yOf(m)))-vP.y-d*slope)*(1.-d*.35));
            d*=1.45;
          }
          float lit=1.-dark;
          if(vN.y>.5){
            float gap=max(vL.y-vL.x,1.), px=max(fwidth(e.r),1e-3);
            float foot=smoothstep(.72,1.,(e.r-vL.x)/gap);                 // darker where the next sheet rests
            float lip=1.-smoothstep(.6,2.2,(e.r-vL.x)/px);                // the cut edge catches the light
            c=mix(c,river,smoothstep(wide.x,wide.y,e.g)*wide.z);
            c=mix(c,sea,coast*step(vL.z,-.5));
            c*=mix(shade,vec3(1.04),.12+.88*lit*(1.-.38*foot));
            c=mix(c,edge,lip*.38*(.35+.65*lit)*step(1.,vL.z+1.));
          } else {
            float key=max(dot(vN.xz,sun),0.);
            float h=clamp((vP.y-yOf(vL.x))/max(yOf(vL.y)-yOf(vL.x),.02)+1.,0.,1.); // darker towards its foot
            c*=mix(shade*.72,vec3(.98),(.16+.7*key*lit)*(.6+.4*h)+.1*h);
          }
          gl_FragColor=vec4(c,1.); }`,
    });
    const group = new THREE.Group(), routes = new THREE.Group();
    group.add(new THREE.Mesh(geo, mat), routes);
    group.visible = false;
    scene.add(group);
    const p3 = (p: LonLat, lift = 0) => new THREE.Vector3(((p[0] - (b.w + b.e) / 2) / (b.e - b.w)) * size, y(heightAt(grid, p)) + lift, ((lat - p[1]) / (b.n - b.s)) * depth);
    const mx = (b.e - b.w), my = (b.n - b.s);
    const onSheet = (m: number) => y(cuts.findLast((c) => c <= m) ?? floor);
    const trees = wide ? undefined : plant(grid, group, { dx, dz, size, depth, y: onSheet, lat, lon: (b.w + b.e) / 2 });
    return { name, grid, group, routes, size, p3, rise, ids: new Set(ids), trees,
      inside: (p, m = 0.03) => p[0] > b.w + mx * m && p[0] < b.e - mx * m && p[1] > b.s + my * m && p[1] < b.n - my * m,
      dispose: () => { geo.dispose(); mat.dispose(); land.dispose(); group.traverse((o) => { if (o instanceof THREE.Mesh) { o.geometry.dispose(); (o.material as THREE.Material).dispose(); } }); scene.remove(group); } };
  }

  /** Small stylised trees where forest can grow: Himalayan slopes, or the greener hills further south. */
  function plant(g: Grid, group: THREE.Group, w: { dx: number; dz: number; size: number; depth: number; y: (m: number) => number; lat: number; lon: number }) {
    const north = w.lat > 27, desert = w.lat > 23 && w.lat < 30.5 && w.lon < 75.5, [lo, hi] = north ? [1300, 3100] : [320, 2300];
    if (desert) return undefined;
    const spots: [number, number, number, number][] = [], max = north ? 4200 : 1900;
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let n = 0; n < max * 10 && spots.length < max; n++) {
      const i = 6 + Math.floor(rnd() * (g.nx - 12)), j = 6 + Math.floor(rnd() * (g.ny - 12)), c = j * g.nx + i, h = g.h[c];
      if (h < lo || h > hi || g.river[c] > 0.08 || Math.max(Math.abs(i / g.nx - 0.5), Math.abs(j / g.ny - 0.5)) > 0.4) continue;
      if (Math.sin(i * 0.13 + 2) * Math.cos(j * 0.11) + Math.sin(i * 0.05 + j * 0.07) < rnd() * 1.3 - 0.25) continue;
      spots.push([(i + rnd()) * w.dx - w.size / 2, w.y(h), (j + rnd()) * w.dz - w.depth / 2, 0.6 + rnd() * 0.8]);
    }
    if (!spots.length) return undefined;
    const cone = new THREE.ConeGeometry(north ? 0.034 : 0.042, north ? 0.13 : 0.085, 5), mat = new THREE.MeshLambertMaterial({ color: THEMES[theme].tree }), m = new THREE.Matrix4();
    cone.translate(0, north ? 0.06 : 0.04, 0);
    const mesh = new THREE.InstancedMesh(cone, mat, spots.length);
    spots.forEach(([x, yy, z, s], i) => mesh.setMatrixAt(i, m.makeScale(s, s, s).setPosition(x, yy - 0.01, z)));
    group.add(mesh);
    return mat;
  }

  // ---------------------------------------------------------------- routes and markers
  const modeOf = (m: Segment["mode"]): RouteMode => (m === "train" || m === "flight" || m === "walk" ? m : "road");
  function tube(pts: THREE.Vector3[], r: number, mode: RouteMode, order: number): Tube {
    const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal"), len = curve.getLength();
    const g = new THREE.TubeGeometry(curve, Math.min(Math.max(pts.length * 2, 60), 700), r, 6, false);
    const m = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false,
      uniforms: { col: { value: col(THEMES[theme][mode]) }, draw: { value: 1 }, on: { value: 1 }, dash: { value: mode === "road" ? len / (r * 15) : mode === "walk" ? len / (r * 7) : 0 }, gap: { value: mode === "walk" ? 0.4 : 0.62 }, time: { value: 0 }, seen: { value: 1 } },
      vertexShader: "varying float u; void main(){ u=uv.x; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); gl_Position.z-=.0016*gl_Position.w; }",
      fragmentShader: "varying float u; uniform vec3 col; uniform float draw,on,dash,gap,time,seen; void main(){ if(u>draw) discard; if(dash>0.&&fract(u*dash)>gap) discard; float glow=smoothstep(.06,0.,abs(fract(time*.12)-u))*on; gl_FragColor=vec4(mix(col,vec3(1.),glow*.55),mix(.34,1.,on)*seen); }",
    });
    const mesh = new THREE.Mesh(g, m) as Tube;
    mesh.renderOrder = 3;
    // Where a ridge hides the line, it still shows faintly, so the route never breaks up.
    const behind = m.clone();
    behind.uniforms = { ...m.uniforms, seen: { value: 0.5 } };
    behind.depthFunc = THREE.GreaterDepth;
    const ghost = new THREE.Mesh(g, behind);
    ghost.renderOrder = 2;
    mesh.add(ghost);
    mesh.userData = { mode, order, count: segs.length };
    return mesh;
  }

  /** Where a segment runs: the real road, or a gentle curve for trains and a straight hop for anything without a line. */
  function lineOf(s: Segment): LonLat[] {
    if (s.path && s.path.length > 1) return s.path;
    const [A, B] = [s.a!, s.b!], bow = s.mode === "train" ? 0.035 : 0, N = 46;
    return Array.from({ length: N + 1 }, (_, i) => { const t = i / N, k = Math.sin(Math.PI * t) * bow; return [A[0] + (B[0] - A[0]) * t - (B[1] - A[1]) * k, A[1] + (B[1] - A[1]) * t + (B[0] - A[0]) * k]; });
  }

  /** Rides over the steps in one calm line: lifted to the highest ground nearby, then averaged. */
  function calm(pts: THREE.Vector3[], n = 4): THREE.Vector3[] {
    const near = (ys: number[], i: number) => ys.slice(Math.max(i - n, 0), i + n + 1), ys = pts.map((p) => p.y), top = ys.map((_, i) => Math.max(...near(ys, i)));
    return pts.map((p, i) => { const a = near(top, i); return p.setY(a.reduce((x, v) => x + v, 0) / a.length); });
  }

  function drawInto(w: World) {
    const wide = w.name === "route";
    segs.forEach((s, order) => {
      if (!s.a || !s.b) return;
      const mode = modeOf(s.mode), path = lineOf(s);
      if (wide) {
        const every = Math.max(1, Math.floor(path.length / 130)), pts = path.filter((_, i) => i % every === 0 || i === path.length - 1).map((p) => w.p3(p, 0.035));
        if (mode === "flight") { const [a, b] = [pts[0].y, pts.at(-1)!.y], lift = Math.min(pts[0].distanceTo(pts.at(-1)!) * 0.16, 1.4); pts.forEach((p, i) => { const t = i / (pts.length - 1); p.y = a * (1 - t) + b * t + Math.sin(Math.PI * t) * lift; }); }
        else calm(pts, 2);
        if (pts[0].distanceTo(pts.at(-1)!) > 0.12) w.routes.add(tube(pts, 0.028, mode, order));
        return;
      }
      if (mode === "flight") return; // the arc belongs to the wide map
      let run: THREE.Vector3[] = [];
      const runs = [run];
      for (const p of path) if (w.inside(p, 0.06)) run.push(w.p3(p, 0.045)); else if (run.length) runs.push((run = []));
      for (const r of runs) if (r.length > 2) w.routes.add(tube(calm(r), 0.034, mode, order));
    });
    for (const n of nodes) {
      if (!n.at || n.kind === "home" || !w.inside(n.at)) continue;
      const s = wide ? 1.1 : 1.35, ring = new THREE.MeshBasicMaterial({ color: n.kind === "gateway" ? "#10B981" : THEMES[theme].train, side: THREE.DoubleSide, transparent: true, depthTest: false });
      const a = new THREE.Mesh(new THREE.RingGeometry(0.07 * s, 0.1 * s, 40), ring), dot = new THREE.Mesh(new THREE.SphereGeometry(0.045 * s, 18, 12), new THREE.MeshBasicMaterial({ color: "#ffffff", depthTest: false })), pin = new THREE.Group();
      a.rotation.x = -Math.PI / 2; a.renderOrder = 4; dot.renderOrder = 5;
      pin.add(a, dot);
      pin.position.copy(w.p3(n.at, 0.05));
      w.routes.add(pin);
      markers.push({ id: n.id, world: w, p: pin.position, ring, gateway: n.kind === "gateway" });
    }
    tubes = worlds.flatMap((x) => x.routes.children.filter((c): c is Tube => c instanceof THREE.Mesh));
    light();
  }
  const light = () => { const act = nodes.find((n) => n.id === selected)?.order ?? []; tubes.forEach((t) => (t.material.uniforms.on.value = !act.length || act.includes(t.userData.order) ? 1 : 0)); };

  // ---------------------------------------------------------------- theme
  function paint(t: number) {
    const b = THEMES[theme], a = from ?? b;
    const mix = (c: THREE.Color, x: string, y: string) => c.set(x).lerp(col(y), t);
    mix(uni.bg.value, a.bg, b.bg);
    RAMP.forEach((k, i) => mix(uni[k].value, a.ramp[i], b.ramp[i]));
    mix(uni.snow.value, a.snow, b.snow); mix(uni.river.value, a.river, b.river); mix(uni.sea.value, a.sea, b.sea); mix(uni.edge.value, a.edge, b.edge);
    mix(uni.shade.value, a.shade, b.shade);
    worlds.forEach((w) => w.trees && mix(w.trees.color, a.tree, b.tree));
    tubes.forEach((s) => mix(s.material.uniforms.col.value, a[s.userData.mode as RouteMode], b[s.userData.mode as RouteMode]));
    markers.forEach((m) => !m.gateway && mix(m.ring.color, a.train, b.train));
    scene.background = uni.bg.value;
  }
  paint(1);

  // ---------------------------------------------------------------- camera
  const box = () => ({ w: canvas.clientWidth || 1, h: canvas.clientHeight || 1 });
  /** Shift the picture so its centre is the centre of the part of the screen no panel covers. */
  function resize() {
    const { w, h } = box();
    gl.setSize(w, h, false);
    cam.aspect = w / h;
    cam.setViewOffset(w, h, -(free.left - free.right) / 2, -(free.top - free.bottom) / 2, w, h);
    cam.updateProjectionMatrix();
  }
  function pose(id: string, w: World): { p: THREE.Vector3; t: THREE.Vector3 } {
    const node = nodes.find((n) => n.id === id), { w: W, h: H } = box(), uw = Math.max(W - free.left - free.right, 120) / W, uh = Math.max(H - free.top - free.bottom, 120) / H;
    if (node?.at && node.kind !== "overview") {
      const t = w.p3(node.at), close = w.name === "route" ? 5.9 : 9.3, fit = Math.max(1, 0.62 / Math.min(uw * cam.aspect, uh * 1.25));
      return { t, p: t.clone().add(new THREE.Vector3(0.15, w.name === "route" ? 0.62 : 0.56, w.name === "route" ? 0.77 : 0.82).normalize().multiplyScalar(close * Math.min(fit, 1.5))) };
    }
    // The whole route: back away until every place fits in the open part of the screen.
    const pts = nodes.filter((n) => n.at).map((n) => w.p3(n.at!)), bb = new THREE.Box3().setFromPoints(pts.length ? pts : [new THREE.Vector3()]), t = bb.getCenter(new THREE.Vector3()), dir = new THREE.Vector3(0.05, 0.7, 0.71).normalize();
    const probe = new THREE.PerspectiveCamera(cam.fov, cam.aspect, 0.1, 400), v = new THREE.Vector3();
    for (let d = 5; d < 58; d *= 1.03) {
      for (let pass = 0; pass < 3; pass++) {
        probe.position.copy(t).addScaledVector(dir, d); probe.lookAt(t); probe.updateMatrixWorld();
        const ys = pts.map((p) => v.copy(p).project(probe).y), mid = (Math.max(...ys) + Math.min(...ys)) / 2;
        t.z -= mid * d * 0.34;
      }
      probe.position.copy(t).addScaledVector(dir, d); probe.lookAt(t); probe.updateMatrixWorld();
      if (pts.every((p) => { v.copy(p).project(probe); return Math.abs(v.x) < uw * 0.92 && Math.abs(v.y) < uh * 0.88; })) return { t, p: probe.position.clone() };
    }
    return { t, p: t.clone().addScaledVector(dir, 58) };
  }

  /** The close-up that holds a stop, built the first time it's needed. */
  function closeUp(id: string): Promise<World> | null {
    const group = clusters(nodes.filter((n): n is TripNode & { at: LonLat } => n.kind === "stop" && Boolean(n.at)), 32).find((g) => g.some((n) => n.id === id));
    if (!group) return null;
    const key = group.map((n) => n.id).sort().join("+");
    let p = pending.get(key);
    if (!p) {
      const g = gen;
      p = loadGrid(frame(group.map((n) => n.at), 0.75, 0.27, 1.35), 70_000).then((grid) => {
        if (g !== gen) throw new Error("superseded");
        const w = buildWorld(key, grid, group.map((n) => n.id));
        worlds.push(w);
        drawInto(w);
        return w;
      });
      p.catch(() => pending.delete(key));
      pending.set(key, p);
    }
    return p;
  }

  let trip = 0;
  async function go(id: string, ms = 1700) {
    const mine = ++trip;
    selected = id;
    light();
    const wide = worlds.find((w) => w.name === "route");
    if (!wide) return;
    let to = wide;
    const near = closeUp(id);
    if (near) {
      const slow = setTimeout(() => mine === trip && opts.onVeil(true), 350);
      to = await near.catch(() => wide);
      clearTimeout(slow);
      if (mine !== trip) return;
    }
    const land = () => {
      if (mine !== trip) return;
      const swap = to !== cur, aim = pose(id, to);
      if (swap) {
        if (cur) cur.group.visible = false;
        cur = to;
        cur.group.visible = true;
        if (!opts.reduced) cur.rise.value = 0;
        cam.position.copy(aim.t).add(aim.p.clone().sub(aim.t).multiplyScalar(1.28));
        ctl.target.copy(aim.t);
      }
      flight = { p0: cam.position.clone(), t0: ctl.target.clone(), p1: aim.p, t1: aim.t, at: performance.now(), ms: opts.reduced || !ms ? 1 : ms };
      opts.onVeil(false);
    };
    if (to !== cur && cur && ms && !opts.reduced) { opts.onVeil(true); setTimeout(land, 260); } else land();
  }
  const grab = () => { flight = null; opts.onGrab(); };
  canvas.addEventListener("pointerdown", grab);
  canvas.addEventListener("wheel", grab, { passive: true });

  const v3 = new THREE.Vector3();
  function tick(now: number) {
    if (!live) return;
    requestAnimationFrame(tick);
    const dt = Math.min((now - last) / 1000, 0.05);
    last = now;
    if (fade < 1) { fade = Math.min(1, fade + dt / 0.45); paint(fade); }
    if (drawn < 1) drawn = Math.min(1, Math.max(now - drawStart, 0) / 3600);
    tubes.forEach((s) => { s.material.uniforms.draw.value = drawn >= 1 ? 2 : Math.min(Math.max(drawn * s.userData.count - s.userData.order, 0), 1); s.material.uniforms.time.value = opts.reduced ? 3 : (now / 1000) % 1000; });
    if (cur && cur.rise.value < 1) cur.rise.value = Math.min(1, cur.rise.value + dt / 1.5);
    if (flight) { const t = Math.min((now - flight.at) / flight.ms, 1), k = ease(t); cam.position.lerpVectors(flight.p0, flight.p1, k); ctl.target.lerpVectors(flight.t0, flight.t1, k); if (t >= 1) flight = null; }
    ctl.update();
    gl.render(scene, cam);
    const { w, h } = box();
    opts.onFrame(markers.filter((m) => m.world === cur).map((m) => { v3.copy(m.p); v3.y += 0.1; v3.project(cam); return { id: m.id, x: ((v3.x + 1) / 2) * w, y: ((1 - v3.y) / 2) * h, visible: v3.z < 1 && Math.abs(v3.x) < 1.05 && Math.abs(v3.y) < 1.05 }; }), cur?.name ?? "");
  }

  function clear() {
    gen++;
    trip++;
    worlds.forEach((w) => w.dispose());
    worlds = []; tubes = []; markers = []; cur = null; flight = null;
    pending.clear();
  }

  return {
    async setPlan(n, s, m) {
      const g = gen + 1, at = [...s.flatMap((x) => [x.a, x.b, ...(x.path?.filter((_, i) => i % 25 === 0) ?? [])]), ...n.map((x) => x.at)].filter((p): p is LonLat => Boolean(p));
      const grid = await loadGrid(frame(at.length ? at : [[78, 22]], 0.24, 1.1, 1.15), 90_000);
      if (gen + 1 !== g) return; // a newer plan arrived while the tiles loaded
      clear();
      nodes = n; segs = s; month = m; selected = "overview";
      const w = buildWorld("route", grid, n.map((x) => x.id));
      worlds.push(w);
      drawInto(w);
      paint(1);
      resize();
      await go("overview", 0);
      // Have the close-ups ready before they're asked for, one at a time so the first frames stay smooth.
      const ready = gen;
      setTimeout(async () => { for (const x of nodes) if (x.kind === "stop" && ready === gen) await closeUp(x.id)?.catch(() => undefined); }, 1200);
    },
    go,
    drawRoute() { if (!opts.reduced) { drawn = 0; drawStart = performance.now() + 900; } },
    setTheme(t) { if (t === theme) return; from = THEMES[theme]; theme = t; fade = opts.reduced ? 1 : 0; paint(fade); },
    setFree(f) { free = f; resize(); },
    zoom(k) { flight = null; cam.position.sub(ctl.target).multiplyScalar(k).add(ctl.target); },
    start() { if (!live) { live = true; resize(); last = performance.now(); requestAnimationFrame(tick); } },
    stop() { live = false; },
    dispose() {
      live = false;
      clear();
      canvas.removeEventListener("pointerdown", grab);
      canvas.removeEventListener("wheel", grab);
      ctl.dispose();
      gl.dispose();
    },
  };
}
