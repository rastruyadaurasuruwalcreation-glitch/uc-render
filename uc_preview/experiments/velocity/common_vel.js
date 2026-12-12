// Eighth Server V2: shared render core (original code). This module reuses the approved Sorting Station mechanisms,
// copying functions only, never the scene:
//   M1 Hermite paths, M3 eased camera + focus pull, M7 adaptive sub-frame accumulation (shutter 0.5) with R2 jitter,
//   M8 look stack (fog, bloom, Bokeh DOF, vignette, grain, ACES).
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { TexturePass } from 'three/addons/postprocessing/TexturePass.js';
import { BokehPass } from 'three/addons/postprocessing/BokehPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { FXAAShader } from 'three/addons/shaders/FXAAShader.js';
import { SMAAPass } from 'three/addons/postprocessing/SMAAPass.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

export const clamp01 = u => Math.max(0, Math.min(1, u));
export const ease = u => { u = clamp01(u); return u * u * (3 - 2 * u); };
export const ease5 = u => { u = clamp01(u); return u * u * u * (u * (u * 6 - 15) + 10); };
export const ramp = (t, a, b) => ease((t - a) / (b - a));
export const V = a => new THREE.Vector3(...a);
export function rng(s) { return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; }

// M1: keys [{t, p:Vector3, v?:Vector3 (units/s)}], C1 in time
export function hermite(keys, t) {
  if (t <= keys[0].t) return keys[0].p.clone();
  const n = keys.length; if (t >= keys[n - 1].t) return keys[n - 1].p.clone();
  let i = 0; while (t > keys[i + 1].t) i++;
  const a = keys[i], b = keys[i + 1], dt = b.t - a.t, u = (t - a.t) / dt;
  const tan = j => { const k = keys[j]; if (k.v) return k.v.clone(); if (j === 0 || j === n - 1) return new THREE.Vector3();
    return keys[j + 1].p.clone().sub(keys[j - 1].p).divideScalar(keys[j + 1].t - keys[j - 1].t); };
  const m0 = tan(i).multiplyScalar(dt), m1 = tan(i + 1).multiplyScalar(dt), u2 = u * u, u3 = u2 * u;
  return a.p.clone().multiplyScalar(2 * u3 - 3 * u2 + 1).add(m0.multiplyScalar(u3 - 2 * u2 + u))
    .add(b.p.clone().multiplyScalar(-2 * u3 + 3 * u2)).add(m1.multiplyScalar(u3 - u2));
}
export const keys = arr => arr.map(k => ({ t: k[0], p: V(k[1]), v: k[2] ? V(k[2]) : undefined }));

// canvas texture helper
export function canvasTex(w, h, draw, srgb = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); draw(g, w, h);
  const t = new THREE.CanvasTexture(c); if (srgb) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}
export async function loadFonts() {
  const F = [['UCSans', 'fonts/NimbusSans-Regular.otf', '400'], ['UCSans', 'fonts/NimbusSans-Bold.otf', '700'],
    ['UCMono', 'fonts/NimbusMonoPS-Regular.otf', '400'], ['UCMono', 'fonts/NimbusMonoPS-Bold.otf', '700']];
  for (const [fam, url, wt] of F) { try { const f = new FontFace(fam, `url(${url})`, { weight: wt }); await f.load(); document.fonts.add(f); } catch (e) {} }
}

export function setup(T, look) {
  let HP = {}; try { HP = JSON.parse(decodeURIComponent(location.hash.slice(1) || '{}')); } catch (e) {}
  const Q = Object.assign({}, look.quality[HP.quality || 'final']);
  const W = window.innerWidth, H = window.innerHeight;
  const renderer = new THREE.WebGLRenderer({ antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(1); renderer.setSize(W, H);
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = look.exposure;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  document.body.appendChild(renderer.domElement);
  const scene = new THREE.Scene(); scene.background = new THREE.Color(look.background);
  scene.fog = new THREE.FogExp2(look.fog_color || look.background, look.fog_density);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture; scene.environmentIntensity = look.env_intensity;
  const camera = new THREE.PerspectiveCamera(look.fov, W / H, 0.01, 120);
  return { HP, Q, W, H, renderer, scene, camera };
}

// M7 + M8: accumulation and post. setState(t), camAt(t) -> {p, target, fov?}, focusAt(t) -> world point, probes(t) -> [Vector3]
export function makeRenderFrame(ctx, look, { t0, fps, setState, camAt, focusAt, probes }) {
  const { Q, W, H, renderer, scene, camera } = ctx;
  const applyCam = (cam, t) => { const c = camAt(t); cam.position.copy(c.p); cam.up.set(0, 1, 0); cam.lookAt(c.target);
    if (c.roll) cam.rotateZ(c.roll); if (c.fov && cam.fov !== c.fov) { cam.fov = c.fov; cam.updateProjectionMatrix(); } cam.updateMatrixWorld(); return c; };
  const rtOpt = { type: THREE.HalfFloatType, depthBuffer: true, samples: Q.msaa };
  const sampleRT = new THREE.WebGLRenderTarget(W, H, rtOpt), accumRT = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, depthBuffer: false });
  const accMat = new THREE.ShaderMaterial({ uniforms: { tex: { value: sampleRT.texture }, w: { value: 1 } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=vec4(position.xy,0.,1.); }',
    fragmentShader: 'uniform sampler2D tex; uniform float w; varying vec2 vUv; void main(){ gl_FragColor=vec4(texture2D(tex,vUv).rgb*w,1.); }',
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendEquation: THREE.AddEquation, depthTest: false, depthWrite: false, transparent: true });
  const qScene = new THREE.Scene(); qScene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), accMat));
  const qCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const composer = new EffectComposer(renderer); composer.setPixelRatio(1); composer.setSize(W, H);
  composer.addPass(new TexturePass(accumRT.texture));
  // VELOCITY CANDIDATE (isolated test, not production): per-object screen velocity from deterministic shutter-open/close
  // states (idea from gkjohnson motionBlurPass, MIT), then a gather blur along it. Params via URL hash: vel, aa, n, centre.
  const HP = ctx.HP, VEL = !!HP.vel, AA = HP.aa || '', NOVR = HP.n | 0, CENTRE = !!HP.centre;
  const velRT = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, depthBuffer: true });
  const vpA = new THREE.Matrix4(), vpB = new THREE.Matrix4(), velMats = new Map();
  const velVS = `uniform mat4 mA, mB, vpA, vpB; varying vec4 cA; varying vec4 cB;
    #ifdef USE_INSTANCING
    attribute mat4 iA; attribute mat4 iB;
    #endif
    void main(){ vec4 p = vec4(position, 1.);
    #ifdef USE_INSTANCING
      cA = vpA * mA * iA * p; cB = vpB * mB * iB * p; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * p;
    #else
      cA = vpA * mA * p; cB = vpB * mB * p; gl_Position = projectionMatrix * modelViewMatrix * p;
    #endif
    }`;
  const velFS = `varying vec4 cA; varying vec4 cB; void main(){
    vec2 v = (cA.w > 0. && cB.w > 0.) ? (cB.xy / cB.w - cA.xy / cA.w) * 0.5 : vec2(0.); gl_FragColor = vec4(v, 0., 1.); }`;
  const blur = new ShaderPass({ uniforms: { tDiffuse: { value: null }, tVel: { value: velRT.texture }, res: { value: new THREE.Vector2(W, H) } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
    fragmentShader: `uniform sampler2D tDiffuse, tVel; uniform vec2 res; varying vec2 vUv;
      void main(){ vec2 v = texture2D(tVel, vUv).xy; float L = length(v * res);
        // cheap 4-neighbour max dilation so trailing edges also blur (no depth weighting: known limit)
        for (int k = 0; k < 4; k++) { vec2 o = vec2(k == 0 ? 6. : k == 1 ? -6. : 0., k == 2 ? 6. : k == 3 ? -6. : 0.) / res;
          vec2 w = texture2D(tVel, vUv + o).xy; float Lw = length(w * res); if (Lw > L) { v = w; L = Lw; } }
        if (L > 0.12 * res.x) { v *= 0.12 * res.x / L; L = 0.12 * res.x; }
        if (L < 0.5) { gl_FragColor = texture2D(tDiffuse, vUv); return; }
        vec3 acc = vec3(0.); float n = 0.;
        for (int i = 0; i < 48; i++) { float fi = float(i); if (fi >= min(48., ceil(L))) break;
          acc += texture2D(tDiffuse, vUv + v * ((fi + 0.5) / ceil(min(48., L)) - 0.5)).rgb; n += 1.; }
        gl_FragColor = vec4(acc / n, 1.); }` });
  blur.uniforms.tVel.value = velRT.texture;   // ShaderPass clones uniforms and drops render-target textures
  if (blur.uniforms.tVel.value !== velRT.texture) throw new Error('velocity texture not bound');   // regression guard: run 48839399396
  if (VEL) composer.addPass(blur);
  function snap(tt, cam) { setState(tt); applyCam(cam, tt); scene.updateMatrixWorld(true); const m = new Map();
    scene.traverse(o => { if (o.isMesh) m.set(o, { w: o.matrixWorld.clone(), n: o.isInstancedMesh ? o.count : 0, a: o.isInstancedMesh ? o.instanceMatrix.array.slice(0, o.count * 16) : null }); });
    return m; }
  function velocityPass(i) {
    const a = tOf(i - Q.shutter / 2), b = tOf(i + Q.shutter / 2);
    const SA = snap(a, ca), SB = snap(b, cb); const t = tOf(i); setState(t); applyCam(camera, t); scene.updateMatrixWorld(true);
    vpA.multiplyMatrices(ca.projectionMatrix, ca.matrixWorldInverse); vpB.multiplyMatrices(cb.projectionMatrix, cb.matrixWorldInverse);
    const restore = []; let mismatched = 0, skipped = 0;
    scene.traverse(o => {
      if (o.isPoints || o.isLine || o.isSprite) { skipped++; return; }
      if (!o.isMesh) return; const A = SA.get(o), B = SB.get(o), mat = Array.isArray(o.material) ? o.material[0] : o.material;
      if (mat.transparent && A.w.equals(B.w) && !o.isInstancedMesh) { restore.push([o, o.material, o.visible]); o.visible = false; return; } // static glow/shaft: let what is behind keep its velocity
      let vm = velMats.get(o);
      if (!vm) { vm = new THREE.ShaderMaterial({ uniforms: { mA: { value: new THREE.Matrix4() }, mB: { value: new THREE.Matrix4() }, vpA: { value: vpA }, vpB: { value: vpB } },
        vertexShader: velVS, fragmentShader: velFS, side: mat.side, transparent: mat.transparent, depthWrite: !mat.transparent, blending: THREE.NoBlending }); velMats.set(o, vm); }
      vm.uniforms.mA.value.copy(A.w); vm.uniforms.mB.value.copy(B.w);
      if (o.isInstancedMesh) { const g = o.geometry, cnt = o.instanceMatrix.count;
        if (!g.attributes.iA) { g.setAttribute('iA', new THREE.InstancedBufferAttribute(new Float32Array(cnt * 16), 16)); g.setAttribute('iB', new THREE.InstancedBufferAttribute(new Float32Array(cnt * 16), 16)); }
        const ok = A.n === o.count && B.n === o.count, cur = o.instanceMatrix.array.subarray(0, o.count * 16);
        if (ok) { g.attributes.iA.array.set(A.a); g.attributes.iB.array.set(B.a); }
        else { mismatched++;   // birth/death re-indexed the list: match each current instance to its nearest one at shutter open/close
          const near = (S, k) => { let best = -1, bd = 1e30; for (let j = 0; j < S.n; j++) { const dx = S.a[j * 16 + 12] - cur[k * 16 + 12], dy = S.a[j * 16 + 13] - cur[k * 16 + 13], dz = S.a[j * 16 + 14] - cur[k * 16 + 14], d = dx * dx + dy * dy + dz * dz; if (d < bd) { bd = d; best = j; } } return best; };
          for (let k = 0; k < o.count; k++) { const ja = near(A, k), jb = near(B, k);
            g.attributes.iA.array.set(ja < 0 ? cur.subarray(k * 16, k * 16 + 16) : A.a.subarray(ja * 16, ja * 16 + 16), k * 16);
            g.attributes.iB.array.set(jb < 0 ? cur.subarray(k * 16, k * 16 + 16) : B.a.subarray(jb * 16, jb * 16 + 16), k * 16); } }
        g.attributes.iA.needsUpdate = g.attributes.iB.needsUpdate = true; }
      restore.push([o, o.material, o.visible]); o.material = vm;
    });
    const bg = scene.background, fog = scene.fog; scene.background = null; scene.fog = null;
    const au = renderer.shadowMap.autoUpdate; renderer.shadowMap.autoUpdate = false;   // velocity needs no shadow maps
    renderer.setRenderTarget(velRT); renderer.setClearColor(0x000000, 0); renderer.clear(); renderer.render(scene, camera); renderer.shadowMap.autoUpdate = au;
    scene.background = bg; scene.fog = fog; for (const [o, m, v] of restore) { o.material = m; o.visible = v; }
    return { mismatched, skipped };
  }
  const bokeh = new BokehPass(scene, camera, { focus: 3, aperture: look.dof_aperture, maxblur: look.dof_maxblur });
  if (Q.dof) composer.addPass(bokeh);
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(W, H), look.bloom_strength, look.bloom_radius, look.bloom_threshold));
  const grade = new ShaderPass({ uniforms: { tDiffuse: { value: null }, vig: { value: look.vignette }, grain: { value: Q.grain ? look.grain : 0 }, seed: { value: 0 }, aspect: { value: W / H }, lift: { value: look.lift || 0 } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
    fragmentShader: `uniform sampler2D tDiffuse; uniform float vig, grain, seed, aspect, lift; varying vec2 vUv;
      float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)) + seed) * 43758.5453); }
      void main(){ vec3 c = texture2D(tDiffuse, vUv).rgb; vec2 d = (vUv-0.5)*vec2(aspect,1.); float r = dot(d,d);
        c *= mix(1., smoothstep(1.3, 0.12, r), vig); c += lift*vec3(0.55,0.75,1.0); c *= 1. + grain*(h(vUv*1024.)-0.5); gl_FragColor = vec4(c,1.); }` });
  composer.addPass(grade); composer.addPass(new OutputPass());
  if (AA === 'fxaa') { const fx = new ShaderPass(FXAAShader); fx.uniforms['resolution'].value.set(1 / W, 1 / H); composer.addPass(fx); }
  if (AA === 'smaa') composer.addPass(new SMAAPass());
  const px = new Uint8Array(4), half = new Uint16Array(4);
  const sync = rt => rt ? renderer.readRenderTargetPixels(rt, 0, 0, 1, 1, half) : renderer.getContext().readPixels(0, 0, 1, 1, renderer.getContext().RGBA, renderer.getContext().UNSIGNED_BYTE, px);
  const tOf = f => t0 + f / fps;
  const scr = (p, cam) => { const v = p.clone().project(cam); return [(v.x + 1) / 2 * W, (1 - v.y) / 2 * H, v.z]; };
  const ca = camera.clone(), cb = camera.clone();
  function motionPx(f) {
    const a = tOf(f - Q.shutter / 2), b = tOf(f + Q.shutter / 2); applyCam(ca, a); applyCam(cb, b);
    const pa = probes(a), pb = probes(b); let m = 0;
    for (let k = 0; k < pa.length; k++) { const sa = scr(pa[k], ca), sb = scr(pb[k], cb); if (Math.abs(sa[2]) < 1 && Math.abs(sb[2]) < 1) m = Math.max(m, Math.hypot(sa[0] - sb[0], sa[1] - sb[1])); }
    return m;
  }
  const R2 = k => [((0.5 + k * 0.7548776662) % 1) - 0.5, ((0.5 + k * 0.5698402909) % 1) - 0.5];
  window.renderFrame = (i) => {
    const s0 = performance.now(), mpx = motionPx(i);
    const N = NOVR || Math.max(Q.min_samples, Math.min(Q.max_samples, Math.ceil(mpx / Q.px_per_sample)));
    renderer.setRenderTarget(accumRT); renderer.setClearColor(0x000000, 1); renderer.clear();
    for (let s = 0; s < N; s++) {
      const f = (N === 1 || CENTRE) ? i : i - Q.shutter / 2 + Q.shutter * (s + 0.5) / N, t = tOf(f);
      setState(t); applyCam(camera, t);
      if (Q.jitter) { const j = R2(s + 1); camera.setViewOffset(W, H, j[0], j[1], W, H); }
      renderer.setRenderTarget(sampleRT); renderer.setClearColor(scene.background, 1); renderer.clear(); renderer.render(scene, camera);
      camera.clearViewOffset();
      accMat.uniforms.w.value = 1 / N; renderer.setRenderTarget(accumRT); renderer.autoClear = false; renderer.render(qScene, qCam); renderer.autoClear = true;
    }
    sync(accumRT); const s1 = performance.now(); let vinfo = null;
    if (VEL) { vinfo = velocityPass(i); sync(velRT); }
    const s2 = performance.now();
    const t = tOf(i); setState(t); applyCam(camera, t);          // centre-of-shutter state for the DOF depth pass
    bokeh.uniforms['focus'].value = camera.position.distanceTo(focusAt(t)); bokeh.uniforms['aspect'].value = W / H;
    grade.uniforms.seed.value = (i * 0.618) % 1 * 100;
    renderer.setRenderTarget(null); composer.render(); sync(null); const s3 = performance.now();
    return { ms: s3 - s0, vt: { color_ms: s1 - s0, vel_ms: s2 - s1, post_ms: s3 - s2, info: vinfo }, url: renderer.domElement.toDataURL('image/png'), samples: N, motion_px: mpx };
  };
  window.telemetry = (i) => ({ i, t: tOf(i), motion_px: motionPx(i) });
  setState(t0); applyCam(camera, t0); renderer.compile(scene, camera);
}
