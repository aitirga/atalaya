// One picker per angle. Reuse two canvases: the best frame so far and the
// next sample. Never let a later camera frame inherit an earlier pose score.
export function bestView() {
  let best, first, last, count = 0, finished = false;
  return {
    buffer: undefined,
    consider(frame, data, steady, detail) {
      const { time, ready, shapes, alignment } = data;
      if (finished) return;
      this.buffer = frame;
      if (!ready || !steady || !Number.isFinite(alignment)) return;
      const zones = ["chest", "waist", "belly", "hip"].filter((k) => shapes["cut" + k]);
      if (zones.length < 2) return;
      if (!best || time - last > 850) {
        best = null;
        first = time;
        count = 0;
      }
      last = time;
      count++;
      // Prefer unobstructed sections, then alignment, shoulders and sharpness.
      const score = zones.length * 4 + alignment + Number(!!shapes.cutshoulder)
        + Number(!!shapes.cutwaist && !!shapes.cutbelly) + detail / (detail + 10);
      if (!best || score > best.score) {
        this.buffer = best?.frame;
        best = { frame, data, score, zones: zones.length };
      }
      // Allow extra time to improve partial views. A brief loss during the
      // search never triggers a shot, even when the overlay stays green.
      if (count < 4 || time - first < (best.zones === 4 ? 750 : 1800)) return;
      finished = true;
      return best;
    },
  };
}
