// Ties the bars of the plate view to the ingredients: correcting how much of the plate a food covers
// changes its grams by the same factor. Amounts the user gave in grams stay as they are.

const tenth = (x) => Math.max(0.1, Math.round(x * 10) / 10);

/** The drafted parts, each remembering its region in the preview shown under `token`. */
export function linkParts(parts, preview, token) {
  return parts.map((p, i) => {
    const region = preview?.regions.find((r) => r.item === i);
    const fixed = p.low != null && p.low === p.high;
    return region?.share > 0 && !fixed
      ? { ...p, zone: { token, item: i, share: region.share, grams: p.grams, per: p.grams / region.share } }
      : p;
  });
}

/** Parts after setting `shares`, one per region. Grams typed by hand in between are the new starting point. */
export function applyShares(parts, token, regions, shares) {
  return parts.map((p) => {
    const at = p.zone?.token === token ? regions.findIndex((r) => r.item === p.zone.item) : -1;
    const share = shares[at];
    if (!(share > 0) || !(p.grams > 0)) return p;
    const per = p.grams === p.zone.grams ? p.zone.per : p.grams / p.zone.share;
    const grams = tenth(per * share);
    if (Math.abs(share - p.zone.share) < 1e-9) return p;
    return { ...p, grams, low: undefined, high: undefined, zone: { ...p.zone, share, grams, per } };
  });
}

/** Grams now, by the position each part had in the analysis. */
export function gramsOf(parts, token) {
  const grams = [];
  for (const p of parts) if (p.zone?.token === token) grams[p.zone.item] = p.grams;
  return grams;
}
