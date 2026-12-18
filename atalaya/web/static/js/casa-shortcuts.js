// The Tools panel keeps its full catalogue. Only the hold on the bottom tab is limited to four.
const fixed = ["tv", "tools/robot", "tools", "tools/nutrition"];
export const appliancePrefix = "appliance:";

export function casaShortcuts(pages, last) {
  const pinned = fixed.map(id => pages.find(page => page.id === id)).filter(Boolean);
  if (pinned.length === fixed.length) return pinned;
  const rest = pages.filter(page => page.id !== "tools/gastos" && !fixed.includes(page.id));
  // Prefer a fault, then live playback, a running appliance, or active heating/cooling.
  // Break ties with the last eligible destination on this device. Clima is the initial fallback.
  const rank = page => (page.priority || 0) * 2 + Number(page.id === last);
  const extra = rest.reduce((best, page) => !best || rank(page) > rank(best) ? page : best, null);
  return extra ? [...pinned, extra] : pinned;
}

export function recentCasaPage(hash) {
  const match = /^#\/casa(?:\/(tools\/[a-z]+))?$/.exec(hash);
  if (!match || match[1] === "tools/gastos" || fixed.includes(match[1])) return null;
  return match[1] || "";
}
