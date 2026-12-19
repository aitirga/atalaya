export const names = { home: "Casa", alegia: "Alegia", away: "Otro sitio" };

// Legacy records used the original home's mirrors. Never infer a different
// household from a matching mirror number or from a background colour alone.
export function profile(data, place) {
  return place === "home" ? data : place === "alegia" ? data.alegia || {} : {};
}

export const samePlace = (row, place) => (row.place || "home") === place;

export function handDiameter(rim, points, length) {
  if (!rim || !(length >= 8 && length <= 35) || points.length !== 2 || rim.ry / rim.rx < 0.9 || rim.support < 70)
    return null;
  const [a, b] = points;
  const theta = (rim.angle * Math.PI) / 180;
  const cos = Math.cos(theta),
    sin = Math.sin(theta);
  // Undo the mild foreshortening along the minor axis of the plate.
  const dx = (b.x - a.x) * rim.w,
    dy = (b.y - a.y) * rim.h;
  const span = Math.hypot((dx * cos + dy * sin) / rim.rx, (dy * cos - dx * sin) / rim.ry);
  if (span < 0.35 || Math.hypot(dx, dy) < 30) return null;
  const diameter = (2 * length) / span;
  return diameter >= 5 && diameter <= 80 ? Math.round(diameter * 10) / 10 : null;
}
