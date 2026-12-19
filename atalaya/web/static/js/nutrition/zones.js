// The after-photo reading of four zones: shoulders, chest, biceps and abdomen. Each one says what it
// measured (contour when both views had it, else the front width), how it compares with the waist or the
// shoulders, and how it changed since the last comparable session. Joint spacing is neutral.
// Older shoulder outlines remain readable separately from the joint series.

export const ZONES = [
  { key: "shoulder", name: "Hombros", grow: true },
  { key: "chest", name: "Pecho", grow: true },
  { key: "arm", name: "Bíceps", grow: true },
  { key: "belly", name: "Abdomen", grow: false },
];
const STILL_CM = 0.4; // a change under this is within what posture and breathing move

const num = (x, n = 1) => x.toLocaleString("es-ES", { maximumFractionDigits: n, minimumFractionDigits: n });

/** The value a zone has in a row: its contour if measured, else its front width, with which it is. */
export function zoneValue(row, key) {
  if (!row) return null;
  if (key === "shoulder" && row.shoulderSpan != null)
    return { field: "shoulderSpan", cm: row.shoulderSpan, kind: "entre centros" };
  if (row[key] != null) return { field: key, cm: row[key], kind: "contorno" };
  if (row[key + "Width"] != null) return { field: key + "Width", cm: row[key + "Width"], kind: "ancho" };
  return null;
}

function proportion(row, key) {
  const w = (k) => k === "shoulder" && row.shoulderSpan ? row.shoulderSpan : row[k + "Width"];
  if (key === "shoulder" && w("shoulder") && w("waist")) return num(w("shoulder") / w("waist"), 2) + " × la cintura";
  if (key === "chest" && w("chest") && w("waist")) return num(w("chest") / w("waist"), 2) + " × la cintura";
  if (key === "arm" && w("arm") && w("shoulder")) return Math.round((100 * w("arm")) / w("shoulder")) + " % del ancho de hombros";
  if (key === "belly" && w("belly") && w("waist")) {
    const d = w("belly") - w("waist");
    return Math.abs(d) < 0.5 ? "a la par con la cintura" : (d > 0 ? "+" : "−") + num(Math.abs(d)) + " cm sobre la cintura";
  }
  return null;
}

/**
 * Each zone's reading: { key, name, cm, kind, proportion, change, status, tone, trend }.
 * `history` is the comparable rows before this one, oldest first (for the trend line).
 */
export function evaluateZones(row, previous = null, history = []) {
  return ZONES.map(({ key, name, grow }) => {
    const now = zoneValue(row, key);
    if (!now) return { key, name, cm: null, status: "No visible", tone: "none" };
    const before = previous?.[now.field] ?? null;
    const change = before == null ? null : Math.round((now.cm - before) * 10) / 10;
    // Joint spacing isn't a training target. A change often means a change of pose.
    if (now.field === "shoulderSpan")
      return { key, name, cm: now.cm, kind: now.kind, change, status: "Frente", tone: "first",
        trend: [...history.map((r) => r.shoulderSpan).filter(Boolean).slice(-5), now.cm] };
    const [status, tone] =
      change == null
        ? ["Referencia", "first"]
        : Math.abs(change) < STILL_CM
          ? ["Estable", "still"]
          : change > 0 === grow
            ? ["Mejora", "good"]
            : ["Retrocede", "bad"];
    const trend = [...history.map((r) => r[now.field]).filter((v) => v != null).slice(-5), now.cm];
    return { key, name, cm: now.cm, kind: now.kind, proportion: proportion(row, key), change, status, tone, trend };
  });
}

const SPOKEN = { shoulder: ["los hombros", true], chest: ["el pecho", false], arm: ["los bíceps", true], belly: ["el abdomen", false] };

/** One line for the four together: what improves, what holds, what goes back. */
export function zonesSummary(zones) {
  const parts = [];
  for (const [tone, one, many] of [
    ["good", "mejora", "mejoran"],
    ["still", "se mantiene", "se mantienen"],
    ["bad", "retrocede", "retroceden"],
  ]) {
    const these = zones.filter((z) => z.tone === tone).map((z) => SPOKEN[z.key]);
    if (!these.length) continue;
    const names = these.map(([n]) => n);
    const list = names.length > 1 ? names.slice(0, -1).join(", ") + " y " + names.at(-1) : names[0];
    const verb = these.length > 1 || these[0][1] ? many : one;
    parts.push(verb + " " + list);
  }
  if (!parts.length) return zones.some((z) => z.status === "Referencia") ? "Primera referencia de las zonas visibles." : "";
  const line = parts.join(" · ");
  return line[0].toUpperCase() + line.slice(1) + ".";
}
