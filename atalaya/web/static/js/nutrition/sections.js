// Orthographic view of the measured stack of elliptical sections, in cm.
export function sectionModel(row, degrees) {
  if (!row?.length || !row.paired || ![row.sections, row.depths].every((a) => a?.length === 25 && a.every((x) => x > 0)))
    return null;
  const angle = (degrees * Math.PI) / 180,
    ca = Math.cos(angle),
    sa = Math.sin(angle);
  const tilt = 0.23,
    ct = Math.cos(tilt),
    st = Math.sin(tilt);
  const levels = row.sections.map((width, i) => {
    const a = width / 2,
      b = row.depths[i] / 2,
      h = row.length * (i / 24 - 0.5);
    function point(t) {
      const u = a * Math.cos(t),
        v = b * Math.sin(t);
      const x = u * ca - v * sa,
        z = u * sa + v * ca;
      return [x, h * ct + z * st];
    }
    const tangent = Math.atan2(-b * sa, a * ca);
    const arc = (f) => Array.from({ length: 25 }, (_, j) => point(tangent + (f * Math.PI * j) / 24));
    return { front: arc(1), back: arc(-1), right: point(tangent), left: point(tangent + Math.PI) };
  });
  const outline = [...levels.map((l) => l.left), ...levels.map((l) => l.right).reverse()];
  return { levels, outline };
}
