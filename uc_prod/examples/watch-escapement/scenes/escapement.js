// Swiss lever escapement kinematics (shared by the 3D scene, the 2D diagram and the audio stage via escapement.py).
// Facts (Wikipedia "Lever escapement", fetched 12 Dec 2026): 15-tooth escape wheel, 24 deg tooth pitch, wheel turns 12 deg per beat;
// 18,000 beats/h = 2.5 Hz balance = 5 beats/s. Lever is a direct function of balance angle inside the lift window, banked outside it.
export function escState(t, E) {
  const w = 2 * Math.PI * E.freq, psi = w * t + E.phase, A = E.amp * Math.PI / 180, h = E.lift_half * Math.PI / 180;
  const th = A * Math.sin(psi), m = Math.floor((psi + Math.PI / 2) / Math.PI), dir = m % 2 === 0 ? 1 : -1;
  const p = Math.max(0, Math.min(1, (th * dir / h + 1) / 2));
  const ip = Math.min(1, p / E.impulse_frac);                    // impulse then drop: wheel leads, then snaps to lock
  const adv = p >= 1 ? 1 : E.impulse_share * (ip * ip * (3 - 2 * ip)) + (p > E.impulse_frac ? (1 - E.impulse_share) * ((p - E.impulse_frac) / (1 - E.impulse_frac)) ** 2 : 0);
  return { balance: th, lever: (E.lever_deg * Math.PI / 180) * Math.max(-1, Math.min(1, th / h)), wheel: -(m + adv) * 12 * Math.PI / 180, beat: m, p };
}
