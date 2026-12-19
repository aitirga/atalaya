// Only Atalaya's own selectors can be requested, even for an old or edited local search.
const palettes = ["lagoon", "ember", "orchid", "forest", "cobalt", "rose", "honey", "slate"];
const layouts = ["feature", "compact", "gallery"];
const motifs = ["rings", "stripes", "dots", "plain"];

export function cardAttributes(design, enabled) {
  if (!enabled || !design || !palettes.includes(design.palette) ||
      !layouts.includes(design.layout) || !motifs.includes(design.motif)) return {};
  return { "data-palette": design.palette, "data-layout": design.layout, "data-motif": design.motif };
}
