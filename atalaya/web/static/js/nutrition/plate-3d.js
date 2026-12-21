// Orthographic height field. All three axes use the plate diameter as their unit.
// The same rectification is used by the worker's 144 x 144 DA3 relief.
const size = 512;
const span = 640;
const edge = 736;
const fraction = span / edge;
const radians = Math.PI / 180;

export function plateFrame(regions, aspect, rim) {
  let x = rim?.x / 100,
    y = rim?.y / 100,
    width = rim?.width / 100;
  const calibrated = width > 0 && rim.ratio >= 82 && rim.ratio <= 100 && Number.isFinite(rim.angle);
  if (!calibrated) {
    // No reliable rim. Fit all masks together, keeping the image aspect and relative distances.
    const bounds = (key, fn) => fn(...regions.map((r) => r[key]));
    x = (bounds("left", Math.min) + bounds("right", Math.max)) / 2;
    y = (bounds("top", Math.min) + bounds("bottom", Math.max)) / 2;
    let radius = 0;
    for (const r of regions)
      for (let u = r.left; u < r.right; u += 1 / 256)
        for (let v = r.top; v < r.bottom; v += 1 / 256)
          if (r.at(u, v)) radius = Math.max(radius, Math.hypot(u - x, (v - y) / aspect));
    width = Math.max(radius, 0.01) / 0.4;
  }
  const a = calibrated ? rim.angle * radians : 0;
  const c = Math.cos(a),
    s = Math.sin(a),
    ratio = calibrated ? rim.ratio / 100 : 1;
  function matrix(k) {
    return [c * c + k * s * s, (1 - k) * s * c, s * s + k * c * c];
  }
  const [xx, xy, yy] = matrix(ratio);
  const [a11, a12, a22] = matrix(1 / ratio);
  return {
    calibrated,
    toPhoto(u, v) {
      return [x + width * (xx * u + xy * v), y + width * aspect * (xy * u + yy * v)];
    },
    toPlate(px, py) {
      const dx = (px - x) / width,
        dy = (py - y) / width / aspect;
      return [a11 * dx + a12 * dy, a12 * dx + a22 * dy];
    },
  };
}

function reliefAt(bytes, u, v) {
  const x = Math.max(0, Math.min(142.999, u * 144 - 0.5));
  const y = Math.max(0, Math.min(142.999, v * 144 - 0.5));
  const i = Math.floor(y) * 144 + Math.floor(x);
  const fx = x % 1,
    fy = y % 1;
  const row = (k) => bytes.charCodeAt(k) * (1 - fx) + bytes.charCodeAt(k + 1) * fx;
  return (row(i) * (1 - fy) + row(i + 144) * fy) / 500;
}

export function buildPlate({ regions, rim, grid, aspect }, image) {
  const frame = plateFrame(regions, image ? image.width / image.height : aspect || 1, rim);
  const owners = new Uint8Array(size * size),
    rgb = new Uint32Array(owners.length);
  const z = new Float32Array(owners.length);
  const counts = regions.map(() => 0);
  let relief;
  if (frame.calibrated && grid?.length === 27648) {
    try {
      relief = atob(grid);
    } catch {
      /* use illustrative height */
    }
  }
  const measured = regions.map((r) => !!(relief?.length === 20736 && r.volume && !r.disputed && !r.partial));
  const colors = regions.map((r) => parseInt(r.color.slice(1), 16));
  let photo;
  if (image) {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 896;
    const g = canvas.getContext("2d");
    g.drawImage(image, 0, 0, 896, 896);
    photo = g.getImageData(0, 0, 896, 896).data;
  }
  for (let i = 0; i < owners.length; i++) {
    const u = ((i % size) + 0.5) / size,
      v = (Math.floor(i / size) + 0.5) / size;
    if ((u - 0.5) ** 2 + (v - 0.5) ** 2 > 0.25) continue;
    const [x, y] = frame.toPhoto(u - 0.5, v - 0.5);
    const k = regions.findIndex(
      (r) => x >= r.left && x < r.right && y >= r.top && y < r.bottom && r.at(x, y),
    );
    if (k < 0) continue;
    counts[k]++;
    owners[i] = k + 1;
    const p = 4 * (Math.floor(y * 896) * 896 + Math.floor(x * 896));
    rgb[i] = photo ? (photo[p] << 16) | (photo[p + 1] << 8) | photo[p + 2] : colors[k];
    if (measured[k]) z[i] = reliefAt(relief, u, v);
    else z[i] = regions[k].distance(x, y);
  }
  // With no reliable depth, round off each disconnected silhouette. Never infer ml from this surface.
  for (let i = 0; i < z.length; i++) {
    const k = owners[i] - 1;
    if (k >= 0 && !measured[k]) z[i] = Math.min(0.08, 0.009 + 0.015 * Math.sqrt(z[i]));
  }
  // Soften the steps of the 256px masks without altering their footprint or measured depth.
  if (measured.includes(false)) {
    const scratch = new Float32Array(z.length);
    for (const step of [1, size, 1, size]) {
      for (let i = 0; i < z.length; i++) {
        const id = owners[i];
        if (!id || measured[id - 1]) continue;
        let sum = 0;
        for (let j = -3; j <= 3; j++) {
          const n = i + j * step;
          if (owners[n] === id) sum += z[n];
        }
        scratch[i] = sum / 7;
      }
      for (let i = 0; i < z.length; i++) if (scratch[i]) z[i] = scratch[i];
    }
  }
  const areas = counts.map((n) => (4 * n) / (Math.PI * size * size));
  // Without a calibrated rim the frame is fitted to the masks, so their areas cannot be checked against it.
  const mismatch = frame.calibrated && regions.some(
    (r, k) => r.area && Math.abs(areas[k] - r.area) > Math.max(0.003, r.area * 0.06),
  );
  return { frame, owners, rgb, z, areas, measured, mismatch };
}

export function projection(plate, angle, tilt) {
  const c = Math.cos(angle * radians),
    s = Math.sin(angle * radians);
  const flat = Math.cos(tilt * radians),
    rise = Math.sin(tilt * radians);
  function project(x, y) {
    const [u, v] = plate.frame.toPlate(x, y);
    const i = Math.floor((v + 0.5) * size) * size + Math.floor((u + 0.5) * size);
    return [
      0.5 + fraction * (c * u + s * v),
      0.5 + fraction * (flat * (c * v - s * u) - rise * (plate.z[i] || 0)),
    ];
  }
  return { c, s, flat, rise, project };
}

function porcelain(ctx, flat, rise, regions, selected, ring) {
  ctx.save();
  ctx.translate(edge / 2, edge / 2);
  const radius = span / 2;
  const lip = 15 * rise;
  ctx.beginPath();
  ctx.ellipse(0, lip, radius, radius * flat, 0, 0, Math.PI * 2);
  ctx.fillStyle = "#b8b2a7";
  ctx.shadowColor = "#000a";
  ctx.shadowBlur = 32;
  ctx.shadowOffsetY = 24;
  ctx.fill();
  ctx.shadowColor = "transparent";
  ctx.scale(1, flat);
  const glaze = ctx.createRadialGradient(-26, -20, 0, 0, 0, radius);
  for (const [stop, color] of [
    [0, "#fffdf7"],
    [0.76, "#efece6"],
    [0.85, "#d6d3cb"],
    [0.94, "#fffef9"],
    [0.99, "#f7f4ec"],
    [1, "#d0cdc7"],
  ])
    glaze.addColorStop(stop, color);
  ctx.fillStyle = glaze;
  ctx.beginPath();
  ctx.arc(0, 0, radius, 0, Math.PI * 2);
  ctx.fill();
  if (ring) {
    let a = -Math.PI / 2;
    for (const [i, r] of [...regions, { area: 1, color: "#ffffff36" }].entries()) {
      const end = Math.min(a + 2 * Math.PI * r.area, Math.PI * 1.5);
      ctx.beginPath();
      ctx.arc(0, 0, radius + 24, a, end);
      ctx.lineWidth = 10;
      ctx.strokeStyle = r.color;
      ctx.globalAlpha = selected < 0 || selected === i ? 1 : 0.32;
      ctx.stroke();
      a = end;
    }
  }
  ctx.restore();
}

// Sweep each screen column from back to front, connecting the surface to its visible sides.
// Each displayed pixel retains its ingredient for picking, including after rotation or zoom.
export function renderPlate(canvas, plate, camera, regions, selected, ring) {
  const { owners, z, rgb } = plate;
  const { c, s, flat, rise } = camera;
  canvas.width = canvas.height = edge;
  const ctx = canvas.getContext("2d");
  porcelain(ctx, flat, rise, regions, selected, ring);
  const layer = document.createElement("canvas");
  layer.width = layer.height = edge;
  const g = layer.getContext("2d"),
    pixels = g.createImageData(edge, edge);
  const hits = new Uint8Array(edge * edge);
  for (let x = 0; x < span; x++) {
    const u = (x + 0.5) / span - 0.5;
    let last = 0,
      previous = 0,
      color = 0;
    for (let y = 0; y <= span; y++) {
      const v = (y + 0.5) / span - 0.5;
      const ix = Math.floor((0.5 + u * c - v * s) * size);
      const iy = Math.floor((0.5 + u * s + v * c) * size);
      const i = iy * size + ix;
      const id = ix >= 0 && ix < size && iy >= 0 && iy < size ? owners[i] : 0;
      if (!id && !last) continue;
      const base = Math.floor(edge / 2 + v * flat * span);
      const top = base - Math.round((id ? z[i] : 0) * rise * span);
      const end = id === last ? top : base;
      if (last) {
        const light = id === last ? 1 : 0.69;
        for (let j = previous + 1; j < end; j++) write(j, last, color, light);
      }
      if (id) {
        const dx = ((z[i + 2] - z[i - 2]) * size) / 4,
          dy = ((z[i + size * 2] - z[i - size * 2]) * size) / 4;
        const light =
          (0.76 + dx * (0.43 * c - 0.48 * s) + dy * (0.43 * s + 0.48 * c)) / Math.hypot(1, dx, dy);
        color = rgb[i];
        write(top, id, color, 0.65 + 0.46 * Math.max(0, light));
      }
      previous = top;
      last = id;
    }
    function write(y, id, color, light) {
      if (y < 0 || y >= edge) return;
      const i = y * edge + x + (edge - span) / 2;
      hits[i] = id;
      const p = i * 4;
      pixels.data[p] = (color >> 16) * light;
      pixels.data[p + 1] = ((color >> 8) & 255) * light;
      pixels.data[p + 2] = (color & 255) * light;
      pixels.data[p + 3] = selected < 0 || selected === id - 1 ? 255 : 85;
    }
  }
  g.putImageData(pixels, 0, 0);
  ctx.shadowColor = "#35200c70";
  ctx.shadowBlur = 13;
  ctx.shadowOffsetY = 9;
  ctx.drawImage(layer, 0, 0);
  return (x, y) => (hits[Math.floor(y * edge) * edge + Math.floor(x * edge)] || 0) - 1;
}
