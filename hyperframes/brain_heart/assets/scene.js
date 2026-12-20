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
import { buildHeart } from './heart_sdf.js';
import STYLE from '../style_profile.v1.json' with { type: 'json' };

const W = 1920, H = 1080;
const STYLE_BG = STYLE.style_parameters.palette_hex[0];
const STYLE_INK = STYLE.style_parameters.palette_hex.at(-1);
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

// ---------- shot parameters (tuned against the reference by side-by-side comparison) ----------
const CAM = { y: 3.7, ly: 2.92 }, TBL = { r: 4.7 };
const WIN = { x: 8.1, top: 6.9, bot: 6.4 }, VM = { x: -7.4, z: -4.2, ry: 0.22 };
const BR = { pos: [-2.43, 3.05, -4.2], s: 2.76 }, HT = { pos: [3.72, 4.12, -4.2], s: 2.55, ry: 0 };
const BUB = [1.6, 7.55, -5.5], HEART_RES = 150;
const FACE = { brain: [710, 462], brainArmL: [465, 590], brainArmR: [940, 600], heart: [1315, 435], heartArmL: [1240, 590], heartArmR: [1490, 575] };
const LOOK = { aperture: 0.001, maxblur: 0.009, bloom: 0.1, sat: 1.2 };
// ---------- original canvas textures (2D drawing API, seeded) ----------
function rng(seed) { let s = seed; return () => (s = (s * 48271) % 2147483647) / 2147483647; }
function drawTex(w, h, fn, srgb = true) { const c = document.createElement('canvas'); c.width = w; c.height = h; fn(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); t.anisotropy = 8; if (srgb) t.colorSpace = THREE.SRGBColorSpace; return t; }
// snack packet: original generic design (colour field, swoosh band, round badge, blank "brand" plate, crinkle shading)
const PACKS = [['#f2c12e', '#d8342c', '#2c64c8'], ['#d8342c', '#f6d14a', '#ffffff'], ['#2c64c8', '#f2c12e', '#e8463c'], ['#e9632a', '#ffe7a8', '#7a2a8a'],
  ['#7a2a8a', '#f4a83a', '#ffffff'], ['#1f9a6a', '#ffd84a', '#d8342c'], ['#c9305a', '#ffffff', '#2c3a8a'], ['#f4f0e6', '#d8342c', '#2c64c8']];
function packTex(k) { const r = rng(101 + k * 17), [a, b, c] = PACKS[k % PACKS.length];
  return drawTex(128, 192, (g, w, h) => {
    g.fillStyle = a; g.fillRect(0, 0, w, h);
    g.fillStyle = b; g.beginPath(); g.moveTo(0, h * (0.55 + 0.1 * r())); g.bezierCurveTo(w * 0.4, h * 0.35, w * 0.6, h * 0.8, w, h * (0.45 + 0.1 * r())); g.lineTo(w, h); g.lineTo(0, h); g.fill();
    g.fillStyle = c; g.beginPath(); g.arc(w * (0.35 + 0.3 * r()), h * (0.62 + 0.1 * r()), w * (0.2 + 0.08 * r()), 0, 7); g.fill();
    g.fillStyle = '#ffffff'; g.beginPath(); g.roundRect(w * 0.2, h * 0.17, w * 0.6, h * 0.13, 8); g.fill();
    g.fillStyle = b === '#ffffff' ? c : b; for (let i = 0; i < 2; i++) g.fillRect(w * 0.2, h * (0.2 + i * 0.07), w * (0.6 - i * 0.2), h * 0.04);
    for (let i = 0; i < 10; i++) { g.fillStyle = `rgba(${r() < 0.5 ? '255,255,255' : '20,10,30'},${0.15 + 0.2 * r()})`; g.beginPath(); g.arc(w * r(), h * (0.4 + 0.6 * r()), 2 + 5 * r(), 0, 7); g.fill(); }
    const sh = g.createLinearGradient(0, 0, 0, h); sh.addColorStop(0, 'rgba(255,255,255,0.45)'); sh.addColorStop(0.07, 'rgba(0,0,0,0.25)'); sh.addColorStop(0.12, 'rgba(0,0,0,0)');
    sh.addColorStop(0.9, 'rgba(0,0,0,0)'); sh.addColorStop(0.95, 'rgba(0,0,0,0.3)'); sh.addColorStop(1, 'rgba(255,255,255,0.4)'); g.fillStyle = sh; g.fillRect(0, 0, w, h);
    const sv = g.createLinearGradient(0, 0, w, 0); sv.addColorStop(0, 'rgba(0,0,0,0.25)'); sv.addColorStop(0.3, 'rgba(255,255,255,0.12)'); sv.addColorStop(0.7, 'rgba(0,0,0,0)'); sv.addColorStop(1, 'rgba(0,0,0,0.3)');
    g.fillStyle = sv; g.fillRect(0, 0, w, h); }); }
// pillow-shaped bag geometry: rounded box squeezed at the top/bottom seams
function bagGeo(w, h, d) { const g = new RoundedBoxGeometry(w, h, d, 4, Math.min(w, d) * 0.45), p = g.attributes.position;
  for (let i = 0; i < p.count; i++) { const y = p.getY(i) / (h / 2); p.setZ(i, p.getZ(i) * (1 - 0.75 * Math.pow(Math.abs(y), 6))); } g.computeVertexNormals(); return g; }

export async function build(canvas, svg) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, preserveDrawingBuffer: true });
  renderer.setSize(W, H, false); renderer.setPixelRatio(1);
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0; renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); const BG = new THREE.Color(STYLE_BG); scene.background = BG; scene.fog = new THREE.FogExp2(BG, 0.011);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture; scene.environmentIntensity = 0.4;
  const cam = new THREE.PerspectiveCamera(STYLE.style_parameters.camera_fov_degrees, W / H, 0.1, 100); cam.position.set(0, CAM.y, 13.0); cam.lookAt(0, CAM.ly, 0); cam.updateMatrixWorld(true);

  // textures: tissue wall (soft cells), stone table (wavy strata)
  const wallCol = canvasTex(1024, 512, (u, v) => { const n = fbm(u * 6, v * 3, 0.2, 5), m = fbm(u * 22, v * 11, 4.1, 3), cell = Math.abs(fbm(u * 14, v * 7, 9.3, 2));
    let c = mix3([190, 98, 104], [232, 140, 140], sm(-0.4, 0.45, n + 0.5 * m)); return mix3(c, [190, 98, 104], sm(0.06, 0.0, cell) * 0.12); });
  const wallBump = canvasTex(1024, 512, (u, v) => { const n = 128 + 90 * fbm(u * 30, v * 15, 1.3, 4) - 30 * sm(0.06, 0.0, Math.abs(fbm(u * 14, v * 7, 9.3, 2))); return [n, n, n]; }, false);
  const strata = (u, v, sc) => { const w = fbm(u * 5 * sc, v * 4, 3.3, 3); return fbm(u * 6 * sc, v * 36 + w * 4, 7.7, 5); };
  const stoneCol = canvasTex(1024, 512, (u, v) => { const s = strata(u, v, 1), f = fbm(u * 40, v * 40, 2.2, 3);
    let c = mix3([190, 94, 106], [220, 124, 132], sm(-0.4, 0.4, s)); c = mix3(c, [236, 154, 158], sm(0.25, 0.5, s) * 0.45); return mix3(c, [170, 82, 92], sm(0.15, 0.35, f) * 0.3); });
  const stoneBump = canvasTex(1024, 512, (u, v) => { const n = 128 + 90 * strata(u, v, 1) + 70 * fbm(u * 90, v * 90, 5.5, 3) + 40 * fbm(u * 200, v * 200, 1.5, 2); return [n, n, n]; }, false);

  // lights: warm soft key upper-left, pink fill, cool-ish rim
  scene.add(new THREE.HemisphereLight('#ffe6e0', '#b0505e', 0.8));
  const key = new THREE.DirectionalLight('#fff0e2', 2.3); key.position.set(-5, 9, 8); key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048); key.shadow.radius = 18; key.shadow.blurSamples = 16; key.shadow.bias = -0.0005;
  Object.assign(key.shadow.camera, { left: -10, right: 10, top: 10, bottom: -4, near: 1, far: 35 }); scene.add(key);
  const fill = new THREE.DirectionalLight('#ffc8cc', 0.75); fill.position.set(7, 3, 7); scene.add(fill);
  const rim = new THREE.DirectionalLight('#fff2ee', 1.4); rim.position.set(3, 7, -8); scene.add(rim);

  const T = { y: 1.6, z: 1.35, r: TBL.r, thick: 0.5, ped_r: TBL.r * 0.66, ped_h: 2.4 }, FLOOR = T.y - T.ped_h;
  // room
  const wallMat = new THREE.MeshStandardMaterial({ map: wallCol, bumpMap: wallBump, bumpScale: 5, roughness: 0.88 });
  const back = new THREE.Mesh(new THREE.PlaneGeometry(26, 22), wallMat); back.position.set(-7.6, 7, -7.5); back.receiveShadow = true; scene.add(back);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(40, 30), new THREE.MeshStandardMaterial({ color: '#cf8288', roughness: 0.95, bumpMap: wallBump, bumpScale: 2 }));
  floor.rotation.x = -Math.PI / 2; floor.position.y = FLOOR; floor.receiveShadow = true; scene.add(floor);

  // right: fleshy rounded doorway/window onto magenta vessels (upper right)
  { const g = new THREE.Group(); g.position.set(WIN.x, FLOOR, -7.0); g.rotation.y = -0.32; scene.add(g);
    const R = 2.4, top = WIN.top, bot = WIN.bot, rimPts = []; for (let i = 0; i <= 80; i++) { const a = Math.PI * i / 80; rimPts.push(new THREE.Vector3(-R * Math.cos(a), top + R * Math.sin(a), 0)); }
    const path = new THREE.CatmullRomCurve3([new THREE.Vector3(-R, bot, 0), ...rimPts, new THREE.Vector3(R, bot, 0)]);
    const fleshMat = new THREE.MeshPhysicalMaterial({ map: wallCol, bumpMap: wallBump, bumpScale: 2, roughness: 0.55, color: '#ffe2e2', sheen: 0.6, sheenColor: new THREE.Color('#ffd0d0'), clearcoat: 0.2 });
    for (const [r, z] of [[0.85, 0.35], [0.45, 0.95]]) { const m = new THREE.Mesh(new THREE.TubeGeometry(path, 300, r, 40), fleshMat); m.position.z = z; m.castShadow = m.receiveShadow = true; g.add(m); }
    // sill under the window
    const sill = new THREE.Mesh(new THREE.CapsuleGeometry(0.6, 2 * R, 12, 32), fleshMat); sill.rotation.z = Math.PI / 2; sill.position.set(0, bot, 0.4); g.add(sill);
    const sky = drawTex(512, 512, (c, w, h) => { const gr = c.createLinearGradient(0, 0, w, h); gr.addColorStop(0, '#6a4aa8'); gr.addColorStop(0.5, '#a65aa6'); gr.addColorStop(1, '#d87aa8'); c.fillStyle = gr; c.fillRect(0, 0, w, h); });
    const win = new THREE.Mesh(new THREE.PlaneGeometry(8, 10), new THREE.MeshBasicMaterial({ map: sky, fog: false })); win.position.set(0, top, -2.4); g.add(win);
    const vcols = ['#d82a5a', '#c01e48', '#e8487a', '#a8184a', '#f0608a'];
    let sd = 23; const rr = () => (sd = (sd * 48271) % 2147483647) / 2147483647;
    for (let k = 0; k < 22; k++) { const pts = []; let x = -3.2 + rr() * 6.4, y = bot - 0.5 + rr() * 6; const dx = (rr() - 0.5) * 1.6, dy = (rr() - 0.3) * 1.8, z0 = -2.2 + rr() * 1.6;
      for (let i = 0; i < 6; i++) { pts.push(new THREE.Vector3(x, y, z0 + (rr() - 0.5) * 0.4)); x += dx + (rr() - 0.5) * 1.4; y += dy + (rr() - 0.5) * 1.4; }
      const vmat = new THREE.MeshPhysicalMaterial({ color: vcols[k % 5], roughness: 0.3, clearcoat: 0.6, emissive: '#5a0820', emissiveIntensity: 0.6, sheen: 0.5, sheenColor: new THREE.Color('#ff9ab8') });
      g.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 100, 0.14 + rr() * 0.22, 20), vmat)); }
    const lamp = new THREE.PointLight('#ff9ad0', 6, 9, 1.5); lamp.position.set(0, top, -1); g.add(lamp);
    const sh = new THREE.Shape(); sh.moveTo(-12, -2); sh.lineTo(12, -2); sh.lineTo(12, 18); sh.lineTo(-12, 18); sh.lineTo(-12, -2);
    const hole = new THREE.Path(); hole.moveTo(-R, bot); hole.lineTo(-R, top); hole.absarc(0, top, R, Math.PI, 0, true); hole.lineTo(R, bot); hole.lineTo(-R, bot); sh.holes.push(hole);
    const wm = new THREE.Mesh(new THREE.ShapeGeometry(sh, 64), wallMat); wm.position.z = -0.05; wm.receiveShadow = true; g.add(wm); }

  // left: vending machine (steel frame, glass front, shelves of bagged snacks, side control panel)
  { const vm = new THREE.Group(); vm.position.set(VM.x, FLOOR, VM.z); vm.rotation.y = VM.ry; scene.add(vm);
    const steel = new THREE.MeshPhysicalMaterial({ color: '#bcc0cc', roughness: 0.28, metalness: 0.85, clearcoat: 0.6, clearcoatRoughness: 0.2 });
    const body = new THREE.Mesh(new RoundedBoxGeometry(3.4, 9.6, 1.8, 5, 0.12), steel); body.position.y = 4.8; body.castShadow = true; vm.add(body);
    const inside = new THREE.Mesh(new THREE.BoxGeometry(2.3, 7.1, 0.04), new THREE.MeshStandardMaterial({ color: '#2c2834', roughness: 0.7 })); inside.position.set(-0.5, 5.1, 0.92); vm.add(inside);
    const backlight = new THREE.PointLight('#fff4e8', 1.2, 4, 1.2); backlight.position.set(-0.5, 7.5, 1.3); vm.add(backlight);
    let sd = 7; const rr = () => (sd = (sd * 48271) % 2147483647) / 2147483647, packMats = PACKS.map((_, k) => new THREE.MeshPhysicalMaterial({ map: packTex(k), roughness: 0.35, metalness: 0.1, clearcoat: 0.4, clearcoatRoughness: 0.2, envMapIntensity: 0.6 }));
    for (let r = 0; r < 6; r++) { const y0 = 1.9 + r * 1.12;
      const shelf = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.05, 0.5), steel); shelf.position.set(-0.5, y0 - 0.1, 1.15); vm.add(shelf);
      const lab = new THREE.Mesh(new THREE.BoxGeometry(2.1, 0.1, 0.02), new THREE.MeshStandardMaterial({ color: '#e6f2de', emissive: '#7ac07a', emissiveIntensity: 0.15 })); lab.position.set(-0.5, y0 - 0.16, 1.4); vm.add(lab);
      for (let c = 0; c < 3; c++) { const pk = new THREE.Mesh(bagGeo(0.6, 0.86, 0.26), packMats[Math.floor(rr() * PACKS.length)]);
        pk.position.set(-1.22 + c * 0.72, y0 + 0.36, 1.12); pk.rotation.set(-0.12, (rr() - 0.5) * 0.3, (rr() - 0.5) * 0.12); pk.castShadow = true; vm.add(pk); } }
    const glass = new THREE.Mesh(new THREE.PlaneGeometry(2.3, 7.1), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.15, metalness: 0, transparent: true, opacity: 0.05, envMapIntensity: 0.15, depthWrite: false }));
    glass.position.set(-0.5, 5.1, 1.46); vm.add(glass);
    const frame = (w, h, x, y) => { const m = new THREE.Mesh(new RoundedBoxGeometry(w, h, 0.14, 2, 0.04), steel); m.position.set(x, y, 1.0); m.scale.z = 4; vm.add(m); };
    frame(2.5, 0.16, -0.5, 8.7); frame(2.5, 0.16, -0.5, 1.5); frame(0.16, 7.3, -1.7, 5.1); frame(0.16, 7.3, 0.7, 5.1);
    const panel = (w, h, x, y, c, e = 0, rough = 0.4) => { const m = new THREE.Mesh(new RoundedBoxGeometry(w, h, 0.08, 2, 0.03), new THREE.MeshStandardMaterial({ color: c, emissive: c, emissiveIntensity: e, roughness: rough })); m.position.set(x, y, 0.92); vm.add(m); return m; };
    panel(0.72, 1.3, 1.2, 8.0, '#ff4a6e', 0.7); panel(0.5, 0.1, 1.2, 8.3, '#ffd0d8', 0.6); panel(0.5, 0.1, 1.2, 7.7, '#ffd0d8', 0.6);
    panel(0.72, 0.6, 1.2, 6.9, '#24204a', 0.0, 0.2); panel(0.4, 0.18, 1.2, 6.9, '#c0283a', 0.9);
    panel(0.72, 1.55, 1.2, 5.6, '#1c3070', 0.05, 0.3);
    for (let i = 0; i < 3; i++) { const b = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.15, 0.08, 32), new THREE.MeshStandardMaterial({ color: ['#3ac8d0', '#c8d6e0', '#c8d6e0'][i], emissive: ['#3ac8d0', '#405060', '#405060'][i], emissiveIntensity: 0.4, roughness: 0.3, metalness: 0.4 }));
      b.rotation.x = Math.PI / 2; b.position.set(1.2, 6.1 - i * 0.45, 0.98); vm.add(b); }
    panel(0.32, 0.32, 1.03, 4.4, '#ff8a22', 0.35); panel(0.32, 0.32, 1.37, 4.4, '#ff8a22', 0.35);
    panel(0.66, 0.2, 1.2, 3.75, '#c8ccd6', 0, 0.3); panel(0.5, 0.06, 1.2, 3.75, '#30343e');
    panel(2.3, 0.7, -0.5, 0.9, '#3a3644', 0, 0.5); }

  // table: big round stone slab with thick rounded edge + pedestal
  { const stone = new THREE.MeshStandardMaterial({ map: stoneCol, bumpMap: stoneBump, bumpScale: 5, roughness: 0.66 }); stoneCol.wrapS = stoneBump.wrapS = THREE.RepeatWrapping; stoneCol.repeat.set(3, 1); stoneBump.repeat.set(3, 1);
    const prof = []; const th = T.thick; prof.push(new THREE.Vector2(0.001, -th / 2));
    for (let i = 0; i <= 24; i++) { const a = -Math.PI / 2 + Math.PI * i / 24; prof.push(new THREE.Vector2(T.r - th * 0.42 + th * 0.42 * Math.cos(a) , th / 2 * Math.sin(a))); }
    const rimM = new THREE.Mesh(new THREE.LatheGeometry(prof, 220), stone); rimM.position.set(0, T.y, T.z); rimM.castShadow = rimM.receiveShadow = true; scene.add(rimM);
    const capCol = stoneCol.clone(), capB = stoneBump.clone(); capCol.repeat.set(2, 2); capB.repeat.set(2, 2); capCol.needsUpdate = capB.needsUpdate = true;
    const cap = new THREE.Mesh(new THREE.CircleGeometry(T.r - th * 0.42 + 0.002, 220), new THREE.MeshStandardMaterial({ map: capCol, bumpMap: capB, bumpScale: 5, roughness: 0.62 }));
    cap.rotation.x = -Math.PI / 2; cap.position.set(0, T.y + th / 2, T.z); cap.receiveShadow = true; scene.add(cap);
    const pedP = []; for (let i = 0; i <= 16; i++) { const t = i / 16; pedP.push(new THREE.Vector2(T.ped_r * (1 + 0.04 * t) + 0.12 * Math.sin(Math.PI * t) * 0, -T.ped_h * t)); } pedP.push(new THREE.Vector2(0.001, -T.ped_h));
    const ped = new THREE.Mesh(new THREE.LatheGeometry(pedP, 160), stone); ped.position.set(0, T.y, T.z); ped.castShadow = ped.receiveShadow = true; scene.add(ped); }

  // bubble (top centre, partly out of frame)
  const bubble = new THREE.Mesh(new THREE.SphereGeometry(0.62, 64, 48), new THREE.MeshPhysicalMaterial({ color: '#ffffff', roughness: 0.0, metalness: 0, iridescence: 1, iridescenceIOR: 1.33, iridescenceThicknessRange: [200, 600], transmission: 1, thickness: 0.02, ior: 1.05, envMapIntensity: 2.5, specularIntensity: 1 }));
  scene.add(bubble);

  // ---------- brain (HRA atlas, CC BY 4.0): saturated salmon, deep sulci, soft subsurface-like glow ----------
  const bg = await loadModel('brain_hra.glb', { exclude: 'cerebell|vermis|pons|medulla|peduncle|midbrain|aqueduct|olfactory|tegmentum|nuclear_complex|thalam|hippocamp|amygd|caud|putamen|pallid|accumb|claustrum|basal_forebrain|septal|stria|insular|piriform', smooth: 10, cavity: 10, rot: [0, -0.9, 0], stretch: [1, 0.98, 1.02] });
  { const p = bg.attributes.position.array, cav = bg.userData.cavity, N = p.length / 3, col = new Float32Array(N * 3);
    const deep = [0.6, 0.12, 0.17], base = [0.95, 0.36, 0.40], top = [1.0, 0.52, 0.52];
    for (let i = 0; i < N; i++) { const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2]; let c = mix3(deep, base, sm(0.08, 0.62, cav[i])); c = mix3(c, top, sm(0.6, 1, cav[i]) * 0.45);
      const m = 0.035 * fbm(x * 8, y * 8, z * 8, 2); col[i * 3] = lin(c[0] + m); col[i * 3 + 1] = lin(c[1] + m * 0.6); col[i * 3 + 2] = lin(c[2] + m * 0.6); }
    bg.setAttribute('color', new THREE.BufferAttribute(col, 3)); }
  const brainMat = new THREE.MeshPhysicalMaterial({ vertexColors: true, roughness: 0.38, sheen: 0.5, sheenColor: new THREE.Color('#ff8088'), sheenRoughness: 0.45, clearcoat: 0.3, clearcoatRoughness: 0.35,
    emissive: new THREE.Color('#5a1410'), emissiveIntensity: 0.35 });
  const brain = new THREE.Mesh(bg, brainMat); brain.castShadow = brain.receiveShadow = true;
  const brainG = new THREE.Group(); brainG.add(brain); brainG.position.set(...BR.pos); brainG.scale.setScalar(BR.s); scene.add(brainG);

  // ---------- heart: original procedural SDF heart (hollow vessels with open rims) ----------
  const hg = buildHeart({ res: HEART_RES });
  const heartMat = new THREE.MeshPhysicalMaterial({ vertexColors: true, roughness: 0.42, sheen: 0.45, sheenColor: new THREE.Color('#ffb0a8'), sheenRoughness: 0.5, clearcoat: 0.35, clearcoatRoughness: 0.3,
    emissive: new THREE.Color('#3a0c08'), emissiveIntensity: 0.25 });
  const heart = new THREE.Mesh(hg, heartMat); heart.castShadow = heart.receiveShadow = true;
  const heartG = new THREE.Group(); heartG.add(heart); heartG.position.set(...HT.pos); heartG.rotation.y = HT.ry; heartG.scale.setScalar(HT.s); scene.add(heartG);

  // ---------- post: AO, depth of field, bloom, warm grade, vignette ----------
  const rt = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, rt); composer.setPixelRatio(1); composer.setSize(W, H);
  composer.addPass(new RenderPass(scene, cam));
  const ao = new GTAOPass(scene, cam, W, H); ao.updateGtaoMaterial({ radius: 0.4, distanceExponent: 1.5, thickness: 1, scale: 1.2, samples: 16 }); ao.blendIntensity = 0.8; composer.addPass(ao);
  composer.addPass(new BokehPass(scene, cam, { focus: cam.position.distanceTo(new THREE.Vector3(0.6, 3.6, -4.2)), aperture: LOOK.aperture, maxblur: LOOK.maxblur }));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(W, H), LOOK.bloom, 0.55, 0.9));
  composer.addPass(new ShaderPass({ uniforms: { tDiffuse: { value: null } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
    fragmentShader: `uniform sampler2D tDiffuse; varying vec2 vUv;
      void main(){ vec3 c = texture2D(tDiffuse, vUv).rgb; float l = dot(c, vec3(.299,.587,.114));
        c = mix(vec3(l), c, ${LOOK.sat.toFixed(3)}); c *= vec3(1.03, 0.95, 0.99); c += vec3(0.01, 0.0, 0.006);
        vec2 d = vUv - .5; c *= 1. - .28 * dot(d, d) * 2.; gl_FragColor = vec4(c, 1.); }` }));
  composer.addPass(new OutputPass());

  // ---------- face + limb anchors (screen targets -> surface points, found once by raycast) ----------
  scene.updateMatrixWorld(true);
  const ray = new THREE.Raycaster();
  function anchorAt(group, sx, sy) {
    const c = group.getWorldPosition(new THREE.Vector3()).project(cam), cx = (c.x + 1) / 2 * W, cy = (1 - c.y) / 2 * H;
    for (let k = 0; k <= 40; k++) { const x = sx + (cx - sx) * k / 40, y = sy + (cy - sy) * k / 40;
      ray.setFromCamera(new THREE.Vector2(x / W * 2 - 1, 1 - y / H * 2), cam); const hit = ray.intersectObject(group, true)[0];
      if (hit) return group.worldToLocal(hit.point.clone()); }
    throw new Error('anchor miss ' + sx + ',' + sy); }
  const A = {
    brain: { face: anchorAt(brainG, ...FACE.brain), armR: anchorAt(brainG, ...FACE.brainArmR), armL: anchorAt(brainG, ...FACE.brainArmL) },
    heart: { face: anchorAt(heartG, ...FACE.heart), armL: anchorAt(heartG, ...FACE.heartArmL), armR: anchorAt(heartG, ...FACE.heartArmR) },
  };
  const proj = (group, local) => { const p = local.clone(); group.localToWorld(p); p.project(cam); return [(p.x + 1) / 2 * W, (1 - p.y) / 2 * H]; };
  const INK = STYLE_INK, LIMB = STYLE_INK;
  const eye = (cx, cy, r, px, py, open) => { const ry = r * 1.0 * open; let s = `<ellipse cx="${cx}" cy="${cy}" rx="${r}" ry="${Math.max(ry, 3)}" fill="url(#ew)" stroke="${INK}" stroke-width="${(r * 0.075).toFixed(1)}"/>`;
    if (open > 0.35) s += `<circle cx="${px}" cy="${cy + (py - cy) * open}" r="${r * .12}" fill="#07080f"/><circle cx="${px - r * .035}" cy="${cy + (py - cy) * open - r * .045}" r="${r * .03}" fill="#fff"/>`; return s; };
  const path = (d, w, c = INK) => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
  const limb = (pts, w = 9, fist = 1.9) => path('M' + pts.map(p => p.map(v => v.toFixed(1)).join(',')).join(' L'), w, LIMB) + `<circle cx="${pts.at(-1)[0]}" cy="${pts.at(-1)[1]}" r="${w * fist}" fill="${LIMB}"/>`;
  const blink = (t, at) => { const d = Math.abs(t - at); return d > 0.09 ? 1 : d / 0.09; };

  function draw(t) {
    const beat = Math.pow(Math.max(0, Math.sin(t * Math.PI * 2 * 1.1)), 6);
    heartG.scale.setScalar(HT.s * (1 + 0.02 * beat));
    bubble.position.set(...BUB);
    scene.updateMatrixWorld(true); composer.render();
    let s = `<defs><radialGradient id="ew" cx="44%" cy="36%" r="72%"><stop offset="70%" stop-color="#fff"/><stop offset="100%" stop-color="#c9cde4"/></radialGradient></defs>`;
    { const [cx, cy] = proj(brainG, A.brain.face), r = 88, o = blink(t, 9);
      const [ax, ay] = proj(brainG, A.brain.armR), [lx, ly] = proj(brainG, A.brain.armL);
      s += limb([[lx, ly], [lx + 52, ly + 38], [lx + 118, ly + 52]], 10, 1.25);
      s += limb([[ax, ay], [ax + 72, ay - 22], [ax + 128, ay - 62]], 10, 2.0);
      s += eye(cx - r * 1.02, cy, r, cx - r * 0.6, cy + r * 0.36, o) + eye(cx + r * 1.02, cy, r, cx + r * 0.98, cy + r * 0.36, o);
      s += path(`M${cx - r * 1.62},${cy - r * 0.98} L${cx - r * 0.42},${cy - r * 0.95}`, 26) + path(`M${cx + r * 0.62},${cy - r * 0.95} L${cx + r * 1.62},${cy - r * 0.93}`, 26);
      s += path(`M${cx - r * 0.65},${cy + r * 1.22} L${cx + r * 0.88},${cy + r * 1.24}`, 4.5); }
    { const [cx, cy] = proj(heartG, A.heart.face), r = 63, o = blink(t, 9), look = -0.86;
      const [ax, ay] = proj(heartG, A.heart.armL), [bx, by] = proj(heartG, A.heart.armR);
      s += limb([[ax, ay], [ax - 58, ay + 58]], 9, 1.3) + limb([[bx, by], [bx + 22, by + 92]], 9, 1.0);
      s += eye(cx - r * 1.03, cy, r, cx - r * 1.03 + r * look, cy + r * 0.08, o) + eye(cx + r * 1.03, cy, r, cx + r * 1.03 + r * (look + 0.06), cy + r * 0.1, o);
      s += path(`M${cx - r * 1.72},${cy - r * 1.18} Q${cx - r * 1.15},${cy - r * 1.95} ${cx - r * 0.62},${cy - r * 1.42}`, 13) + path(`M${cx + r * 0.62},${cy - r * 1.52} Q${cx + r * 1.2},${cy - r * 1.98} ${cx + r * 1.62},${cy - r * 1.3}`, 13);
      s += path(`M${cx - r * 0.82},${cy + r * 1.2} L${cx + r * 0.78},${cy + r * 1.2}`, 4); }
    svg.innerHTML = s;
    const gl = renderer.getContext(), px = new Uint8Array(4); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
  }
  return { draw };
}
