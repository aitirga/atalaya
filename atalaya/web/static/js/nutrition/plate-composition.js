import { html, useEffect, useState } from "../../vendor/preact-htm.js";

export const percent = (x) => (x > 0 && x < 0.01 ? "<1" : Math.round(x * 100)) + " %";

// The Healthy Eating Plate (Harvard T.H. Chan School of Public Health), read on the visible surface:
// half vegetables and fruit, a quarter protein, a quarter grains and starches. Dairy, fats and sweets
// fall outside the three targets.
export const BALANCE = [
  { key: "veg", name: "Verdura y fruta", target: 0.5, color: "#86e06f", groups: ["verdura", "fruta"] },
  { key: "protein", name: "Proteína", target: 0.25, color: "#ff8f6b", groups: ["proteina"] },
  { key: "carbs", name: "Hidratos", target: 0.25, color: "#ffcb59", groups: ["hidratos"] },
  { key: "other", name: "Otros", target: 0, color: "#9fb0b7", groups: ["lacteo", "grasa", "otro"] },
];

/** Share of each balance group, or null when too little of the food has a known group. */
export function balanceOf(regions) {
  const known = regions.filter((r) => r.group && r.share > 0);
  const total = known.reduce((a, r) => a + r.share, 0);
  const all = regions.reduce((a, r) => a + (r.share || 0), 0);
  if (known.length < 2 || !total || total < 0.7 * all) return null;
  return BALANCE.map((b) => ({
    ...b,
    value: known.filter((r) => b.groups.includes(r.group)).reduce((a, r) => a + r.share, 0) / total,
  }));
}

export function balanceNote(balance) {
  const main = balance.filter((b) => b.target).map((b) => ({ ...b, diff: b.value - b.target }));
  const over = main.filter((b) => b.diff > 0.1).sort((a, b) => b.diff - a.diff)[0];
  const under = main.filter((b) => b.diff < -0.1).sort((a, b) => a.diff - b.diff)[0];
  const name = (b) => b.name.toLowerCase();
  if (over && under) return "Más " + name(over) + " y menos " + name(under) + " que el plato de referencia.";
  if (over) return "Más " + name(over) + " que el plato de referencia.";
  if (under) return "Menos " + name(under) + " que el plato de referencia.";
  return "Cerca del reparto de referencia.";
}

// Donut segments drawn with dash arrays, so that they can grow from zero.
function ring(items, key, r, width, ready, className) {
  const length = 2 * Math.PI * r;
  let start = 0;
  return items.map((item) => {
    const size = item[key] * length;
    const shown = ready ? Math.max(0, size - (size > 4 ? 2 : 0)) : 0;
    const arc = html`<circle
      class=${className}
      cx="60"
      cy="60"
      r=${r}
      stroke=${item.color}
      stroke-width=${width}
      stroke-dasharray=${shown + " " + length}
      stroke-dashoffset=${-start}
    />`;
    start += size;
    return arc;
  });
}

function useGrow(deps) {
  const [ready, set] = useState(false);
  useEffect(() => {
    set(false);
    let inner;
    const outer = requestAnimationFrame(() => (inner = requestAnimationFrame(() => set(true))));
    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
    };
  }, deps);
  return ready;
}

function Balance({ balance, ready }) {
  const shown = balance.filter((b) => b.target || b.value >= 0.005);
  const veg = balance[0];
  return html`<div class="nu-balance">
    <svg viewBox="0 0 120 120" role="img" aria-label=${"Verdura y fruta " + percent(veg.value)}>
      <circle class="nu-balance-base" cx="60" cy="60" r="41" />
      ${ring(balance, "target", 55, 4, ready, "nu-balance-goal")}
      ${ring(balance, "value", 41, 17, ready, "nu-balance-arc")}
      <text x="60" y="61" class="nu-balance-value">${percent(veg.value)}</text>
      <text x="60" y="76" class="nu-balance-label">verdura</text>
    </svg>
    <div class="nu-balance-rows">
      ${shown.map(
        (b) => html`<div class="nu-balance-row" style=${{ "--tone": b.color }}>
          <span><i />${b.name}</span>
          <b>${percent(b.value)}</b>
          <div class="nu-balance-track">
            <div style=${{ width: (ready ? b.value * 100 : 0) + "%" }} />
            ${b.target ? html`<u style=${{ left: b.target * 100 + "%" }} />` : null}
          </div>
        </div>`,
      )}
    </div>
    <small class="nu-balance-note"
      >${balanceNote(balance)} Referencia del plato saludable: ½ verdura y fruta, ¼ proteína, ¼ hidratos.</small
    >
  </div>`;
}

/** Stacked surface shares of every food, then the balance against the reference plate. */
export function Composition({ regions, selected, select, cover }) {
  const ready = useGrow([regions]);
  const balance = balanceOf(regions);
  return html`<div class="nu-compo">
    <div class="nu-compo-head">
      <b>Proporciones</b>
      <small>${cover ? "La comida ocupa el " + percent(cover) + " del plato" : "Superficie de cada alimento"}</small>
    </div>
    <div class="nu-compo-bar" role="group" aria-label="Reparto de la superficie con comida">
      ${regions.map(
        (r, i) => html`<button
          type="button"
          aria-pressed=${selected === i}
          aria-label=${r.name + ", " + percent(r.share)}
          data-dim=${selected >= 0 && selected !== i}
          style=${{ flexGrow: ready ? Math.max(r.share, 0.006) : 0.001, "--zone": r.color }}
          onClick=${() => select(i)}
        >
          ${r.share >= 0.11 ? html`<span>${percent(r.share)}</span>` : null}
        </button>`,
      )}
    </div>
    ${balance ? html`<${Balance} balance=${balance} ready=${ready} />` : null}
  </div>`;
}
