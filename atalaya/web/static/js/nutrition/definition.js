// Experimental visible relief, measured only inside the bare frontal torso.
// Compare local light and shadow at a fixed fraction of torso size. A linear
// lighting gradient cancels, unlike raw variance or an edge count.
export function relief({ data, width, height }) {
  const values = [], scores = [[], []];
  for (let i = 0; i < data.length; i += 4)
    values.push(0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]);
  const average = values.reduce((a, b) => a + b, 0) / values.length;
  if (average < 42 || average > 222 || values.filter((x) => x < 12 || x > 245).length > values.length * 0.03)
    return null;
  let left = 0, right = 0;
  for (let y = 5; y < height - 5; y++) {
    for (let x = 5; x < width - 5; x++) {
      const i = y * width + x;
      const center = values[i];
      if (x < width / 2) left += center;
      else right += center;
      // Symmetric second differences ignore broad shading. Downweight isolated
      // edges such as a mole or a navel with a percentile across each half.
      const contrast = (d) => Math.abs(center - (values[i - d] + values[i + d]) / 2);
      scores[Number(x >= width / 2)].push(Math.max(contrast(5), contrast(5 * width)) / Math.max(40, center));
    }
  }
  if (Math.abs(left - right) > 0.2 * (left + right)) return null;
  const [a, b] = scores.map((s) => s.sort((x, y) => x - y)[Math.floor(s.length * 0.75)]);
  if (!Number.isFinite(a + b) || Math.abs(a - b) > 0.09) return null;
  return Math.min(10, Math.round(1000 * Math.min(a, b)) / 10);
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
  patch.width = 48;
  patch.height = 64;
  const ctx = patch.getContext("2d");
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(canvas, (left + right - w) / 2, chest.a[1], w, h, 0, 0, 48, 64);
  return relief(ctx.getImageData(0, 0, 48, 64));
}
