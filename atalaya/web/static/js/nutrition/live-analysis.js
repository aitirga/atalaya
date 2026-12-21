import { yawOf } from "./best-view.js";
import { scan } from "./geometry.js";
import { fitRim, contrast } from "./plate.js";
import { foodOutline } from "./food-outline.js";

/** Which detected person to measure: the only one, or one clearly larger than the rest (a poster, a
 * screen or someone far behind), measured by the shoulder-to-hip height. -1 when it is ambiguous. */
export function mainPerson(people) {
  const size = (points) => {
    const y = (i) => points[i]?.y;
    const height = Math.abs((y(23) + y(24)) / 2 - (y(11) + y(12)) / 2);
    return Number.isFinite(height) ? height : 0;
  };
  if (people.length === 1) return 0;
  const sizes = people.map(size);
  const order = sizes.map((s, i) => i).sort((a, b) => sizes[b] - sizes[a]);
  return order.length && sizes[order[0]] > 0 && sizes[order[0]] >= 1.8 * (sizes[order[1]] || 0) ? order[0] : -1;
}

// Keep the final scan's pose and occlusion checks. No dimensions from this
// lower-resolution mask survive capture. The 50 cm unit cancels in ratios.
export function posture(pose, side, turn = false) {
  const { w, h, points } = pose;
  const shapes = {};
  const point = (i) => [points[i].x * w, points[i].y * h];
  const visible = (i) => points[i].visibility > 0.52;
  for (const [a, b] of [
    [11, 12],
    [23, 24],
    [11, 23],
    [12, 24],
    [11, 13],
    [12, 14],
    [13, 15],
    [14, 16],
  ]) {
    if (visible(a) && visible(b)) shapes["bone" + a + "-" + b] = [...point(a), ...point(b)];
  }
  const yaw = yawOf(pose);
  let cuts;
  try {
    cuts = scan(pose, 50, side, { upright: true, turn });
  } catch (e) {
    return { shapes, yaw, hint: e.message.split(".")[0] };
  }
  for (const [key, line] of Object.entries(cuts.lines)) {
    // When both arms are down the final scan may pick either arm based
    // on edge quality. Never interpolate a cut across the chest.
    if (line && (key !== "arm" || cuts.held)) shapes["cut" + key] = [...line.a, ...line.b];
  }
  // Prefer square shoulders in front, overlapping joints in profile.
  // Ignore the far shoulder if the hips provide the only reliable pair.
  const pair = visible(11) && visible(12) ? 11 : 23;
  const a = points[pair], b = points[pair + 1];
  const gap = Math.abs(a.x - b.x) * w;
  const depth = Math.abs((a.z ?? 0) - (b.z ?? 0)) * w;
  const alignment = side ? 1 - Math.min(1, gap / (0.25 * h)) : gap / (Math.hypot(gap, depth) || 1);
  if (side) {
    const { waist, belly, hip, chest } = cuts.lines;
    // Use the axis rather than two nearly coincident joints for stability.
    // The full scan still skips every obscured cut.
    if (waist && belly) {
      shapes.profile = [waist, belly].flatMap(({ a, b }) => [(a[0] + b[0]) / 2, a[1]]);
    }
    return {
      shapes, yaw, alignment,
      ready: [chest, waist, belly, hip].filter(Boolean).length >= 2,
      hint: waist && belly ? "" : "Adelanta los brazos y despeja el abdomen",
      readyLabel: !waist || !belly ? "Perfil parcial · Puedes disparar" :
        chest && hip ? "Perfil completo" : "Perfil válido · Cintura y abdomen",
    };
  }
  const hint =
    !cuts.lines.waist || !cuts.lines.belly
      ? "Despeja la cintura y el abdomen"
      : !cuts.lines.chest
        ? "Sube el móvil para despejar el pecho"
        : !cuts.lines.hip
          ? "Deja margen bajo la cadera"
          : "";
  const partial = ["chest", "waist", "belly", "hip"].filter((k) => cuts.lines[k]).length >= 2;
  return { shapes, yaw, alignment, hint, ready: !hint || partial, readyLabel: hint ? "Frente parcial · Puedes disparar" : cuts.lines.shoulder ? "Listo para la foto" : "Frente válido · Nivela los hombros" };
}

const edible = new Set([
  "banana",
  "apple",
  "sandwich",
  "orange",
  "broccoli",
  "carrot",
  "hot dog",
  "pizza",
  "donut",
  "cake",
]);
const vessels = new Set(["bowl", "cup", "wine glass"]);
const NAMES = {
  banana: "Plátano",
  apple: "Manzana",
  sandwich: "Bocadillo",
  orange: "Naranja",
  broccoli: "Brócoli",
  carrot: "Zanahoria",
  "hot dog": "Perrito",
  pizza: "Pizza",
  donut: "Dónut",
  cake: "Tarta",
  bowl: "Cuenco",
  cup: "Taza",
  "wine glass": "Copa",
};
function subject(detections, w, h) {
  let best = null,
    score = 0;
  for (const { categories, boundingBox: b } of detections) {
    const c = categories[0];
    if (!b || !c || (!edible.has(c.categoryName) && !vessels.has(c.categoryName))) continue;
    const x = b.originX + b.width / 2,
      y = b.originY + b.height / 2;
    const area = (b.width * b.height) / (w * h);
    if (area < 0.012 || area > 0.96) continue;
    const quality = (c.score * Math.sqrt(area)) / (1 + 3 * Math.hypot(x / w - 0.5, y / h - 0.5));
    if (quality > score) {
      score = quality;
      best = [b.originX, b.originY, b.width, b.height];
      best.name = NAMES[c.categoryName] || null;
    }
  }
  return best;
}

export function mealGuide(frame, detections, side) {
  const { width: w, height: h } = frame;
  const rim = fitRim(frame),
    shapes = {};
  if (rim) {
    const { x, y, rx, ry, angle } = rim;
    // Use two components of the double angle so an almost circular fit
    // flipping its major axis does not spin the outline.
    const r = (angle * Math.PI) / 90;
    shapes.rim = [x, y, (rx + ry) / 2, ((rx - ry) / 2) * Math.cos(r), ((rx - ry) / 2) * Math.sin(r)];
    const ink = {};
    if (ry / rx >= 0.82 && contrast(frame, rim, ink)) shapes.box = ink.box;
  }
  const object = subject(detections, w, h);
  if (!shapes.box && object) shapes.box = object.slice();
  // The envelope of the food itself: inside the plate seen from above, else inside what the detector found.
  const outline = foodOutline(frame, { rim: rim && !side && rim.ry / rim.rx >= 0.6 ? rim : null, box: object });
  if (outline) shapes.hull = outline.hull;
  const info = {
    name: object?.name || (rim ? "Plato" : outline ? "Comida" : null),
    cover: rim && outline && !side ? outline.cover : null,
    pieces: outline?.pieces || 0,
    center: outline?.center || (rim ? [rim.x, rim.y] : object ? [object[0] + object[2] / 2, object[1] + object[3] / 2] : null),
  };
  let hint = "";
  if (rim) {
    if (Math.hypot(rim.x - w / 2, rim.y - h / 2) > 0.19 * Math.min(w, h)) hint = "Centra el plato";
    else if (rim.rx < 0.24 * Math.min(w, h)) hint = "Acerca un poco el móvil";
    else if (!side && rim.ry / rim.rx < 0.82) hint = "Coloca el móvil sobre el plato";
    else if (side && rim.ry / rim.rx > 0.77) hint = "Baja el móvil para ver la altura";
  } else if (object) {
    const [x, y, a, b] = object;
    if (x < 0.03 * w || y < 0.03 * h || x + a > 0.97 * w || y + b > 0.97 * h) hint = "Aléjate hasta ver los bordes";
    else if (Math.hypot((x + a / 2) / w - 0.5, (y + b / 2) / h - 0.5) > 0.22) hint = "Centra la comida";
    else if (Math.max(a / w, b / h) < 0.32) hint = "Acerca el móvil";
    else if (side) hint = "Incluye el borde lateral del plato";
  } else hint = side ? "Encuadra el perfil del plato" : "Centra la comida y deja margen";
  return { shapes, hint, ready: !hint, info };
}
