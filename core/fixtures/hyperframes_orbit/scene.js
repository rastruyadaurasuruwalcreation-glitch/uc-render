// uc fixture scene: draw(t) is a pure function of composition time t (no clock, no rAF, no Math.random).
// - a lit icosahedron orbiting a fixed point (WebGL, transparent clear -> alpha 0 where nothing is drawn)
// - an unlit green anchor marker at a known 3D point; the SVG overlay draws a magenta ring at the same point projected
//   in JS (anchor projection check) and an SVG text label
// - an unlit colour patch rendered by WebGL (#cc6633, not tone mapped) next to a DOM patch (#3366cc)
// - #code: 8 squares = binary frame index round(t*30), so every output frame reports the time it was drawn for
import * as THREE from "three";
const W = 640, H = 360, FPS = 30, NS = "http://www.w3.org/2000/svg";
export async function build(canvas, svg, code) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1); renderer.setSize(W, H, false); renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NoToneMapping;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, W / H, 0.1, 100); camera.position.set(0, 1.2, 6); camera.lookAt(0, 0.4, 0);
  scene.add(new THREE.HemisphereLight(0xdde6ff, 0x302020, 1.2));
  const key = new THREE.DirectionalLight(0xffffff, 2.0); key.position.set(3, 5, 4); scene.add(key);
  const body = new THREE.Mesh(new THREE.IcosahedronGeometry(0.7, 1), new THREE.MeshStandardMaterial({ color: 0x8899aa, roughness: 0.4, metalness: 0.1, flatShading: true }));
  scene.add(body);
  const anchor = new THREE.Mesh(new THREE.SphereGeometry(0.08, 24, 16), new THREE.MeshBasicMaterial({ color: 0x00ff00, toneMapped: false }));
  scene.add(anchor);
  const patch = new THREE.Mesh(new THREE.PlaneGeometry(0.5, 0.5), new THREE.MeshBasicMaterial({ color: new THREE.Color("#cc6633"), toneMapped: false }));
  patch.position.set(1.9, 1.4, 0); scene.add(patch);
  const ring = document.createElementNS(NS, "circle"); ring.setAttribute("r", "12"); ring.setAttribute("fill", "none");
  ring.setAttribute("stroke", "#ff00ff"); ring.setAttribute("stroke-width", "3"); svg.appendChild(ring);
  const label = document.createElementNS(NS, "text"); label.setAttribute("font-family", "sans-serif"); label.setAttribute("font-size", "20");
  label.setAttribute("fill", "#ffffff"); label.textContent = "UC"; svg.appendChild(label);
  const bits = []; for (let b = 0; b < 8; b++) { const i = document.createElement("i"); code.appendChild(i); bits.push(i); }
  const v = new THREE.Vector3();
  function draw(t) {
    const a = t * Math.PI;                                   // half a turn per second
    body.position.set(Math.cos(a) * 1.6, 0.4, Math.sin(a) * 1.6); body.rotation.set(a, a * 0.7, 0);
    anchor.position.set(Math.cos(a + Math.PI) * 1.2, 0.2 + 0.3 * Math.sin(a), Math.sin(a + Math.PI) * 1.2);
    renderer.render(scene, camera);
    v.copy(anchor.position).project(camera);
    const x = (v.x + 1) / 2 * W, y = (1 - v.y) / 2 * H;
    ring.setAttribute("cx", x.toFixed(3)); ring.setAttribute("cy", y.toFixed(3));
    label.setAttribute("x", (x + 16).toFixed(3)); label.setAttribute("y", (y - 16).toFixed(3));
    svg.dataset.anchor = `${x.toFixed(3)},${y.toFixed(3)}`;
    const n = Math.round(t * FPS); bits.forEach((el, b) => el.className = (n >> (7 - b)) & 1 ? "on" : "");
  }
  draw(0);
  return { draw };
}
