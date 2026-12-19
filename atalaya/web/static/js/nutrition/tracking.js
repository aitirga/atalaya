// Exponential filters in elapsed time, not frame counts. At rest absorb
// subpixel noise; follow deliberate moves faster. A missed inference fades
// instead of flashing the overlay off, and a long gap starts a fresh track.
export function tracker() {
  const tracks = new Map();
  let label = "",
    pending = "",
    since = 0,
    stable = false,
    previous = 0,
    lastGood = 0;
  function sample({ shapes, hint, ready, readyLabel, w, h }, now) {
    const unit = Math.min(w, h);
    let moving = false;
    for (const [key, coords] of Object.entries(shapes)) {
      const t = tracks.get(key);
      const anchor =
        key === "rim" ||
        (key === "box" && !shapes.rim) ||
        key === "profile" ||
        (!shapes.profile && (key === "bone11-12" || key === "bone23-24" || key === "cutwaist"));
      if (!t || now - t.seen > 420) {
        tracks.set(key, { seen: now, target: coords.slice(), value: coords.slice() });
        if (anchor) moving = true;
        continue;
      }
      const elapsed = Math.max(1, now - t.seen);
      const delta = Math.max(...coords.map((v, i) => Math.abs(v - t.target[i]))) / unit;
      if (anchor && delta > 0.045) moving = true;
      const weight = 1 - Math.exp(-elapsed / (delta > 0.025 ? 34 : 138));
      t.target = coords.map((v, i) => t.target[i] + (v - t.target[i]) * weight);
      t.seen = now;
    }
    if (ready && !moving) lastGood = now;
    const next = ready ? (moving ? "Mantén el móvil quieto" : "Listo para la foto") : hint;
    if (next !== pending) {
      pending = next;
      since = now;
    }
    if (!label || now - since >= (ready && !moving ? 310 : 150)) {
      label = next;
      stable = !!ready && !moving;
    }
    if (moving || (!ready && now - lastGood >= 180)) {
      if (stable) label = ready ? "Mantén el móvil quieto" : hint;
      stable = false;
    }
    return { label: stable && ready && readyLabel ? readyLabel : label, stable };
  }
  function draw(now, paint) {
    const a = 1 - Math.exp(-Math.max(0, now - previous) / 48);
    previous = now;
    for (const [key, t] of tracks) {
      const age = now - t.seen;
      if (age >= 420) {
        tracks.delete(key);
        continue;
      }
      for (let i = 0; i < t.value.length; i++) t.value[i] += a * (t.target[i] - t.value[i]);
      paint(key, t.value, Math.min(1, (420 - age) / 210), stable);
    }
    return tracks.size;
  }
  return { sample, draw };
}
