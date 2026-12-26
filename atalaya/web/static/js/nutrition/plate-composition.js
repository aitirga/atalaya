import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";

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

export const LEAST = 0.01;

/** Shares after setting one of them: the others give or take in proportion, the foods in `held` last. */
export function setShare(shares, index, value, held = []) {
  const others = shares.map((s, i) => i).filter((i) => i !== index && shares[i] > 0);
  if (!others.length) return shares;
  const target = Math.max(LEAST, Math.min(1 - LEAST * others.length, value));
  const next = [...shares];
  next[index] = target;
  let left = 1 - target;
  const free = others.filter((i) => !held.includes(i));
  const kept = others.filter((i) => held.includes(i));
  const sum = (list) => list.reduce((a, i) => a + shares[i], 0);
  // What was set by hand stays while the rest has room to absorb the change.
  const loose = free.length && left - sum(kept) >= LEAST * free.length ? free : others;
  if (loose === free) left -= sum(kept);
  // Nobody goes under the least: whoever would is fixed there and the rest shares what remains.
  let open = loose;
  for (;;) {
    const total = sum(open);
    const low = open.filter((i) => (shares[i] / total) * left < LEAST);
    if (!low.length || low.length === open.length) {
      for (const i of open) next[i] = low.length ? left / open.length : (shares[i] / total) * left;
      return next;
    }
    for (const i of low) next[i] = LEAST;
    left -= LEAST * low.length;
    open = open.filter((i) => !low.includes(i));
  }
}

/** Shares after dragging the border between two neighbours of the bar: only those two change. */
export function moveBorder(shares, first, second, delta) {
  const both = shares[first] + shares[second];
  const next = [...shares];
  next[first] = Math.max(Math.min(LEAST, both / 2), Math.min(both - Math.min(LEAST, both / 2), shares[first] + delta));
  next[second] = both - next[first];
  return next;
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
  return html`<div class="nu-harvard">
    <svg viewBox="0 0 120 120" role="img" aria-label=${"Verdura y fruta " + percent(veg.value)}>
      <circle class="nu-harvard-base" cx="60" cy="60" r="41" />
      ${ring(balance, "target", 55, 4, ready, "nu-harvard-goal")}
      ${ring(balance, "value", 41, 17, ready, "nu-harvard-arc")}
      <text x="60" y="61" class="nu-harvard-value">${percent(veg.value)}</text>
      <text x="60" y="76" class="nu-harvard-label">verdura</text>
    </svg>
    <div class="nu-harvard-rows">
      ${shown.map(
        (b) => html`<div class="nu-harvard-row" style=${{ "--tone": b.color }}>
          <span><i />${b.name}</span>
          <b>${percent(b.value)}</b>
          <div class="nu-harvard-track">
            <div style=${{ width: (ready ? b.value * 100 : 0) + "%" }} />
            ${b.target ? html`<u style=${{ left: b.target * 100 + "%" }} />` : null}
          </div>
        </div>`,
      )}
    </div>
    <small class="nu-harvard-note"
      >${balanceNote(balance)} Referencia del plato saludable: ½ verdura y fruta, ¼ proteína, ¼ hidratos.</small
    >
  </div>`;
}

/** The border between two foods of the bar: drag it, or use the arrow keys. */
function Border({ regions, first, second, change, bar }) {
  const from = useRef(null);
  const shares = regions.map((r) => r.share || 0);
  const move = (e) => {
    if (!from.current) return;
    const width = bar.current.getBoundingClientRect().width;
    change(moveBorder(from.current.shares, first, second, (e.clientX - from.current.x) / width), [first, second]);
  };
  const end = () => (from.current = null);
  return html`<i
    class="nu-compo-grip"
    role="slider"
    tabindex="0"
    aria-label=${"Límite entre " + regions[first].name + " y " + regions[second].name}
    aria-valuemin="0"
    aria-valuemax="100"
    aria-valuenow=${Math.round(shares[first] * 100)}
    aria-valuetext=${regions[first].name + " " + percent(shares[first]) + ", " + regions[second].name + " " + percent(shares[second])}
    onPointerDown=${(e) => {
      e.preventDefault();
      e.stopPropagation();
      e.currentTarget.setPointerCapture(e.pointerId);
      from.current = { x: e.clientX, shares };
    }}
    onPointerMove=${move}
    onPointerUp=${end}
    onPointerCancel=${end}
    onLostPointerCapture=${end}
    onKeyDown=${(e) => {
      const step = { ArrowLeft: -0.01, ArrowDown: -0.01, ArrowRight: 0.01, ArrowUp: 0.01 }[e.key];
      if (!step) return;
      e.preventDefault();
      change(moveBorder(shares, first, second, step), [first, second]);
    }}
  ></i>`;
}

/** Stacked surface shares of every food, then the balance against the reference plate.
 * With `change`, the borders of the bar can be dragged and «Ajustar» opens a slider per food. */
export function Composition({ regions, selected, select, cover, change, adjusting, adjust, edited, reset }) {
  const ready = useGrow([regions.length]);
  const bar = useRef();
  const shown = regions.map((r, i) => i).filter((i) => regions[i].share > 0);
  const balance = balanceOf(regions);
  return html`<div class="nu-compo">
    <div class="nu-compo-head">
      <b>Proporciones</b>
      ${
        change
          ? html`<span class="nu-compo-tools">
              ${edited ? html`<button type="button" onClick=${reset}>Deshacer</button>` : null}
              <button type="button" aria-pressed=${adjusting} onClick=${() => adjust(!adjusting)}>
                ${adjusting ? "Listo" : "Ajustar"}
              </button>
            </span>`
          : null
      }
      <small
        >${
          adjusting
            ? "Mueve las barras. Los gramos cambian con ellas."
            : edited
              ? "Ajustadas por ti"
              : cover
                ? "La comida ocupa el " + percent(cover) + " del plato"
                : "Superficie de cada alimento"
        }</small
      >
    </div>
    <div class="nu-compo-bar" ref=${bar} data-live=${!!edited} role="group" aria-label="Reparto de la superficie con comida">
      ${shown.map((i, k) => {
        const r = regions[i];
        return html`${
          k && change
            ? html`<${Border} regions=${regions} first=${shown[k - 1]} second=${i} change=${change} bar=${bar} />`
            : null
        }<button
          type="button"
          aria-pressed=${selected === i}
          aria-label=${r.name + ", " + percent(r.share)}
          data-dim=${selected >= 0 && selected !== i}
          style=${{ flexGrow: ready ? Math.max(r.share, 0.006) : 0.001, "--zone": r.color }}
          onClick=${() => select(i)}
        >
          ${r.share >= 0.11 ? html`<span>${percent(r.share)}</span>` : null}
        </button>`;
      })}
    </div>
    ${balance ? html`<${Balance} balance=${balance} ready=${ready} />` : null}
  </div>`;
}
