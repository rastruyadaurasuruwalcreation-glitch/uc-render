
// Original scene: Swiss lever escapement macro (mechanism-explainer niche). Units: millimetres.
// Velocity-eligible content only: every moving part is a rigid mesh; no hairspring here (deformation is not velocity-eligible).
import * as THREE from 'three';
import { setup, makeRenderFrame, hermite, keys, V, rng, canvasTex, loadFonts } from './uc_kit3d.js';
import { escState } from './escapement.js';
const T = await (await fetch('/timeline.json')).json();
const E = T.escapement, LOOK = T.look;
await loadFonts();
const ctx = setup(T, LOOK), { scene, renderer } = ctx;

// ---------- materials
const steel = new THREE.MeshPhysicalMaterial({ color: '#c9d3dc', metalness: 1, roughness: 0.22 });
const steelBlue = new THREE.MeshPhysicalMaterial({ color: '#3a5f9e', metalness: 0.9, roughness: 0.3 });   // heat-blued screws
const gold = new THREE.MeshPhysicalMaterial({ color: '#d8a84e', metalness: 1, roughness: 0.28 });
const ruby = new THREE.MeshPhysicalMaterial({ color: '#b3122c', roughness: 0.06, metalness: 0, transmission: 0.25, thickness: 0.3, ior: 1.77, clearcoat: 1, emissive: '#2a0006' });
const R = rng(11);
const perlage = canvasTex(2048, 2048, (g, w, h) => {          // circular graining on the main plate
  g.fillStyle = '#3d4248'; g.fillRect(0, 0, w, h);
  for (let y = 0; y < h + 60; y += 46) for (let x = (y / 46 % 2) * 23; x < w + 60; x += 46) {
    const gr = g.createRadialGradient(x, y, 2, x, y, 34); gr.addColorStop(0, '#62686e'); gr.addColorStop(0.55, '#363b40'); gr.addColorStop(1, '#53595f');
    g.fillStyle = gr; g.beginPath(); g.arc(x, y, 34, 0, 7); g.fill(); }
  for (let i = 0; i < 9000; i++) { g.fillStyle = `rgba(0,0,0,${R() * 0.05})`; g.fillRect(R() * w, R() * h, 2, 2); }
});
perlage.wrapS = perlage.wrapT = THREE.RepeatWrapping; perlage.repeat.set(3, 3);
const plateMat = new THREE.MeshPhysicalMaterial({ map: perlage, metalness: 0.8, roughness: 0.55 });
const roughnessCote = new THREE.MeshPhysicalMaterial({ color: '#b9c0c7', metalness: 1, roughness: 0.18 });

// ---------- main plate
const plate = new THREE.Mesh(new THREE.CylinderGeometry(16, 16, 0.6, 160), plateMat); plate.position.set(0, -0.5, 0); plate.receiveShadow = true; scene.add(plate);
const jewel = (x, z, y = -0.18) => { const c = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.6, 0.12, 48), gold); c.position.set(x, y, z); scene.add(c);
  const j = new THREE.Mesh(new THREE.SphereGeometry(0.32, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2), ruby); j.scale.y = 0.35; j.position.set(x, y + 0.06, z); scene.add(j); };

// ---------- escape wheel (15 club teeth), centre at EW
const EW = V(E.layout.wheel), LV = V(E.layout.lever), BW = V(E.layout.balance);
const wheelShape = new THREE.Shape(); const RT = 2.6, RR = 2.05, N = 15;
for (let k = 0; k < N; k++) { const a0 = k * 2 * Math.PI / N, a = s => [Math.cos(a0 + s) , Math.sin(a0 + s)];
  const p = (r, s) => { const [c, sn] = a(s); return [r * c, r * sn]; };
  const pts = [p(RR, 0), p(RT, 0.10), p(RT * 0.985, 0.19), p(RR, 0.30), p(RR, 2 * Math.PI / N)];
  pts.forEach(([x, y], j) => (k === 0 && j === 0) ? wheelShape.moveTo(x, y) : wheelShape.lineTo(x, y)); }
const hole = (r, x = 0, y = 0) => { const hp = new THREE.Path(); hp.absarc(x, y, r, 0, Math.PI * 2, true); return hp; };
for (let k = 0; k < 4; k++) { const a0 = k * Math.PI / 2 + 0.16, a1 = a0 + Math.PI / 2 - 0.32, hp = new THREE.Path();
  hp.absarc(0, 0, 1.72, a1, a0, true); hp.absarc(0, 0, 0.42, a0 + 0.35, a1 - 0.35, false); hp.closePath(); wheelShape.holes.push(hp); }
const ext = (s, d) => new THREE.ExtrudeGeometry(s, { depth: d, bevelEnabled: true, bevelThickness: 0.015, bevelSize: 0.015, bevelSegments: 2, curveSegments: 24 }).rotateX(-Math.PI / 2);
const wheel = new THREE.Mesh(ext(wheelShape, 0.12), new THREE.MeshPhysicalMaterial({ color: '#9aa5b0', metalness: 1, roughness: 0.38 })); wheel.position.copy(EW); wheel.castShadow = true; scene.add(wheel);
const arbor = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.6, 24), steel); arbor.position.copy(EW).add(V([0, 0.1, 0])); scene.add(arbor);
jewel(EW.x, EW.z);

// ---------- pallet lever (anchor + two ruby pallets + fork), pivot at LV
const lever = new THREE.Group(); lever.position.copy(LV); scene.add(lever);
const ls = new THREE.Shape(); ls.moveTo(-1.9, 0.25); ls.lineTo(1.9, 0.25); ls.lineTo(1.6, -0.3); ls.lineTo(0.22, -0.25); ls.lineTo(0.18, -3.6);
ls.lineTo(0.45, -3.9); ls.lineTo(0.12, -4.25); ls.lineTo(-0.12, -4.25); ls.lineTo(-0.45, -3.9); ls.lineTo(-0.18, -3.6); ls.lineTo(-0.22, -0.25); ls.lineTo(-1.6, -0.3); ls.closePath();
ls.holes.push(hole(0.18));
const lv = new THREE.Mesh(ext(ls, 0.1), new THREE.MeshPhysicalMaterial({ color: '#7f8a95', metalness: 1, roughness: 0.42 })); lv.castShadow = true; lever.add(lv);
for (const s of [-1, 1]) { const p = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.12, 0.95), ruby); p.position.set(s * 1.55, 0.06, -0.45); p.rotation.y = -s * 0.35; lever.add(p); }
jewel(LV.x, LV.z);
for (const s of [-1, 1]) { const pin = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.5, 16), gold); pin.position.copy(LV).add(V([s * 0.75, 0.15, 3.65])); scene.add(pin); }   // banking pins

// ---------- balance wheel (rim partly in frame, rigid), roller with ruby impulse pin
const bal = new THREE.Group(); bal.position.copy(BW); scene.add(bal);
const rim = new THREE.Mesh(new THREE.TorusGeometry(6.2, 0.2, 20, 160), gold); rim.rotation.x = Math.PI / 2; rim.scale.z = 0.7; rim.castShadow = true; bal.add(rim);
for (let k = 0; k < 3; k++) { const arm = new THREE.Mesh(new THREE.BoxGeometry(0.35, 0.16, 6.1), gold); arm.position.y = 0; arm.rotation.y = k * 2 * Math.PI / 3; arm.translateZ(3.05); bal.add(arm); }
for (let k = 0; k < 8; k++) { const a = k * Math.PI / 4, sc = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.42, 16), k % 2 ? gold : steelBlue);
  sc.position.set(6.55 * Math.cos(a), 0, 6.55 * Math.sin(a)); sc.rotation.z = Math.PI / 2; sc.rotation.y = -a; bal.add(sc); }
const roller = new THREE.Mesh(new THREE.CylinderGeometry(0.75, 0.75, 0.14, 40), steel); bal.add(roller);
const ipin = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.45, 12), ruby); ipin.position.set(0, 0.1, -0.62); bal.add(ipin);
const cock = new THREE.Mesh(new THREE.CylinderGeometry(1.6, 1.8, 0.5, 48), roughnessCote); cock.position.copy(BW).add(V([0, 1.0, 0])); cock.castShadow = true; scene.add(cock);   // balance cock hub covers the spring stud
jewel(BW.x, BW.z, 1.27);

// ---------- light: warm key (brass), cool rim (steel blue), soft fill
scene.add(new THREE.HemisphereLight('#bcd0ff', '#2a2116', LOOK.hemi));
const key = new THREE.SpotLight('#ffd9a0', LOOK.key, 80, 0.5, 0.6, 0); key.position.set(-22, 7, 6); key.target.position.set(0, 0, 0); key.castShadow = true;
key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0004; scene.add(key, key.target);
const rimL = new THREE.SpotLight('#8fb4ff', LOOK.rim, 80, 0.6, 0.7, 0); rimL.position.set(14, 9, 16); scene.add(rimL);

// ---------- state and camera (R5 push-in, R9 weighted ease)
function setState(t) { const s = escState(t, E); bal.rotation.y = s.balance; lever.rotation.y = s.lever; wheel.rotation.y = s.wheel; arbor.rotation.y = s.wheel; }
const camP = hermite.bind(null, keys(T.camera.pos)), camT = hermite.bind(null, keys(T.camera.target));
const camAt = t => ({ p: camP(t), target: camT(t), fov: T.camera.fov });
const focusAt = t => V(T.camera.focus);
const probes = t => { setState(t); scene.updateMatrixWorld(true);
  return [ipin.getWorldPosition(new THREE.Vector3()), V([EW.x + RT, EW.y, EW.z]).applyAxisAngle(V([0, 1, 0]), 0), rim.localToWorld(V([6.2, 0, 0]))]; };
makeRenderFrame(ctx, LOOK, { t0: 0, fps: T.fps, setState, camAt, focusAt, probes });
window.escTelemetry = t => escState(t, E);
window.info = { ready: true, W: ctx.W, H: ctx.H };
