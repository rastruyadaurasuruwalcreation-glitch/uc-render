// Procedural cartoon heart: signed-distance construction -> marching cubes -> Taubin smoothing.
// Original geometry (no external model). Ventricle egg + atrium bulbs + hollow great-vessel tubes with open rims.
// Returns BufferGeometry in a ~[-1,1] box with vertex colours (lumen interiors dark).
import * as THREE from 'three';
import { MarchingCubes } from 'three/addons/objects/MarchingCubes.js';
import { mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';

const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const smin = (a, b, k) => { const h = clamp(0.5 + 0.5 * (b - a) / k, 0, 1); return b + (a - b) * h - k * h * (1 - h); };
const smax = (a, b, k) => -smin(-a, -b, k);
const V = (x, y, z) => [x, y, z];

// polyline tube with radius interpolated along it
function tube(pts, r0, r1) {
  // densify with Catmull-Rom
  const P = []; const n = pts.length;
  for (let i = 0; i < n - 1; i++) { const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(n - 1, i + 2)];
    for (let s = 0; s < 8; s++) { const t = s / 8, t2 = t * t, t3 = t2 * t;
      P.push([0, 1, 2].map(k => 0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2 + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3))); } }
  P.push(pts[n - 1]);
  const L = [0]; for (let i = 1; i < P.length; i++) L.push(L[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1], P[i][2] - P[i - 1][2]));
  const tot = L.at(-1), R = P.map((_, i) => r0 + (r1 - r0) * (L[i] / tot));
  const lo = [0, 1, 2].map(k => Math.min(...P.map(p => p[k])) - Math.max(r0, r1) - 0.15), hi = [0, 1, 2].map(k => Math.max(...P.map(p => p[k])) + Math.max(r0, r1) + 0.15);
  const end = P.at(-1), prev = P.at(-2), d = [0, 1, 2].map(k => end[k] - prev[k]), dl = Math.hypot(...d);
  return { P, R, lo, hi, end, dir: d.map(v => v / dl), rEnd: r1,
    sd(x, y, z) { if (x < lo[0] || y < lo[1] || z < lo[2] || x > hi[0] || y > hi[1] || z > hi[2]) return 1;
      let best = 1e9; for (let i = 0; i < P.length - 1; i++) { const a = P[i], b = P[i + 1];
        const bx = b[0] - a[0], by = b[1] - a[1], bz = b[2] - a[2], px = x - a[0], py = y - a[1], pz = z - a[2];
        const h = clamp((px * bx + py * by + pz * bz) / (bx * bx + by * by + bz * bz), 0, 1);
        const dd = Math.hypot(px - bx * h, py - by * h, pz - bz * h) - (R[i] + (R[i + 1] - R[i]) * h); if (dd < best) best = dd; }
      return best; } };
}
// lumen: capsule from inside the tube end, running out past the opening
function lumen(t, inner, depth) {
  const a = t.end.map((v, k) => v - t.dir[k] * depth), b = t.end.map((v, k) => v + t.dir[k] * 0.6);
  return (x, y, z) => { const bx = b[0] - a[0], by = b[1] - a[1], bz = b[2] - a[2], px = x - a[0], py = y - a[1], pz = z - a[2];
    const h = clamp((px * bx + py * by + pz * bz) / (bx * bx + by * by + bz * bz), 0, 1); return Math.hypot(px - bx * h, py - by * h, pz - bz * h) - inner; };
}
const ellip = (c, r, rotZ = 0) => { const cs = Math.cos(rotZ), sn = Math.sin(rotZ), m = Math.min(...r);
  return (x, y, z) => { let px = x - c[0], py = y - c[1]; const pz = z - c[2]; const qx = cs * px + sn * py, qy = -sn * px + cs * py;
    return (Math.hypot(qx / r[0], qy / r[1], pz / r[2]) - 1) * m; }; };

export function buildHeart({ res = 150 } = {}) {
  // ventricle: tilted egg, wider at the top, apex down-left
  const egg = (() => { const c = V(-0.06, -0.32, 0), rz = 0.28, cs = Math.cos(rz), sn = Math.sin(rz);
    return (x, y, z) => { const px = x - c[0], py = y - c[1], pz = z - c[2]; const qx = cs * px + sn * py, qy = -sn * px + cs * py;
      const w = 1 + 0.3 * clamp(qy / 0.62, -1, 1); return (Math.hypot(qx / (0.55 * w), qy / 0.66, pz / (0.5 * w)) - 1) * 0.5; }; })();
  const atrL = ellip(V(-0.5, 0.3, 0.06), V(0.34, 0.36, 0.32), 0.35);         // big rounded bulb, upper left
  const atrR = ellip(V(0.28, 0.2, -0.12), V(0.34, 0.26, 0.28), -0.2);       // fills behind the right tubes
  const conus = ellip(V(-0.02, 0.3, 0.1), V(0.36, 0.3, 0.3));            // shoulder between body and vessels
  const pulm = tube([V(-0.22, 0.3, 0.0), V(-0.27, 0.62, 0.06), V(-0.27, 0.9, 0.2)], 0.21, 0.2);           // vertical, open top
  const arch = tube([V(-0.02, 0.4, -0.05), V(0.06, 0.68, 0.0), V(0.24, 0.78, 0.06), V(0.4, 0.68, 0.12), V(0.46, 0.52, 0.22)], 0.27, 0.25); // arch, open rim right
  const bulb = tube([V(0.05, 0.2, 0.12), V(0.24, 0.28, 0.3), V(0.36, 0.3, 0.56)], 0.3, 0.27);              // fat front tube, rim faces right/front
  const small = tube([V(0.36, 0.08, 0.0), V(0.52, 0.08, 0.14), V(0.62, 0.08, 0.34)], 0.14, 0.13);              // small far-right tube
  const tubes = [[pulm, 0.13, 0.3], [arch, 0.15, 0.3], [bulb, 0.17, 0.32], [small, 0.08, 0.25]];
  const lums = tubes.map(([t, r, d]) => lumen(t, r, d));
  const solid = (x, y, z) => { let d = smin(egg(x, y, z), atrL(x, y, z), 0.07); d = smin(d, conus(x, y, z), 0.08); d = smin(d, atrR(x, y, z), 0.08);
    for (const [t] of tubes) d = smin(d, t.sd(x, y, z), 0.035); return d; };
  const lumSd = (x, y, z) => { let m = 1e9; for (const l of lums) m = Math.min(m, l(x, y, z)); return m; };
  const sdf = (x, y, z) => smax(solid(x, y, z), -lumSd(x, y, z), 0.035);

  const S = 1.12, R = res, mc = new MarchingCubes(R, new THREE.MeshBasicMaterial(), false, false, 2500000); mc.isolation = 0;
  for (let k = 0; k < R; k++) for (let j = 0; j < R; j++) for (let i = 0; i < R; i++) {
    const x = (i / (R - 1) * 2 - 1) * S, y = (j / (R - 1) * 2 - 1) * S, z = (k / (R - 1) * 2 - 1) * S;
    mc.field[i + j * R + k * R * R] = clamp(-sdf(x, y, z) * 20, -1, 1); }
  mc.update(); const n = mc.count, pos = mc.positionArray.slice(0, n * 3);
  // MarchingCubes positions are in [-1,1] of the grid; map back to object units
  for (let i = 0; i < pos.length; i++) pos[i] = ((pos[i] + 1) * R / 2 / (R - 1) * 2 - 1) * S;
  let g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g = mergeVertices(g, 1e-5);
  taubin(g, 6);
  g.computeVertexNormals();
  // colours: red-brown ventricle darkening to apex, lighter coral atria/vessels, dark lumen
  const p = g.attributes.position.array, N = p.length / 3, col = new Float32Array(N * 3);
  const lin = v => Math.pow(clamp(v, 0, 1), 2.2), sm = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
  const mix = (a, b, t) => a.map((v, k) => v + (b[k] - v) * t);
  const apex = [0.36, 0.12, 0.1], body = [0.6, 0.25, 0.19], top = [0.82, 0.43, 0.39], hole = [0.28, 0.06, 0.06];
  for (let i = 0; i < N; i++) { const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2];
    let c = mix(apex, body, sm(-0.95, -0.25, y)); c = mix(c, [0.72, 0.34, 0.26], sm(-0.2, 0.3, y) * 0.7);
    let lob = Math.min(atrL(x, y, z), conus(x, y, z), atrR(x, y, z)); for (const [t] of tubes) lob = Math.min(lob, t.sd(x, y, z));
    c = mix(c, top, sm(-0.03, 0.05, egg(x, y, z) - lob) * sm(-0.25, 0.15, y));
    const ld = lumSd(x, y, z); c = mix(c, hole, sm(0.03, -0.01, ld) * 0.9);
    const w = 0.03 * Math.sin(x * 23 + Math.sin(y * 17) * 2) * Math.sin(z * 19 + y * 7);
    col[i * 3] = lin(c[0] + w); col[i * 3 + 1] = lin(c[1] + w * 0.5); col[i * 3 + 2] = lin(c[2] + w * 0.5); }
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  return g;
}

function taubin(g, iters) {
  const P = g.attributes.position.array, I = g.index.array, N = P.length / 3;
  const deg = new Uint32Array(N); for (let i = 0; i < I.length; i++) deg[I[i]] += 2;
  const st = new Uint32Array(N + 1); for (let i = 0; i < N; i++) st[i + 1] = st[i] + deg[i];
  const adj = new Uint32Array(st[N]), fill = st.slice(0, N);
  for (let i = 0; i < I.length; i += 3) { const a = I[i], b = I[i + 1], d = I[i + 2]; adj[fill[a]++] = b; adj[fill[a]++] = d; adj[fill[b]++] = a; adj[fill[b]++] = d; adj[fill[d]++] = a; adj[fill[d]++] = b; }
  const lap = lam => { const C = Float32Array.from(P); for (let i = 0; i < N; i++) { const k = st[i + 1] - st[i]; if (!k) continue; let x = 0, y = 0, z = 0;
    for (let e = st[i]; e < st[i + 1]; e++) { const j = adj[e]; x += C[j * 3]; y += C[j * 3 + 1]; z += C[j * 3 + 2]; }
    P[i * 3] += lam * (x / k - C[i * 3]); P[i * 3 + 1] += lam * (y / k - C[i * 3 + 1]); P[i * 3 + 2] += lam * (z / k - C[i * 3 + 2]); } };
  for (let i = 0; i < iters; i++) { lap(0.5); lap(-0.53); }
}
