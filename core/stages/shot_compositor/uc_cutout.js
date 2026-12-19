// UC cutout performance kit v1 (MIT). Generic, deterministic Canvas 2D drawing for "textured body + flat vector face and
// limbs" characters placed on a set plate. Ported from the private rig proofs (rig.js v0.1: rubber-hose limbs, gaze,
// blinks; face2.js v2: eyes, lids, brows, Rhubarb-coded mouths, emotion mixing) and generalised: no character, set or
// episode is hard-coded. Every value comes from data: a character's face/limb design (uc.cutout_character/1), its body
// render + anchors (asset stage), and a pose (uc.pose/1). Pure: drawShot(ctx, shot, assets) depends only on its inputs.
export const VERSION = 'uc.cutout/1.0.0';
const lerp = (a, b, k) => a + (b - a) * k;
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));

// Mouth openings per Rhubarb code (A..H, X). top/bot = lip positions as a fraction of mouth width; round = pucker.
export const MOUTH = {
  X: { closed: true }, A: { closed: true, press: true },
  B: { w: .78, top: -.06, bot: .10, teeth: 'both' },
  C: { w: .82, top: -.12, bot: .26, teeth: 'top', tongue: .45 },
  D: { w: .92, top: -.16, bot: .46, teeth: 'top', tongue: .6 },
  E: { w: .56, top: -.12, bot: .26, round: .6, tongue: .35 },
  F: { w: .36, top: -.10, bot: .16, round: 1 },
  G: { w: .74, top: -.06, bot: .10, teeth: 'bite' },
  H: { w: .80, top: -.12, bot: .30, teeth: 'top', tongueUp: true },
  // non-speech expressions share the slot
  smile: { closed: true, smile: .6 }, smug: { closed: true, smile: .35, skew: .45 }, frown: { closed: true, smile: -.5 },
  grimace: { w: .9, top: -.08, bot: .14, teeth: 'both', wavy: true }, gasp: { w: .42, top: -.16, bot: .34, round: .9 },
};

// emotion presets: brows (h = raise in eye radii, a = angle rad, + = inner end up), lid (0 open..1 shut), lidTilt, pupil scale
export const EMOTION = {
  neutral: { hl: 0, hr: 0, al: 0, ar: 0, lid: .08, tilt: 0, pupil: 1 },
  accuse: { hl: .55, hr: -.05, al: -.1, ar: -.32, lid: .12, tilt: .18, pupil: .95 },  // one brow up, one pressed: "gotcha"
  wary: { hl: -.05, hr: .1, al: -.18, ar: -.05, lid: .3, tilt: .1, pupil: .9 },
  smug: { hl: .15, hr: .35, al: -.05, ar: .05, lid: .48, tilt: -.05, pupil: .9 },
  dismay: { hl: .5, hr: .5, al: .42, ar: .42, lid: 0, tilt: -.12, pupil: .62 },      // worried brows, shrunken pupils
};
function emo(name, k = 1) {
  const n = EMOTION.neutral, e = EMOTION[name] || n, o = {};
  for (const key in n) o[key] = lerp(n[key], e[key], k);
  return o;
}

// ---------- geometry helpers ----------
// local body-image pixel -> plate pixel, given the body placement transform T {x, y, s, sx, sy, rot, px, py}
export function bodyToPlate(T, p) {
  let x = (p[0] - T.px) * T.s * T.sx, y = (p[1] - T.py) * T.s * T.sy;
  const c = Math.cos(T.rot), s = Math.sin(T.rot);
  return [T.x + x * c - y * s, T.y + x * s + y * c];
}
function applyBody(ctx, T) { ctx.translate(T.x, T.y); ctx.rotate(T.rot); ctx.scale(T.s * T.sx, T.s * T.sy); ctx.translate(-T.px, -T.py); }

// rubber hose: shoulder -> hand, constant length, bows AWAY from the body centre (fixes elbows flipping into the torso)
function hose(ctx, a, b, len, centre, width, color, line) {
  const dx = b[0] - a[0], dy = b[1] - a[1], d = Math.max(1e-3, Math.hypot(dx, dy));
  const slack = Math.sqrt(Math.max(0, len * len - d * d)) * .38;
  let nx = -dy / d, ny = dx / d;
  const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
  if ((mx + nx - centre[0]) ** 2 + (my + ny - centre[1]) ** 2 < (mx - nx - centre[0]) ** 2 + (my - ny - centre[1]) ** 2) { nx = -nx; ny = -ny; }
  const c1 = [a[0] + dx * .3 + nx * slack, a[1] + dy * .3 + ny * slack], c2 = [a[0] + dx * .7 + nx * slack, a[1] + dy * .7 + ny * slack];
  ctx.lineCap = 'round';
  for (const [w, col] of [[width + 2 * line, '#1b1f36'], [width, color]]) {
    ctx.strokeStyle = col; ctx.lineWidth = w; ctx.beginPath(); ctx.moveTo(...a); ctx.bezierCurveTo(...c1, ...c2, ...b); ctx.stroke();
  }
  return Math.atan2(b[1] - c2[1], b[0] - c2[0]);   // tangent at the hand
}

// mitten hands: open, point, fist, flat (palm down on a surface), wave. r = hand radius. ang = limb tangent.
function hand(ctx, p, ang, kind, r, color, line, flip) {
  ctx.save(); ctx.translate(...p); ctx.rotate(ang); if (flip) ctx.scale(1, -1);
  ctx.fillStyle = color; ctx.strokeStyle = '#1b1f36'; ctx.lineWidth = line; ctx.lineJoin = 'round';
  const blob = (x, y, rx, ry, a = 0) => { ctx.beginPath(); ctx.ellipse(x, y, rx, ry, a, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); };
  if (kind === 'point') { blob(r * 1.25, -r * .05, r * .95, r * .26); blob(r * .2, 0, r * .8, r * .72); blob(r * .35, r * .55, r * .36, r * .22, .5); }
  else if (kind === 'fist') blob(r * .3, 0, r * .78, r * .7);
  else if (kind === 'flat') { blob(r * .55, 0, r * 1.05, r * .42); blob(r * .1, -r * .42, r * .32, r * .18, -.7); }
  else { // open
    for (const a of [-.75, -.25, .25, .75]) blob(r * .55 + Math.cos(a) * r * .55, Math.sin(a) * r * .75, r * .42, r * .2, a);
    blob(r * .1, 0, r * .72, r * .64); blob(-r * .05, -r * .7, r * .34, r * .18, -1.1);
  }
  ctx.restore();
}

// ---------- face ----------
function eye(ctx, F, side, E, gaze, blink, skin) {
  const ex = side < 0 ? F.eye_r : F.eye_l, rx = F.eye_rx, ry = F.eye_ry, L = F.line;
  const [cx, cy] = ex;
  ctx.lineWidth = L; ctx.strokeStyle = '#1b1f36';
  ctx.fillStyle = '#fbfbf7'; ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2); ctx.fill();
  ctx.save(); ctx.clip();
  const pr = F.pupil_r * E.pupil, px = cx + gaze[0] * (rx - pr - L), py = cy + gaze[1] * (ry - pr - L);
  ctx.fillStyle = '#16182a'; ctx.beginPath(); ctx.arc(px, py, pr, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.arc(px - pr * .35, py - pr * .4, pr * .3, 0, Math.PI * 2); ctx.fill();
  const lid = Math.max(E.lid, blink), tilt = E.tilt * side, ly = cy - ry + 2 * ry * lid;
  if (lid > .01) { ctx.fillStyle = skin; ctx.beginPath(); ctx.moveTo(cx - rx - 2, ly - tilt * rx - 2 * ry); ctx.lineTo(cx + rx + 2, ly + tilt * rx - 2 * ry);
    ctx.lineTo(cx + rx + 2, ly + tilt * rx); ctx.lineTo(cx - rx - 2, ly - tilt * rx); ctx.closePath(); ctx.fill(); }
  ctx.restore();
  ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2); ctx.stroke();
  if (lid > .01 && lid < .995) { ctx.lineWidth = L * 1.2; ctx.beginPath(); ctx.moveTo(cx - rx * .97, ly - tilt * rx); ctx.lineTo(cx + rx * .97, ly + tilt * rx); ctx.stroke(); }
  // brow: thick, separate, the main acting tool. side -1 = character's right (screen left)
  const h = (side < 0 ? E.hr : E.hl) * ry, a = side < 0 ? E.ar : E.al;
  ctx.save(); ctx.translate(cx, cy - ry - F.brow_gap - h); ctx.rotate(side * a);
  ctx.strokeStyle = '#1b1f36'; ctx.lineCap = 'round'; ctx.lineWidth = F.brow_w;
  ctx.beginPath(); ctx.moveTo(-rx * .7, ry * .08); ctx.quadraticCurveTo(0, -ry * .14, rx * .7, ry * .08); ctx.stroke(); ctx.restore();
}

function mouth(ctx, F, code) {
  const S = MOUTH[code] || MOUTH.X, W = F.mouth_w, L = F.line, [mx, my] = F.mouth;
  ctx.save(); ctx.translate(mx, my); ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.strokeStyle = '#1b1f36';
  if (S.closed) {
    const hw = W * (S.press ? .38 : .44), sm = (S.smile || 0) * W * .22, sk = (S.skew || 0) * W * .16;
    ctx.lineWidth = L * (S.press ? 1.5 : 1.15); ctx.beginPath(); ctx.moveTo(-hw, -sm * .6 + sk);
    ctx.quadraticCurveTo(0, sm * .9, hw, -sm * .6 - sk); ctx.stroke();
    if (S.press) { ctx.lineWidth = L * .7; ctx.beginPath(); ctx.moveTo(-hw * .3, W * .06); ctx.quadraticCurveTo(0, W * .1, hw * .3, W * .06); ctx.stroke(); }
    ctx.restore(); return;
  }
  const hw = W * S.w * .5 * (1 - .3 * (S.round || 0)), top = S.top * W, bot = S.bot * W, r = S.round || 0;
  const path = () => { ctx.beginPath(); ctx.moveTo(-hw, lerp(0, (top + bot) / 2, r * .8));
    ctx.bezierCurveTo(-hw * .6, top * 1.25, hw * .6, top * 1.25, hw, lerp(0, (top + bot) / 2, r * .8));
    if (S.wavy) { for (let k = 1; k <= 12; k++) { const u = k / 12; ctx.lineTo(hw - 2 * hw * u, bot * .75 * Math.sin(Math.PI * u) + W * .018 * Math.sin(u * 22)); } }
    else ctx.bezierCurveTo(hw * .7, bot * 1.3, -hw * .7, bot * 1.3, -hw, lerp(0, (top + bot) / 2, r * .8));
    ctx.closePath(); };
  path(); ctx.fillStyle = '#3a0d17'; ctx.fill(); ctx.save(); ctx.clip();
  const h = bot - top;
  if (S.tongue) { ctx.fillStyle = '#e8707e'; ctx.beginPath(); ctx.ellipse(0, bot, hw * .62, h * S.tongue * .55, 0, 0, Math.PI * 2); ctx.fill(); }
  if (S.tongueUp) { ctx.fillStyle = '#e8707e'; ctx.beginPath(); ctx.ellipse(0, top + h * .35, hw * .35, h * .3, 0, 0, Math.PI * 2); ctx.fill(); }
  ctx.fillStyle = '#fbfbf7';
  if (S.teeth === 'top' || S.teeth === 'both' || S.teeth === 'bite') ctx.fillRect(-hw, top * 1.4, 2 * hw, (S.teeth === 'bite' ? h * .75 : h * .28) - top * .4);
  if (S.teeth === 'both') { ctx.fillRect(-hw, bot - h * .42, 2 * hw, h); ctx.strokeStyle = '#c9c4c0'; ctx.lineWidth = L * .5;
    ctx.beginPath(); ctx.moveTo(-hw, (top + bot) / 2); ctx.lineTo(hw, (top + bot) / 2); ctx.stroke(); ctx.strokeStyle = '#1b1f36'; }
  ctx.restore(); ctx.lineWidth = L; path(); ctx.stroke(); ctx.restore();
}

// ---------- props and FX (flat vector, outlined like the faces) ----------
function prop(ctx, p, k) {
  ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.rot || 0); const s = p.size * k, L = Math.max(2, s * .05);
  ctx.lineJoin = 'round'; ctx.strokeStyle = '#1b1f36'; ctx.lineWidth = L;
  const glass = (x, w, h, water) => {
    ctx.beginPath(); ctx.moveTo(x - w / 2, -h); ctx.lineTo(x - w * .4, 0); ctx.lineTo(x + w * .4, 0); ctx.lineTo(x + w / 2, -h); ctx.closePath();
    ctx.fillStyle = 'rgba(225,240,250,.55)'; ctx.fill();
    if (water) { ctx.save(); ctx.clip(); ctx.fillStyle = 'rgba(120,190,235,.7)'; ctx.fillRect(x - w, -h * water, 2 * w, h * water); ctx.restore(); }
    ctx.stroke(); ctx.strokeStyle = 'rgba(255,255,255,.9)'; ctx.lineWidth = L * .8; ctx.beginPath(); ctx.moveTo(x - w * .3, -h * .85); ctx.lineTo(x - w * .25, -h * .25); ctx.stroke();
    ctx.strokeStyle = '#1b1f36'; ctx.lineWidth = L;
  };
  if (p.kind === 'glass') glass(0, s * .62, s, p.water || 0);
  else if (p.kind === 'tray') {
    for (let i = 0; i < (p.count || 6); i++) glass((i - ((p.count || 6) - 1) / 2) * s * .55, s * .42, s * .7, 0);
    ctx.fillStyle = '#c9a15c'; ctx.beginPath(); ctx.roundRect(-s * 1.8, 0, s * 3.6, s * .16, s * .06); ctx.fill(); ctx.stroke();
  } else if (p.kind === 'stand') {   // small evidence table
    ctx.fillStyle = '#8a4b3a'; ctx.beginPath(); ctx.roundRect(-s * .7, -s, s * 1.4, s * .14, s * .04); ctx.fill(); ctx.stroke();
    ctx.fillStyle = '#6e392c'; ctx.beginPath(); ctx.roundRect(-s * .12, -s * .86, s * .24, s * .86, s * .04); ctx.fill(); ctx.stroke();
    ctx.beginPath(); ctx.ellipse(0, 0, s * .4, s * .07, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  } else if (p.kind === 'sweat') {
    ctx.fillStyle = '#9fd3f2'; ctx.beginPath(); ctx.moveTo(0, -s); ctx.quadraticCurveTo(s * .5, -s * .1, 0, 0); ctx.quadraticCurveTo(-s * .5, -s * .1, 0, -s); ctx.fill(); ctx.stroke();
  } else if (p.kind === 'impact') {  // one-shot accent lines; a pose sets it only on the frames of its event
    ctx.lineCap = 'round'; ctx.lineWidth = L * 1.4;
    for (const a of [-1.1, -.55, 0, .55, 1.1]) { ctx.beginPath(); ctx.moveTo(Math.cos(a - Math.PI / 2) * s * .55, Math.sin(a - Math.PI / 2) * s * .55);
      ctx.lineTo(Math.cos(a - Math.PI / 2) * s, Math.sin(a - Math.PI / 2) * s); ctx.stroke(); }
  }
  ctx.restore();
}

// ---------- character ----------
// C = cutout character design, A = its body render {img, anchors(render), px_per_m}, P = pose, mark = plate placement
export function placeBody(C, A, P, mark) {
  const s = mark.px_per_m * (C.scale || 1) / A.px_per_m, gc = A.anchors.ground_contact.pixel;
  const legs = (C.leg_len_m || 0) * mark.px_per_m * (C.scale || 1);
  const sq = P.squash || 0;  // + = squash (wider, shorter), - = stretch
  return { x: mark.pixel[0] + (P.dx || 0) * mark.px_per_m, y: mark.pixel[1] - legs - (P.lift || 0) * mark.px_per_m, s, sx: 1 + sq * .6, sy: 1 - sq,
    rot: P.lean || 0, px: gc[0], py: gc[1] + (C.body_bottom_px || 0), legs };
}

export function drawCharacter(ctx, C, A, P, mark, plateToGaze) {
  const T = placeBody(C, A, P, mark), an = A.anchors, k = mark.px_per_m / 423.48, Lp = (C.limb_px || 12) * k;
  const foot = [T.x, mark.pixel[1]];
  // contact shadow: soft ellipse (reference integration), under the feet
  const g = ctx.createRadialGradient(foot[0], foot[1], 0, foot[0], foot[1], C.shadow_rx * k);
  g.addColorStop(0, 'rgba(70,15,25,.42)'); g.addColorStop(1, 'rgba(70,15,25,0)');
  ctx.save(); ctx.translate(foot[0], foot[1]); ctx.scale(1, .22); ctx.translate(-foot[0], -foot[1]);
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(foot[0], foot[1], C.shadow_rx * k, 0, Math.PI * 2); ctx.fill(); ctx.restore();
  const centre = bodyToPlate(T, an.face.pixel), line = 3.2 * k;
  // legs + shoes (behind the body)
  for (const [leg, sgn] of [['leg_r', -1], ['leg_l', 1]]) {
    const top = bodyToPlate(T, an[leg].pixel), ft = [T.x + sgn * C.stance_m * mark.px_per_m + (P.feet_dx || 0) * mark.px_per_m, mark.pixel[1] - 6 * k];
    hose(ctx, top, ft, Math.hypot(ft[0] - top[0], ft[1] - top[1]) * 1.04, centre, Lp, C.limb_color, line);
    ctx.fillStyle = C.shoe_color; ctx.strokeStyle = '#1b1f36'; ctx.lineWidth = line;
    ctx.beginPath(); ctx.ellipse(ft[0] + sgn * 10 * k, ft[1], 26 * k, 12 * k, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  }
  // far arm behind the body when the pose says so
  const arm = (side, front) => {
    const H = P[side]; if (!H || !!H.behind === front) return;
    const sh = bodyToPlate(T, an[side === 'hand_l' ? 'arm_l' : 'arm_r'].pixel);
    const tgt = [H.x, H.y], len = (C.arm_len_m * mark.px_per_m) * (C.scale || 1);
    const d = Math.hypot(tgt[0] - sh[0], tgt[1] - sh[1]); const reach = d > len ? [sh[0] + (tgt[0] - sh[0]) * len / d, sh[1] + (tgt[1] - sh[1]) * len / d] : tgt;
    const ang = hose(ctx, sh, reach, len, centre, Lp, C.limb_color, line);
    hand(ctx, reach, ang + (H.rot || 0), H.kind || 'open', C.hand_r_m * mark.px_per_m * (C.scale || 1), C.glove_color, line, H.flip);
  };
  arm('hand_l', false); arm('hand_r', false);
  // body render (textured 3D body), with an optional warm grade so it sits in the plate's light
  ctx.save(); applyBody(ctx, T); ctx.drawImage(graded(A, C.grade), 0, 0); ctx.restore();
  // face, drawn in body-image space so it follows squash and lean
  ctx.save(); applyBody(ctx, T);
  const F = Object.assign({}, C.face, { eye_l: add(an.eye_l.pixel, C.face.eye_l_off), eye_r: add(an.eye_r.pixel, C.face.eye_r_off),
    mouth: add(an.mouth.pixel, C.face.mouth_off) });
  const E = emo(P.emotion || 'neutral', P.intensity ?? 1);
  const gz = P.look ? plateToGaze(bodyToPlate(T, an.face.pixel), [P.look.x, P.look.y]) : [0, 0];
  for (const side of [-1, 1]) eye(ctx, F, side, E, gz, P.blink || 0, C.skin);
  mouth(ctx, F, P.mouth || 'X');
  ctx.restore();
  arm('hand_l', true); arm('hand_r', true);
  return T;
}
// the warm grade is applied to the body pixels only (offscreen), never to the plate behind it; cached per body
const _graded = new WeakMap();
function graded(A, grade) {
  if (!grade) return A.img; if (_graded.has(A)) return _graded.get(A);
  const c = new OffscreenCanvas(A.img.width, A.img.height), g = c.getContext('2d');
  g.drawImage(A.img, 0, 0); g.globalCompositeOperation = 'source-atop'; g.fillStyle = grade; g.fillRect(0, 0, c.width, c.height);
  _graded.set(A, c); return c;
}
const add = (p, o) => o ? [p[0] + o[0], p[1] + o[1]] : p;
export const gazeDir = (from, to) => { const dx = to[0] - from[0], dy = to[1] - from[1], d = Math.hypot(dx, dy) || 1; return [dx / d * clamp(d / 300, .4, 1), dy / d * clamp(d / 300, .4, 1)]; };

// ---------- shot ----------
// shot = { crop:[x,y,w,h] in plate px, cast:[{id, mark, pose}], props:[...], fx:[...] } ; assets = {plate, characters:{id:{C, A}}}
export function drawShot(ctx, W, H, shot, assets) {
  const [cx, cy, cw, ch] = shot.crop;
  ctx.save(); ctx.scale(W / cw, H / ch); ctx.translate(-cx, -cy);
  ctx.drawImage(assets.plate, 0, 0);
  const k = 1;
  for (const p of (shot.props || []).filter(p => p.layer === 'back')) prop(ctx, p, k);
  const order = [...shot.cast].sort((a, b) => a.mark.pixel[1] - b.mark.pixel[1]);
  for (const c of order) { const X = assets.characters[c.id]; drawCharacter(ctx, X.C, X.A, c.pose, c.mark, gazeDir); }
  for (const p of (shot.props || []).filter(p => p.layer !== 'back')) prop(ctx, p, k);
  ctx.restore();
}
