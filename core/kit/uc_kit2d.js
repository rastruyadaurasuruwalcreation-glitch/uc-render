// UC shared 2D kit v1: Canvas mechanisms used by html2d shots (rendered by the core's threejs adapter, which drives any HTML page).
// R3 type-on title, R2 lens-wipe mask, weighted easing. Fonts from ./fonts (shipped with the scene).
export const clamp01 = u => Math.max(0, Math.min(1, u));
export const ease = u => { u = clamp01(u); return u * u * (3 - 2 * u); };
export async function loadFonts() {
  for (const [fam, url, wt] of [['UCSans', 'fonts/NimbusSans-Regular.otf', '400'], ['UCSans', 'fonts/NimbusSans-Bold.otf', '700'], ['UCMono', 'fonts/NimbusMonoPS-Bold.otf', '700']]) {
    const f = new FontFace(fam, `url(${url})`, { weight: wt }); await f.load(); document.fonts.add(f); }
}
// R3: characters appear over `frames` frames from frame f0; returns the visible substring
export const typeOn = (text, f, f0, frames) => text.slice(0, Math.round(text.length * clamp01((f - f0) / frames)));
// R2: circular reveal radius (px) growing from 0 to cover the frame, eased
export const wipeRadius = (u, W, H) => ease(u) * Math.hypot(W, H);
// one canvas page: draw(g, i, W, H) per frame, returns the PNG the adapter expects
export function mountCanvas(draw) {
  const W = window.innerWidth, H = window.innerHeight, c = document.createElement('canvas'); c.width = W; c.height = H; document.body.appendChild(c);
  const g = c.getContext('2d'); window.renderFrame = i => { g.save(); draw(g, i, W, H); g.restore(); return { url: c.toDataURL('image/png') }; };
  return { W, H };
}
