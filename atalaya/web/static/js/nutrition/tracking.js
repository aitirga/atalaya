import { mirrorTilt } from "./mirror.js";

// Exponential filters in elapsed time, not frame counts. At rest absorb
// subpixel noise; follow deliberate moves faster. A missed inference fades
// instead of flashing the overlay off, and a long gap starts a fresh track.
export function tracker(body = false) {
  const ageLimit = body ? 720 : 420;
  const guide = body && postureGuide();
  const tracks = new Map();
  let label = "",
    pending = "",
    since = 0,
    stable = false,
    settled = false,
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
      if (!t || now - t.seen > ageLimit) {
        tracks.set(key, { seen: now, target: coords.slice(), value: coords.slice() });
        if (anchor && !body) moving = true;
        continue;
      }
      const elapsed = Math.max(1, now - t.seen);
      const delta = Math.max(...coords.map((v, i) => Math.abs(v - t.target[i]))) / unit;
      if (anchor && delta > (body ? 0.065 : 0.045)) moving = true;
      const weight = 1 - Math.exp(-elapsed / (delta > 0.025 ? 34 : 138));
      t.target = coords.map((v, i) => t.target[i] + (v - t.target[i]) * weight);
      t.seen = now;
    }
    if (body) {
      const state = guide(now, ready && !moving, moving ? "Mantén el móvil quieto" : hint, readyLabel, shapes);
      stable = state.stable;
      settled = stable && !!ready && !moving;
      return state;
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
      if (age >= ageLimit) {
        tracks.delete(key);
        continue;
      }
      for (let i = 0; i < t.value.length; i++) t.value[i] += a * (t.target[i] - t.value[i]);
      paint(key, t.value, Math.min(1, (ageLimit - age) / (body ? 320 : 210)), stable);
    }
    return tracks.size;
  }
  return { sample, draw, get settled() { return settled; } };
}

// The low-resolution preview can lose a joint or a cut for a few frames.
// Vote on readiness separately from the wording and the mirror detector.
function postureGuide() {
  const recent = [];
  let stable = false, label = "", lastGood = -Infinity;
  let candidate, since, edges = 0, pendingEdges, edgeSince;
  return (now, good, hint, readyLabel, shapes) => {
    recent.push({ now, good });
    while (recent[0].now < now - 650) recent.shift();
    const votes = recent.filter((r) => r.good);
    if (good) lastGood = now;
    const wasStable = stable;
    if (stable) {
      stable = now - lastGood < 450 && votes.length >= recent.length * 0.35;
    } else {
      stable = !!good && votes.length >= 2 && now - votes[0].now >= 300 && votes.length >= recent.length * 0.6;
    }
    const next = stable ? (good ? readyLabel || "Listo para la foto" : label) : hint || "Mantén la postura";
    if (next !== candidate) {
      candidate = next;
      since = now;
    }
    if (!label || wasStable !== stable || now - since >= 500) label = next;

    const count = Object.keys(shapes).filter((key) => key.startsWith("mirror")).length;
    const nextEdges = Math.abs(mirrorTilt(shapes)) > 0.105 ? -count : count;
    if (nextEdges !== pendingEdges) {
      pendingEdges = nextEdges;
      edgeSince = now;
    }
    if (now - edgeSince >= 500) edges = nextEdges;
    return { label, stable, edges };
  };
}
