// Prefer the fresh platform response, retaining the order within each group.
export function mediaResults(...lists) {
  const unique = new Map();
  for (const item of lists.flat()) {
    if (!item?.url || unique.has(item.url)) continue;
    unique.set(item.url, item);
  }
  return [...unique.values()].sort((a, b) => Number(!!b.live) - Number(!!a.live));
}
