// Listening level is local. Never apply this gain to a recording, an exported
// mix, or the per-instrument levels sent to the server.
export const MAX_VOLUME = 6;
export const validVolume = (level) => Number.isFinite(level) && level >= 0 && level <= MAX_VOLUME;

// WaveShaper inputs are bounded by ±1. Scale the input down first, then
// restore the requested gain with a smooth knee only on the loudest peaks.
// The odd table length maps silence to exactly zero, also on a muted track.
const half = 8192;
const curve = Float32Array.from({ length: 2 * half + 1 }, (_, i) => {
  const sample = (i - half) * MAX_VOLUME / half;
  const over = Math.abs(sample) - 0.78;
  return over <= 0 ? sample : Math.sign(sample) * (0.78 + 0.2 * Math.tanh(over / 0.2));
});

export function monitor(context, volume) {
  const input = context.createGain();
  const limit = context.createWaveShaper();
  limit.curve = curve;
  input.connect(limit);
  limit.connect(context.destination);
  const value = (level) => validVolume(level) ? level / MAX_VOLUME : 0;
  input.gain.value = value(volume);
  return { input, volume: (level) => input.gain.setTargetAtTime(value(level), context.currentTime, 0.015) };
}
