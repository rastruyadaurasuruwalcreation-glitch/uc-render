// Voxel remesh for stylisation: winding-number voxelisation (handles overlapping shells) -> Gaussian blur -> marching cubes.
// Blur removes detail smaller than sigma and rounds/fattens thin parts: generic "cartoonify" operator for any closed mesh.
import * as THREE from 'three';
import { MarchingCubes } from 'three/addons/objects/MarchingCubes.js';
export function voxelRemesh(geo, { res = 160, sigma = 2.0, iso = 0.5, pad = 0.88, grow = 0, dilate = 0 } = {}) {
  const g = geo.index ? geo.toNonIndexed() : geo, P = g.attributes.position.array, T = P.length / 9, R = res;
  const vox = new Float32Array(R * R * R), cols = Array.from({ length: R * R }, () => []);
  const toG = v => ((v * pad + 1) / 2) * (R - 1);                       // object [-1,1] -> grid
  for (let t = 0; t < T; t++) {
    const ax = toG(P[t*9]), ay = toG(P[t*9+1]), az = toG(P[t*9+2]), bx = toG(P[t*9+3]), by = toG(P[t*9+4]), bz = toG(P[t*9+5]), cx = toG(P[t*9+6]), cy = toG(P[t*9+7]), cz = toG(P[t*9+8]);
    const d = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay); if (Math.abs(d) < 1e-12) continue; const sgn = d > 0 ? 1 : -1;
    const x0 = Math.max(0, Math.ceil(Math.min(ax, bx, cx))), x1 = Math.min(R - 1, Math.floor(Math.max(ax, bx, cx))), y0 = Math.max(0, Math.ceil(Math.min(ay, by, cy))), y1 = Math.min(R - 1, Math.floor(Math.max(ay, by, cy)));
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
      const w1 = ((bx - x) * (cy - y) - (cx - x) * (by - y)) / d, w2 = ((cx - x) * (ay - y) - (ax - x) * (cy - y)) / d, w3 = 1 - w1 - w2;
      if (w1 < 0 || w2 < 0 || w3 < 0) continue; cols[x + y * R].push(w1 * az + w2 * bz + w3 * cz, sgn); } }
  for (let c = 0; c < R * R; c++) { const L = cols[c]; if (!L.length) continue; const h = []; for (let i = 0; i < L.length; i += 2) h.push([L[i], L[i + 1]]); h.sort((a, b) => a[0] - b[0]);
    let w = 0, k = 0; for (let z = 0; z < R; z++) { while (k < h.length && h[k][0] < z) { w += h[k][1]; k++; } if (w !== 0) vox[c + z * R * R] = 1; } }
  if (dilate) { let d = blur(vox, R, dilate); for (let i = 0; i < d.length; i++) vox[i] = d[i] > 0.12 ? 1 : 0; }   // fatten thin parts (constant offset)
  const a = blur(vox, R, sigma);
  const mc = new MarchingCubes(R, new THREE.MeshBasicMaterial(), false, false, 3000000); mc.isolation = iso - grow;
  for (let i = 0; i < R * R * R; i++) mc.field[i] = a[i];
  mc.update(); const n = mc.count, pos = mc.positionArray.slice(0, n * 3);
  for (let i = 0; i < pos.length; i++) pos[i] /= pad;
  const out = new THREE.BufferGeometry(); out.setAttribute('position', new THREE.BufferAttribute(pos, 3)); out.setAttribute('normal', new THREE.BufferAttribute(mc.normalArray.slice(0, n * 3), 3));
  return out;
}
function blur(vox, R, sigma) {
  const rad = Math.ceil(sigma * 3), ker = []; let ks = 0; for (let i = -rad; i <= rad; i++) { const v = Math.exp(-i * i / (2 * sigma * sigma)); ker.push(v); ks += v; } for (let i = 0; i < ker.length; i++) ker[i] /= ks;
  let a = vox, b = new Float32Array(R * R * R); const st = [1, R, R * R];
  for (const s of st) { b.fill(0); for (let i = 0; i < R * R * R; i++) { const c = s === 1 ? i % R : s === R ? Math.floor(i / R) % R : Math.floor(i / (R * R)); let v = 0;
      for (let j = -rad; j <= rad; j++) { const q = c + j; if (q >= 0 && q < R) v += ker[j + rad] * a[i + j * s]; } b[i] = v; } [a, b] = [b, a]; }
  return a;
}
