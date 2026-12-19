// Visible relief (version 2), measured only inside the bare frontal torso, from the chest to the belly.
// Light and shadow are compared at three fixed fractions of the torso size, across and along it, so the
// grooves of the abdomen and the chest count and a linear lighting gradient cancels. The fine grain of the
// image (skin texture, noise, compression) is measured too and discounted, so a sharper or noisier photo does
// not look more defined. The scale is demanding on purpose: soft relief stays low and 8+ needs deep,
// regular shadows. It compares sessions under the same light; it does not measure body fat.
export const DEFINITION_VERSION = 2;
const SOFTNESS = 0.12; // relief that reads as 6.3 / 10

const percentile = (list, p) => list.sort((a, b) => a - b)[Math.floor(list.length * p)];

export function relief({ data, width, height }) {
  const values = new Float32Array(width * height);
  for (let i = 0; i < values.length; i++)
    values[i] = 0.2126 * data[i * 4] + 0.7152 * data[i * 4 + 1] + 0.0722 * data[i * 4 + 2];
  const average = values.reduce((a, b) => a + b, 0) / values.length;
  if (average < 42 || average > 222 || values.filter((x) => x < 12 || x > 245).length > values.length * 0.03)
    return null;
  // A light 3×3 blur: what is left between it and the image is grain, not relief.
  const smooth = new Float32Array(values.length);
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++) {
      let sum = 0,
        n = 0;
      for (let dy = -1; dy <= 1; dy++)
        for (let dx = -1; dx <= 1; dx++) {
          const xx = x + dx,
            yy = y + dy;
          if (xx >= 0 && yy >= 0 && xx < width && yy < height) {
            sum += values[yy * width + xx];
            n++;
          }
        }
      smooth[y * width + x] = sum / n;
    }
  const unit = width / 48;
  const steps = [3, 5, 8].map((d) => Math.max(1, Math.round(d * unit)));
  const edge = steps.at(-1);
  let left = 0,
    right = 0;
  const grain = [];
  const halves = steps.map(() => [[], []]);
  for (let y = edge; y < height - edge; y++)
    for (let x = edge; x < width - edge; x++) {
      const i = y * width + x,
        center = smooth[i],
        light = Math.max(40, center);
      if (x < width / 2) left += center;
      else right += center;
      grain.push(Math.abs(values[i] - center) / light);
      // Symmetric second differences ignore broad shading; the 80th percentile of each half
      // downweights isolated marks such as a mole or the navel.
      steps.forEach((d, s) => {
        const across = Math.abs(center - (smooth[i - d] + smooth[i + d]) / 2);
        const along = Math.abs(center - (smooth[i - d * width] + smooth[i + d * width]) / 2);
        halves[s][Number(x >= width / 2)].push(Math.max(across, along) / light);
      });
    }
  if (Math.abs(left - right) > 0.2 * (left + right)) return null;
  let total = 0;
  for (const [a, b] of halves.map((pair) => pair.map((list) => percentile(list, 0.8)))) {
    if (!Number.isFinite(a + b) || Math.abs(a - b) > 0.09) return null;
    total += Math.min(a, b);
  }
  const noise = percentile(grain, 0.5);
  const shown = Math.max(0, total / steps.length - 1.5 * noise);
  return Math.round(100 * (1 - Math.exp(-shown / SOFTNESS))) / 10;
}

export function visibleDefinition(canvas, scan) {
  const { chest, waist, belly } = scan.lines;
  if (!chest || !waist || !belly || scan.covered) return null;
  const cuts = scan.bands.slice(0, 16);
  if (cuts.some((line) => !line)) return null;
  const left = Math.max(...cuts.map((line) => line.a[0]));
  const right = Math.min(...cuts.map((line) => line.b[0]));
  const w = (right - left) * 0.6, h = belly.a[1] - chest.a[1];
  if (w < 72 || h < 80) return null;
  const patch = document.createElement("canvas");
  patch.width = 64;
  patch.height = 96;
  const ctx = patch.getContext("2d");
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(canvas, (left + right - w) / 2, chest.a[1], w, h, 0, 0, 64, 96);
  return relief(ctx.getImageData(0, 0, 64, 96));
}
