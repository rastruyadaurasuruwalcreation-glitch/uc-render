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
    const N = Math.max(Q.min_samples, Math.min(Q.max_samples, Math.ceil(mpx / Q.px_per_sample)));
    renderer.setRenderTarget(accumRT); renderer.setClearColor(0x000000, 1); renderer.clear();
    for (let s = 0; s < N; s++) {
      const f = N === 1 ? i : i - Q.shutter / 2 + Q.shutter * (s + 0.5) / N, t = tOf(f);
      setState(t); applyCam(camera, t);
      if (Q.jitter) { const j = R2(s + 1); camera.setViewOffset(W, H, j[0], j[1], W, H); }
      renderer.setRenderTarget(sampleRT); renderer.setClearColor(scene.background, 1); renderer.clear(); renderer.render(scene, camera);
      camera.clearViewOffset();
      accMat.uniforms.w.value = 1 / N; renderer.setRenderTarget(accumRT); renderer.autoClear = false; renderer.render(qScene, qCam); renderer.autoClear = true;
    }
    const t = tOf(i); setState(t); applyCam(camera, t);          // centre-of-shutter state for the DOF depth pass
    bokeh.uniforms['focus'].value = camera.position.distanceTo(focusAt(t)); bokeh.uniforms['aspect'].value = W / H;
    grade.uniforms.seed.value = (i * 0.618) % 1 * 100;
    renderer.setRenderTarget(null); composer.render(); renderer.getContext().finish();
    return { ms: performance.now() - s0, url: renderer.domElement.toDataURL('image/png'), samples: N, motion_px: mpx };
  };
  window.telemetry = (i) => ({ i, t: tOf(i), motion_px: motionPx(i) });
  setState(t0); applyCam(camera, t0); renderer.compile(scene, camera);
}
