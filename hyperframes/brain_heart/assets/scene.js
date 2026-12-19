// Brain + Heart lounge — reconstruction of the reference frame (code + licensed public models, no AI image generation).
// build(canvas, svg) -> { draw(t) }. draw(t) is a pure function of time: no clock, no rAF, no Math.random.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { BokehPass } from 'three/addons/postprocessing/BokehPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { voxelRemesh } from './voxel_remesh.js';

const W = 1920, H = 1080;
const BASE = new URL('./models/', import.meta.url).href;

// ---------- seeded noise ----------
const PERM = new Uint8Array(512); { const p = [...Array(256).keys()]; let s = 1337; for (let i = 255; i > 0; i--) { s = (s * 16807) % 2147483647; const j = s % (i + 1); [p[i], p[j]] = [p[j], p[i]]; } for (let i = 0; i < 512; i++) PERM[i] = p[i & 255]; }
const fade = t => t * t * t * (t * (t * 6 - 15) + 10), lerp = (a, b, t) => a + t * (b - a);
const grad = (h, x, y, z) => { const u = (h & 15) < 8 ? x : y, v = (h & 15) < 4 ? y : ((h & 15) === 12 || (h & 15) === 14 ? x : z); return ((h & 1) ? -u : u) + ((h & 2) ? -v : v); };
function noise(x, y, z) {
  const X = Math.floor(x) & 255, Y = Math.floor(y) & 255, Z = Math.floor(z) & 255; x -= Math.floor(x); y -= Math.floor(y); z -= Math.floor(z);
  const u = fade(x), v = fade(y), w = fade(z), A = PERM[X] + Y, AA = PERM[A] + Z, AB = PERM[A + 1] + Z, B = PERM[X + 1] + Y, BA = PERM[B] + Z, BB = PERM[B + 1] + Z;
  return lerp(lerp(lerp(grad(PERM[AA], x, y, z), grad(PERM[BA], x - 1, y, z), u), lerp(grad(PERM[AB], x, y - 1, z), grad(PERM[BB], x - 1, y - 1, z), u), v),
    lerp(lerp(grad(PERM[AA + 1], x, y, z - 1), grad(PERM[BA + 1], x - 1, y, z - 1), u), lerp(grad(PERM[AB + 1], x, y - 1, z - 1), grad(PERM[BB + 1], x - 1, y - 1, z - 1), u), v), w);
}
const fbm = (x, y, z, o = 4) => { let a = 0, f = 1, m = 0.5; for (let i = 0; i < o; i++) { a += m * noise(x * f, y * f, z * f); f *= 2.03; m *= 0.5; } return a; };
const sm = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const mix3 = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const lin = v => Math.pow(Math.min(1, Math.max(0, v)), 2.2);
function canvasTex(w, h, fn, srgb = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); const im = g.createImageData(w, h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const [r, gg, b] = fn(x / w, y / h); const i = (y * w + x) * 4; im.data[i] = r; im.data[i + 1] = gg; im.data[i + 2] = b; im.data[i + 3] = 255; }
  g.putImageData(im, 0, 0); const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8; if (srgb) t.colorSpace = THREE.SRGBColorSpace; return t;
}

// ---------- model loading: merge, centre, unit size, optional exclusion / smoothing / remesh ----------
async function loadModel(file, o = {}) {
  const L = new GLTFLoader(); L.setMeshoptDecoder(MeshoptDecoder); const gl = await L.loadAsync(BASE + file); gl.scene.updateMatrixWorld(true);
  const EX = o.exclude ? new RegExp(o.exclude, 'i') : null, parts = [];
  gl.scene.traverse(m => { if (m.isMesh && !(EX && (EX.test(m.name) || EX.test(m.parent?.name || '')))) { const q = m.geometry.clone().applyMatrix4(m.matrixWorld);
    for (const k of Object.keys(q.attributes)) if (k !== 'position') q.deleteAttribute(k); parts.push(q.index ? q.toNonIndexed() : q); } });
  const n = parts.reduce((s, q) => s + q.attributes.position.count, 0), arr = new Float32Array(n * 3); let off = 0;
  for (const q of parts) { arr.set(q.attributes.position.array, off); off += q.attributes.position.array.length; }
  let g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(arr, 3));
  if (o.rot) { g.rotateX(o.rot[0]); g.rotateY(o.rot[1]); g.rotateZ(o.rot[2]); }
  g.computeBoundingBox(); const sz = new THREE.Vector3(), c = new THREE.Vector3(); g.boundingBox.getSize(sz); g.boundingBox.getCenter(c);
  const s = 2 / Math.max(sz.x, sz.y, sz.z); g.translate(-c.x, -c.y, -c.z); g.scale(s, s, s); if (o.stretch) g.scale(...o.stretch);
  if (o.remesh) return voxelRemesh(g, o.remesh);
  g = mergeVertices(g, 1e-4);
  const Pp = g.attributes.position.array, I = g.index.array, N = Pp.length / 3;
  // CSR adjacency
  const deg = new Uint32Array(N); for (let i = 0; i < I.length; i++) deg[I[i]] += 2;
  const st = new Uint32Array(N + 1); for (let i = 0; i < N; i++) st[i + 1] = st[i] + deg[i];
  const adj = new Uint32Array(st[N]), fill = st.slice(0, N);
  for (let i = 0; i < I.length; i += 3) { const a = I[i], b = I[i + 1], d = I[i + 2]; adj[fill[a]++] = b; adj[fill[a]++] = d; adj[fill[b]++] = a; adj[fill[b]++] = d; adj[fill[d]++] = a; adj[fill[d]++] = b; }
  const lap = (P, lam) => { const C = Float32Array.from(P); for (let i = 0; i < N; i++) { const k = st[i + 1] - st[i]; if (!k) continue; let x = 0, y = 0, z = 0;
    for (let e = st[i]; e < st[i + 1]; e++) { const j = adj[e]; x += C[j * 3]; y += C[j * 3 + 1]; z += C[j * 3 + 2]; }
    P[i * 3] += lam * (x / k - C[i * 3]); P[i * 3 + 1] += lam * (y / k - C[i * 3 + 1]); P[i * 3 + 2] += lam * (z / k - C[i * 3 + 2]); } };
  for (let it = 0; it < (o.smooth || 0); it++) { lap(Pp, 0.5); lap(Pp, -0.53); }
  g.computeVertexNormals();
  if (o.cavity) { // cavity = offset from a heavily smoothed copy along the normal: negative in sulci
    const S = Float32Array.from(Pp); for (let it = 0; it < o.cavity; it++) lap(S, 0.6);
    const Nn = g.attributes.normal.array, cav = new Float32Array(N); let mx = 0;
    for (let i = 0; i < N; i++) { cav[i] = (Pp[i * 3] - S[i * 3]) * Nn[i * 3] + (Pp[i * 3 + 1] - S[i * 3 + 1]) * Nn[i * 3 + 1] + (Pp[i * 3 + 2] - S[i * 3 + 2]) * Nn[i * 3 + 2]; mx = Math.max(mx, Math.abs(cav[i])); }
    const sorted = Float32Array.from(cav).sort(); const lo = sorted[Math.floor(N * 0.05)], hi = sorted[Math.floor(N * 0.95)];
    g.userData.cavity = cav.map(v => sm(lo, hi, v));
  }
  return g;
}

export async function build(canvas, svg) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, preserveDrawingBuffer: true });
  renderer.setSize(W, H, false); renderer.setPixelRatio(1);
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05; renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); const BG = new THREE.Color('#e4949a'); scene.background = BG; scene.fog = new THREE.FogExp2(BG, 0.012);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture; scene.environmentIntensity = 0.35;
  const cam = new THREE.PerspectiveCamera(30, W / H, 0.1, 100); cam.position.set(0, 3.0, 13.0); cam.lookAt(0, 2.75, 0);

  // textures
  const wallCol = canvasTex(1024, 512, (u, v) => { const n = fbm(u * 7, v * 3.5, 0.2, 5), m = fbm(u * 26, v * 13, 4.1, 3);
    return mix3([214, 120, 128], [240, 160, 162], sm(-0.35, 0.4, n + 0.4 * m)); });
  const wallBump = canvasTex(1024, 512, (u, v) => { const n = 128 + 120 * fbm(u * 34, v * 17, 1.3, 4); return [n, n, n]; }, false);
  const stoneCol = canvasTex(1024, 256, (u, v) => { const n = fbm(u * 10, v * 4, 7.7, 5), s = fbm(u * 60, v * 6, 2.2, 3);
    return mix3(mix3([226, 140, 140], [242, 180, 176], sm(-0.4, 0.4, n)), [200, 110, 120], sm(0.05, 0.25, s) * 0.45); });
  const stoneBump = canvasTex(1024, 256, (u, v) => { const n = 128 + 120 * fbm(u * 70, v * 9, 3.3, 4); return [n, n, n]; }, false);

  // lights (warm key from upper left, soft contact shadows)
  scene.add(new THREE.HemisphereLight('#ffe9e6', '#b9566a', 0.75));
  const key = new THREE.DirectionalLight('#fff1e6', 2.1); key.position.set(-4, 9, 8); key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048); key.shadow.radius = 16; key.shadow.blurSamples = 16; key.shadow.bias = -0.0005;
  Object.assign(key.shadow.camera, { left: -10, right: 10, top: 10, bottom: -4, near: 1, far: 35 }); scene.add(key);
  const fill = new THREE.DirectionalLight('#ffd0dc', 0.8); fill.position.set(7, 3, 7); scene.add(fill);
  const rim = new THREE.DirectionalLight('#fff4f2', 1.2); rim.position.set(2, 7, -8); scene.add(rim);

  const T = { y: 1.6, z: 1.6, r: 5.05, thick: 0.5, ped_r: 3.4, ped_h: 2.0 }, FLOOR = T.y - T.ped_h;
  // room
  const wallMat = new THREE.MeshStandardMaterial({ map: wallCol, bumpMap: wallBump, bumpScale: 3, roughness: 0.92 });
  const back = new THREE.Mesh(new THREE.PlaneGeometry(26, 20), wallMat); back.position.set(-7, 7, -7.5); back.receiveShadow = true; scene.add(back);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(40, 30), new THREE.MeshStandardMaterial({ color: '#d58d92', roughness: 0.95, bumpMap: wallBump, bumpScale: 2 }));
  floor.rotation.x = -Math.PI / 2; floor.position.y = FLOOR; floor.receiveShadow = true; scene.add(floor);

  // right: fleshy arch window onto vessels (upper right of frame)
  { const g = new THREE.Group(); g.position.set(8.3, FLOOR, -7.0); g.rotation.y = -0.22; scene.add(g);
    const R = 2.4, top = 7.0, rimPts = []; for (let i = 0; i <= 80; i++) { const a = Math.PI * i / 80; rimPts.push(new THREE.Vector3(-R * Math.cos(a), top + R * Math.sin(a), 0)); }
    const path = new THREE.CatmullRomCurve3([new THREE.Vector3(-R, 4.4, 0), ...rimPts, new THREE.Vector3(R, 4.4, 0)]);
    const fleshMat = new THREE.MeshStandardMaterial({ map: wallCol, bumpMap: wallBump, bumpScale: 2, roughness: 0.75, color: '#ffdede' });
    for (const [r, z] of [[0.7, 0.3], [0.38, 0.75]]) { const m = new THREE.Mesh(new THREE.TubeGeometry(path, 300, r, 32), fleshMat); m.position.z = z; m.castShadow = m.receiveShadow = true; g.add(m); }
    const sky = canvasTex(256, 256, (u, v) => mix3([140, 100, 185], [215, 150, 195], v));
    const win = new THREE.Mesh(new THREE.PlaneGeometry(6, 9), new THREE.MeshBasicMaterial({ map: sky, fog: false })); win.position.set(0, 6.5, -0.42); g.add(win);
    const vmat = new THREE.MeshStandardMaterial({ color: '#e0306a', roughness: 0.35, emissive: '#7a0a2a', emissiveIntensity: 0.8 });
    let sd = 11; const rr = () => (sd = (sd * 48271) % 2147483647) / 2147483647;
    for (let k = 0; k < 16; k++) { const pts = []; let x = -2 + rr() * 4, y = 4.8 + rr() * 4.5; const dx = (rr() - 0.5) * 2, dy = (rr() - 0.5) * 2;
      for (let i = 0; i < 6; i++) { let px = Math.max(-R + 0.35, Math.min(R - 0.35, x)), py = Math.max(4.8, y); const dy = py - top, d = Math.hypot(px, dy);
        if (dy > 0 && d > R - 0.35) { px *= (R - 0.35) / d; py = top + dy * (R - 0.35) / d; } pts.push(new THREE.Vector3(px, py, -0.36 + rr() * 0.08)); x += dx + (rr() - 0.5) * 1.2; y += dy + (rr() - 0.5) * 1.2; }
      g.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 80, 0.12 + rr() * 0.2, 16), vmat)); }
    const sh = new THREE.Shape(); sh.moveTo(-9, 0); sh.lineTo(9, 0); sh.lineTo(9, 16); sh.lineTo(-9, 16); sh.lineTo(-9, 0);
    const hole = new THREE.Path(); hole.moveTo(-R, 4.4); hole.lineTo(-R, top); hole.absarc(0, top, R, Math.PI, 0, true); hole.lineTo(R, 4.4); hole.lineTo(-R, 4.4); sh.holes.push(hole);
    const wm = new THREE.Mesh(new THREE.ShapeGeometry(sh, 64), wallMat); wm.position.z = -0.05; wm.receiveShadow = true; g.add(wm); }

  // left: vending machine
  { const vm = new THREE.Group(); vm.position.set(-7.7, FLOOR, -4.2); vm.rotation.y = 0.3; scene.add(vm);
    const steel = new THREE.MeshPhysicalMaterial({ color: '#dfe1ea', roughness: 0.28, metalness: 0.75, clearcoat: 0.5 });
    const body = new THREE.Mesh(new RoundedBoxGeometry(3.2, 7.6, 1.6, 5, 0.12), steel); body.position.y = 3.8; body.castShadow = true; vm.add(body);
    const inside = new THREE.Mesh(new THREE.BoxGeometry(2.0, 5.8, 0.4), new THREE.MeshStandardMaterial({ color: '#3a3446', roughness: 0.6 })); inside.position.set(-0.45, 4.1, 0.66); vm.add(inside);
    const pal = [['#f5d84a', '#2f5fd0'], ['#e84a3c', '#f6c24a'], ['#5aa0e0', '#ffffff'], ['#c9305a', '#f2e4d0'], ['#4c3a9a', '#f07a3a'], ['#f4f0e8', '#d23a4a']];
    const hexArr = c => { const k = new THREE.Color(c); return [k.r * 255, k.g * 255, k.b * 255].map(Math.round); };
    let sd = 5; const rr = () => (sd = (sd * 48271) % 2147483647) / 2147483647;
    for (let r = 0; r < 5; r++) {
      const shelf = new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.05, 0.45), steel); shelf.position.set(-0.45, 1.5 + r * 1.12, 0.7); vm.add(shelf);
      const lab = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.1, 0.02), new THREE.MeshStandardMaterial({ color: '#cfe8c8' })); lab.position.set(-0.45, 1.44 + r * 1.12, 0.93); vm.add(lab);
      for (let c = 0; c < 3; c++) { const [a, b] = pal[Math.floor(rr() * pal.length)], sx = c * 3 + r * 5;
        const tex = canvasTex(64, 96, (u, v) => noise(u * 4 + sx, v * 4 + r * 5, 0.5) > 0.1 ? hexArr(b) : hexArr(a));
        const pk = new THREE.Mesh(new RoundedBoxGeometry(0.52, 0.82, 0.16, 3, 0.06), new THREE.MeshStandardMaterial({ map: tex, roughness: 0.35, metalness: 0.1 }));
        pk.position.set(-1.1 + c * 0.64, 1.97 + r * 1.12, 0.8); pk.rotation.z = (rr() - 0.5) * 0.12; vm.add(pk); } }
    const glass = new THREE.Mesh(new THREE.PlaneGeometry(2.1, 5.9), new THREE.MeshPhysicalMaterial({ color: '#ffffff', roughness: 0.05, transparent: true, opacity: 0.18 }));
    glass.position.set(-0.45, 4.1, 0.95); vm.add(glass);
    const panel = (w, h, x, y, c, e = 0) => { const m = new THREE.Mesh(new RoundedBoxGeometry(w, h, 0.06, 2, 0.02), new THREE.MeshStandardMaterial({ color: c, emissive: c, emissiveIntensity: e, roughness: 0.4 })); m.position.set(x, y, 0.83); vm.add(m); };
    panel(0.66, 1.1, 1.1, 6.6, '#ff4f78', 0.6); panel(0.66, 0.42, 1.1, 5.7, '#2a2550'); panel(0.66, 1.2, 1.1, 4.7, '#1e3270');
    for (let i = 0; i < 3; i++) panel(0.26, 0.26, 1.1, 5.05 - i * 0.36, ['#38c8c8', '#c8d0d8', '#c8d0d8'][i], 0.3);
    panel(0.27, 0.27, 0.96, 3.8, '#ff8a2a', 0.3); panel(0.27, 0.27, 1.24, 3.8, '#ff8a2a', 0.3); panel(0.62, 0.18, 1.1, 3.3, '#d0d4dc'); }

  // table: thick rounded stone rim + pedestal
  { const stone = new THREE.MeshStandardMaterial({ map: stoneCol, bumpMap: stoneBump, bumpScale: 2.5, roughness: 0.8 }); stoneCol.repeat.set(3, 1); stoneBump.repeat.set(3, 1);
    const prof = []; for (let i = 0; i <= 20; i++) { const a = -Math.PI / 2 + Math.PI * i / 20; prof.push(new THREE.Vector2(T.r - T.thick / 2 + T.thick / 2 * Math.cos(a), T.thick / 2 * Math.sin(a))); }
    const rimM = new THREE.Mesh(new THREE.LatheGeometry(prof, 200), stone); rimM.position.set(0, T.y, T.z); rimM.castShadow = rimM.receiveShadow = true; scene.add(rimM);
    const capTex = stoneCol.clone(); capTex.repeat.set(1, 1); capTex.needsUpdate = true;
    const cap = new THREE.Mesh(new THREE.CircleGeometry(T.r - T.thick / 2 + 0.002, 200), new THREE.MeshStandardMaterial({ map: capTex, bumpMap: stoneBump, bumpScale: 2, roughness: 0.8 }));
    cap.rotation.x = -Math.PI / 2; cap.position.set(0, T.y + T.thick / 2, T.z); cap.receiveShadow = true; scene.add(cap);
    const ped = new THREE.Mesh(new THREE.CylinderGeometry(T.ped_r, T.ped_r * 1.05, T.ped_h, 120), stone); ped.position.set(0, T.y - T.ped_h / 2, T.z); ped.castShadow = ped.receiveShadow = true; scene.add(ped); }

  // bubble (top centre)
  const bubble = new THREE.Mesh(new THREE.SphereGeometry(0.55, 64, 48), new THREE.MeshPhysicalMaterial({ color: '#ffffff', roughness: 0.02, iridescence: 1, iridescenceIOR: 1.3, transparent: true, opacity: 0.35, envMapIntensity: 2 }));
  scene.add(bubble);

  // ---------- brain (HRA atlas, CC BY 4.0) ----------
  const bg = await loadModel('brain_hra.glb', { exclude: 'cerebell|vermis|pons|medulla|peduncle|midbrain|aqueduct|olfactory|tegmentum|nuclear_complex|thalam|hippocamp|amygd|caud|putamen|pallid|accumb|claustrum|basal_forebrain|septal|stria|insular|piriform', smooth: 20, cavity: 12, rot: [0, -0.9, 0], stretch: [1, 0.92, 1] });
  { const p = bg.attributes.position.array, cav = bg.userData.cavity, N = p.length / 3, col = new Float32Array(N * 3);
    const deep = [0.72, 0.24, 0.26], base = [0.95, 0.47, 0.44], top = [1.0, 0.62, 0.56];
    for (let i = 0; i < N; i++) { const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2]; let c = mix3(deep, base, sm(0.15, 0.7, cav[i])); c = mix3(c, top, sm(0.55, 1, cav[i]) * 0.35);
      const m = 0.04 * fbm(x * 8, y * 8, z * 8, 2); col[i * 3] = lin(c[0] + m); col[i * 3 + 1] = lin(c[1] + m * 0.6); col[i * 3 + 2] = lin(c[2] + m * 0.6); }
    bg.setAttribute('color', new THREE.BufferAttribute(col, 3)); }
  const brainMat = new THREE.MeshPhysicalMaterial({ vertexColors: true, roughness: 0.48, sheen: 0.25, sheenColor: new THREE.Color('#ff9a88'), sheenRoughness: 0.5, clearcoat: 0.12, clearcoatRoughness: 0.4 });
  const brain = new THREE.Mesh(bg, brainMat); brain.castShadow = brain.receiveShadow = true;
  const brainG = new THREE.Group(); brainG.add(brain); brainG.position.set(-2.43, 3.19, -4.2); brainG.scale.setScalar(2.76); scene.add(brainG);

  // ---------- heart (Grab3D CC0, AI-assisted base mesh) stylised by voxel remesh ----------
  const hg = await loadModel('heart_grab3d.glb', { stretch: [0.92, 1, 1], remesh: { res: 170, sigma: 2.5, dilate: 2 } });
  { const p = hg.attributes.position.array, N = p.length / 3, col = new Float32Array(N * 3);
    const body = [0.74, 0.27, 0.19], lower = [0.52, 0.17, 0.13], peach = [0.88, 0.50, 0.40];
    for (let i = 0; i < N; i++) { const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2];
      let c = mix3(lower, body, sm(-0.9, -0.1, y)); c = mix3(c, peach, sm(0.15, 0.45, y)); const m = 0.035 * fbm(x * 7, y * 7, z * 7, 3);
      col[i * 3] = lin(c[0] + m); col[i * 3 + 1] = lin(c[1] + m * 0.5); col[i * 3 + 2] = lin(c[2] + m * 0.5); }
    hg.setAttribute('color', new THREE.BufferAttribute(col, 3)); }
  const heartMat = new THREE.MeshPhysicalMaterial({ vertexColors: true, roughness: 0.62, sheen: 0.5, sheenColor: new THREE.Color('#ffbfa0'), sheenRoughness: 0.5 });
  const heart = new THREE.Mesh(hg, heartMat); heart.castShadow = heart.receiveShadow = true;
  const heartG = new THREE.Group(); heartG.add(heart); heartG.position.set(3.69, 4.29, -4.2); heartG.scale.setScalar(2.5); scene.add(heartG);

  // ---------- post: AO, depth of field, bloom, warm pink grade, vignette ----------
  const rt = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, rt); composer.setPixelRatio(1); composer.setSize(W, H);
  composer.addPass(new RenderPass(scene, cam));
  const ao = new GTAOPass(scene, cam, W, H); ao.updateGtaoMaterial({ radius: 0.4, distanceExponent: 1.5, thickness: 1, scale: 1.2, samples: 16 }); ao.blendIntensity = 0.85; composer.addPass(ao);
  composer.addPass(new BokehPass(scene, cam, { focus: cam.position.distanceTo(new THREE.Vector3(0.6, 3.6, -4.2)), aperture: 0.0016, maxblur: 0.008 }));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(W, H), 0.08, 0.5, 0.97));
  composer.addPass(new ShaderPass({ uniforms: { tDiffuse: { value: null } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
    fragmentShader: `uniform sampler2D tDiffuse; varying vec2 vUv;
      void main(){ vec3 c = texture2D(tDiffuse, vUv).rgb; float l = dot(c, vec3(.299,.587,.114));
        c = mix(vec3(l), c, 1.1); c *= vec3(1.03, 0.97, 1.0); vec2 d = vUv - .5; c *= 1. - .2 * dot(d, d) * 2.; gl_FragColor = vec4(c, 1.); }` }));
  composer.addPass(new OutputPass());

  // ---------- face + limb anchors: named points on each body surface, found by raycast once ----------
  scene.updateMatrixWorld(true);
  const ray = new THREE.Raycaster();
  function anchorAt(group, sx, sy) { // screen point -> local surface point on the group
    const c = group.getWorldPosition(new THREE.Vector3()).project(cam), cx = (c.x + 1) / 2 * W, cy = (1 - c.y) / 2 * H;
    for (let k = 0; k <= 40; k++) { const x = sx + (cx - sx) * k / 40, y = sy + (cy - sy) * k / 40;   // step toward the body centre until the ray lands on the surface
      ray.setFromCamera(new THREE.Vector2(x / W * 2 - 1, 1 - y / H * 2), cam); const hit = ray.intersectObject(group, true)[0];
      if (hit) return group.worldToLocal(hit.point.clone()); }
    throw new Error('anchor miss ' + sx + ',' + sy); }
  const A = {
    brain: { face: anchorAt(brainG, 712, 470), armR: anchorAt(brainG, 940, 600), armL: anchorAt(brainG, 470, 595) },
    heart: { face: anchorAt(heartG, 1312, 440), armL: anchorAt(heartG, 1240, 590), armR: anchorAt(heartG, 1490, 575) },
  };
  const proj = (group, local) => { const p = local.clone(); group.localToWorld(p); p.project(cam); return [(p.x + 1) / 2 * W, (1 - p.y) / 2 * H]; };
  const INK = '#15173a', LIMB = '#26306a';
  const eye = (cx, cy, r, px, py, open) => { const ry = r * 1.05 * open; let s = `<ellipse cx="${cx}" cy="${cy}" rx="${r}" ry="${Math.max(ry, 3)}" fill="url(#ew)" stroke="${INK}" stroke-width="6"/>`;
    if (open > 0.35) s += `<circle cx="${px}" cy="${cy + (py - cy) * open}" r="${r * .14}" fill="#0b0c18"/><circle cx="${px - r * .045}" cy="${cy + (py - cy) * open - r * .055}" r="${r * .04}" fill="#fff"/>`; return s; };
  const path = (d, w, c = INK) => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
  const limb = (pts, w = 9, fist = 1.9) => path('M' + pts.map(p => p.map(v => v.toFixed(1)).join(',')).join(' L'), w, LIMB) + `<circle cx="${pts.at(-1)[0]}" cy="${pts.at(-1)[1]}" r="${w * fist}" fill="${LIMB}"/>`;
  const blink = (t, at) => { const d = Math.abs(t - at); return d > 0.09 ? 1 : d / 0.09; };

  function draw(t) {
    // motion: gentle idle bob, heartbeat, brain gesture, bubble drift
    const beat = Math.pow(Math.max(0, Math.sin(t * Math.PI * 2 * 1.1)), 6);
    heartG.scale.setScalar(2.5 * (1 + 0.025 * beat)); heartG.position.y = 4.29 + 0.03 * Math.sin(t * 2.1);
    brainG.position.y = 3.19 + 0.025 * Math.sin(t * 1.7 + 1); brainG.rotation.z = 0.015 * Math.sin(t * 1.3);
    bubble.position.set(0.3 + 0.15 * Math.sin(t * 0.8), 7.9 + 0.12 * t, -5.5);
    scene.updateMatrixWorld(true); composer.render();
    // 2D vector layer pinned to 3D anchors
    let s = `<defs><radialGradient id="ew" cx="45%" cy="38%" r="70%"><stop offset="72%" stop-color="#fff"/><stop offset="100%" stop-color="#cfd1e6"/></radialGradient></defs>`;
    { const [cx, cy] = proj(brainG, A.brain.face), r = 86, o = blink(t, 1.3);
      const [ax, ay] = proj(brainG, A.brain.armR), [lx, ly] = proj(brainG, A.brain.armL), wave = Math.sin(t * 3.2) * 18;
      s += limb([[lx, ly], [lx + 50, ly + 45], [lx + 105, ly + 55]], 9, 1.5);
      s += limb([[ax, ay], [ax + 75, ay - 22], [ax + 128, ay - 70 + wave]], 9, 2.0);
      s += eye(cx - r * 1.02, cy, r, cx - r * 0.72, cy + r * 0.3, o) + eye(cx + r * 1.02, cy, r, cx + r * 0.95, cy + r * 0.35, o);
      s += path(`M${cx - r * 1.65},${cy - r * 1.05} L${cx - r * 0.55},${cy - r * 1.08}`, 24) + path(`M${cx + r * 0.62},${cy - r * 1.08} L${cx + r * 1.65},${cy - r * 1.05}`, 24);
      s += path(`M${cx - r * 0.62},${cy + r * 1.15} L${cx + r * 0.95},${cy + r * 1.18}`, 4.5); }
    { const [cx, cy] = proj(heartG, A.heart.face), r = 63, o = blink(t, 2.1), look = -0.62 + 0.08 * Math.sin(t * 1.5);
      const [ax, ay] = proj(heartG, A.heart.armL), [bx, by] = proj(heartG, A.heart.armR);
      s += limb([[ax, ay], [ax - 55, ay + 70]], 8.5, 1.4) + limb([[bx, by], [bx + 20, by + 95]], 8.5, 1.4);
      s += eye(cx - r * 1.0, cy, r, cx - r * 1.0 + r * look, cy + r * 0.05, o) + eye(cx + r * 1.05, cy, r, cx + r * 1.05 + r * look, cy + r * 0.08, o);
      s += path(`M${cx - r * 1.75},${cy - r * 0.95} Q${cx - r * 1.2},${cy - r * 1.6} ${cx - r * 0.65},${cy - r * 1.15}`, 15) + path(`M${cx + r * 0.7},${cy - r * 1.2} Q${cx + r * 1.3},${cy - r * 1.65} ${cx + r * 1.75},${cy - r * 0.95}`, 15);
      s += path(`M${cx - r * 0.85},${cy + r * 1.27} L${cx + r * 0.75},${cy + r * 1.27}`, 4); }
    svg.innerHTML = s;
    const gl = renderer.getContext(), px = new Uint8Array(4); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); // wait for GPU
  }
  return { draw };
}
