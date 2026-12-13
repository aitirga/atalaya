// A room's presence sensors, one tab each ("Sala de estar", "Comedor"). A map (Aqara FP400): where
// the people in the room are, live, and the sensor's own zones, which a configure mode paints cell
// by cell. The zones are kept on the sensor and each one is an occupancy entity in Home Assistant,
// named after it (see radar.py). Distance bands (SONOFF SNZB-06P24): radar-bands.js.
//
// The grid is the sensor's: 16 columns by 20 rows of 50 cm, column 0 on its left, row 0 next to
// it. The map draws it in centimetres, the sensor at the bottom looking up the page.

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { request, store, toast } from "../store.js";
import { planZones } from "../model.js";
import { Sheet } from "../sheet.js";
import { BandsCard, BandsEditor, BandsView, bandsSummary } from "./radar-bands.js";

const COLUMNS = 16;
const ROWS = 20;
const CELL = 50; // cm
const WIDTH = COLUMNS * CELL;
const DEPTH = ROWS * CELL;
const MAX_ZONES = 8;
const MASK_KINDS = ["edge", "interference", "entry_exit"];
const SHOWN_ROWS = 12; // 6 m: the map shows at least this deep, more when something is further
// The sensor numbers its columns from the right of the map (the side of positive x): checked on
// 2026-12-03 with two half-room zones, where people at x = -2 m were in the zone of columns 8-15.
const COLUMNS_FROM_RIGHT = true;

// ---- the grid's bits ------------------------------------------------------------------

/** 80 hexadecimal characters → the set of cells (row * 16 + column) they mark. */
export function decodeMask(hex = "") {
  const cells = new Set();
  for (let i = 0; i < 80; i++) {
    const nibble = parseInt(hex[i] || "0", 16) || 0;
    for (let bit = 0; bit < 4; bit++) if (nibble & (8 >> bit)) cells.add(i * 4 + bit);
  }
  return cells;
}

export function encodeMask(cells) {
  let hex = "";
  for (let i = 0; i < 80; i++) {
    let nibble = 0;
    for (let bit = 0; bit < 4; bit++) if (cells.has(i * 4 + bit)) nibble |= 8 >> bit;
    hex += nibble.toString(16);
  }
  return hex;
}

const cellOf = (row, column) => row * COLUMNS + column;
const left = (column) => (COLUMNS_FROM_RIGHT ? COLUMNS - 1 - column : column) * CELL - WIDTH / 2;
const top = (row) => DEPTH - (row + 1) * CELL; // the map's y grows down, the sensor's away from it

function cellAt(x, y) {
  const column = Math.floor((x + WIDTH / 2) / CELL);
  const row = Math.floor((DEPTH - y) / CELL);
  if (column < 0 || column >= COLUMNS || row < 0 || row >= ROWS) return null;
  return cellOf(row, COLUMNS_FROM_RIGHT ? COLUMNS - 1 - column : column);
}

const zoneColor = (id) => `var(--series-${((id - 1) % 8) + 1})`;
const LAYER_COLOR = { edge: "var(--text-3)", interference: "var(--warn)", entry_exit: "var(--ok)" };
const layerColor = (layer) => (layer.startsWith("z") ? zoneColor(Number(layer.slice(1))) : LAYER_COLOR[layer]);

/** The cells of one layer as rectangles, one per run of cells along a row. */
function runs(cells) {
  const out = [];
  for (let row = 0; row < ROWS; row++) {
    let start = null;
    for (let column = 0; column <= COLUMNS; column++) {
      const on = column < COLUMNS && cells.has(cellOf(row, column));
      if (on && start === null) start = column;
      if (!on && start !== null) {
        const a = left(start);
        const b = left(column - 1);
        out.push({ x: Math.min(a, b), y: top(row), w: (column - start) * CELL, h: CELL });
        start = null;
      }
    }
  }
  return out;
}

function centre(cells) {
  let x = 0;
  let y = 0;
  for (const cell of cells) {
    x += left(cell % COLUMNS) + CELL / 2;
    y += top(Math.floor(cell / COLUMNS)) + CELL / 2;
  }
  return cells.size ? { x: x / cells.size, y: y / cells.size } : null;
}

// ---- the map --------------------------------------------------------------------------

function useWatch(radarId) {
  // The sensor sends positions only while someone looks: renew the watch while the map is open.
  useEffect(() => {
    if (!radarId) return undefined;
    let timer;
    const renew = () =>
      request("radar", { action: "watch", radar: radarId })
        .then((answer) => {
          timer = setTimeout(renew, ((answer && answer.renew) || 30) * 1000);
        })
        .catch(() => {
          timer = setTimeout(renew, 5000);
        });
    renew();
    return () => clearTimeout(timer);
  }, [radarId]);
}

function RadarMap({ radar, layers, active, onPaint, compact = false }) {
  const svg = useRef(null);
  const stroke = useRef(null); // while painting: whether this stroke adds or removes cells
  const editing = !!onPaint;

  const paintAt = (event, starting) => {
    const element = svg.current;
    if (!element) return;
    const point = element.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    const local = point.matrixTransform(element.getScreenCTM().inverse());
    const cell = cellAt(local.x, local.y);
    if (cell === null) return;
    if (starting) stroke.current = !layers[active]?.has(cell);
    onPaint(cell, stroke.current);
  };

  const onDown = (event) => {
    if (!editing || !active) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    paintAt(event, true);
  };
  const onMove = (event) => editing && stroke.current !== null && paintAt(event, false);
  const onUp = () => {
    stroke.current = null;
  };

  const zoneLayers = Object.keys(layers)
    .filter((key) => key.startsWith("z"))
    .sort();
  const occupied = new Set(radar.zones.filter((zone) => zone.occupied).map((zone) => `z${zone.id}`));
  const names = Object.fromEntries(radar.zones.map((zone) => [`z${zone.id}`, zone.name]));
  const pad = compact ? 10 : 40;
  // Only as deep as the room is used (zones, areas, people), at least SHOWN_ROWS; all of it while painting.
  const used = Math.max(
    -1,
    ...Object.values(layers).flatMap((cells) => [...cells].map((cell) => Math.floor(cell / COLUMNS))),
    ...radar.targets.map((target) => Math.floor(target.y / CELL)),
  );
  const rows = editing ? ROWS : Math.min(ROWS, Math.max(SHOWN_ROWS, used + 3));
  const from = DEPTH - rows * CELL;

  return html`<svg
    ref=${svg}
    class=${`radar-map${editing ? " editing" : ""}${compact ? " compact" : ""}`}
    viewBox=${`${-WIDTH / 2 - pad} ${from - pad} ${WIDTH + 2 * pad} ${rows * CELL + 2 * pad}`}
    role="img"
    aria-label=${t("radar.map", { n: radar.targets.length })}
    onPointerDown=${onDown}
    onPointerMove=${onMove}
    onPointerUp=${onUp}
    onPointerCancel=${onUp}
  >
    <defs>
      <pattern id="radar-hatch" width="16" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="16" height="16" fill="currentColor" opacity="0.08"></rect>
        <line x1="0" y1="0" x2="0" y2="16" stroke="currentColor" stroke-width="6" opacity="0.35"></line>
      </pattern>
      <radialGradient id="radar-sweep" cx="50%" cy="100%" r="100%">
        <stop offset="0" stop-color="var(--accent)" stop-opacity="0.18"></stop>
        <stop offset="1" stop-color="var(--accent)" stop-opacity="0"></stop>
      </radialGradient>
    </defs>
    <rect class="floor" x=${-WIDTH / 2} y=${from} width=${WIDTH} height=${rows * CELL} rx="18"></rect>
    <path class="fan" d=${`M0 ${DEPTH} L${-WIDTH / 2} ${DEPTH - WIDTH / 2 / Math.tan(Math.PI / 3)} L${-WIDTH / 2} ${from} L${WIDTH / 2} ${from} L${WIDTH / 2} ${DEPTH - WIDTH / 2 / Math.tan(Math.PI / 3)} Z`}></path>
    ${!compact &&
    html`<g class="gridlines">
      ${Array.from({ length: COLUMNS - 1 }, (_, i) => html`<line x1=${-WIDTH / 2 + (i + 1) * CELL} y1=${from} x2=${-WIDTH / 2 + (i + 1) * CELL} y2=${DEPTH}></line>`)}
      ${Array.from({ length: rows - 1 }, (_, i) => html`<line x1=${-WIDTH / 2} y1=${DEPTH - (i + 1) * CELL} x2=${WIDTH / 2} y2=${DEPTH - (i + 1) * CELL} class=${(i + 1) % 2 ? "" : "metre"}></line>`)}
    </g>`}
    ${!compact &&
    [2, 4, 6, 8].filter((m) => m * 100 <= rows * CELL - 40).map((m) => html`<text class="metre-label" x=${WIDTH / 2 - 10} y=${DEPTH - m * 100 - 8}>${m} m</text>`)}
    ${MASK_KINDS.map(
      (kind) =>
        layers[kind] &&
        html`<g class=${`mask ${kind}${active === kind ? " active" : ""}`} style=${{ color: LAYER_COLOR[kind] }}>
          ${runs(layers[kind]).map((r) => html`<rect x=${r.x} y=${r.y} width=${r.w} height=${r.h} fill="url(#radar-hatch)"></rect>`)}
        </g>`,
    )}
    ${zoneLayers.map((key) => {
      const cells = layers[key];
      const middle = centre(cells);
      const dim = editing && active && active !== key;
      return html`<g key=${key} class=${`zone${occupied.has(key) ? " occupied" : ""}${dim ? " dim" : ""}${active === key ? " active" : ""}`} style=${{ color: layerColor(key) }}>
        ${runs(cells).map((r) => html`<rect x=${r.x} y=${r.y} width=${r.w} height=${r.h}></rect>`)}
        ${middle && !compact && html`<text class="zone-label" x=${middle.x} y=${middle.y + 9}>${names[key] || t("radar.zone_n", { n: key.slice(1) })}</text>`}
      </g>`;
    })}
    <g class="sensor" transform=${`translate(0 ${DEPTH})`}>
      <circle r="26"></circle>
      <circle r="10" class="core"></circle>
    </g>
    ${radar.targets.map(
      (target) =>
        html`<g
          key=${target.id}
          class=${`target${target.zone ? " in-zone" : ""}`}
          style=${{ transform: `translate(${target.x}px, ${DEPTH - target.y}px)`, color: target.zone ? zoneColor(target.zone) : "var(--accent)" }}
        >
          <circle r=${compact ? 60 : 46} class="halo"></circle>
          <circle r=${compact ? 34 : 24} class="dot"></circle>
        </g>`,
    )}
  </svg>`;
}

// ---- in a room ------------------------------------------------------------------------

const layersOf = (radar) => ({
  ...Object.fromEntries(radar.zones.map((zone) => [`z${zone.id}`, decodeMask(zone.mask)])),
  ...Object.fromEntries(MASK_KINDS.map((kind) => [kind, decodeMask(radar.masks[kind])])),
});

function summary(radar) {
  const people = radar.targets.length || (radar.occupied ? radar.count || 1 : 0);
  if (!radar.occupied && !people) return t("radar.empty");
  const where = radar.zones.filter((zone) => zone.occupied).map((zone) => zone.name || t("radar.zone_n", { n: zone.id }));
  const who = t(people === 1 ? "radar.one" : "radar.many", { n: people || 1 });
  return where.length ? `${who} · ${where.join(", ")}` : who;
}

/** The radar in a room's panel: its zones, lit when someone is in them; it opens the live map.
 * It does not ask for positions itself: tracking costs radio time, so only the whole map asks. */
export function RadarCard({ radar, onOpen }) {
  return html`<button type="button" class="radar-card" onClick=${() => onOpen(radar.id)}>
    <${RadarMap} radar=${radar} layers=${layersOf(radar)} compact />
    <span class="radar-card-text">
      <strong>${summary(radar)}</strong>
      <span>${radar.zones.length ? t("radar.zones_n", { n: radar.zones.length }) : t("radar.no_zones")}</span>
    </span>
    <${Icon} name="chevron" />
  </button>`;
}

function roomRadars(zones) {
  return (store.radars || []).map((radar) => {
    const area = zones.byEntity.get(radar.entity);
    return area ? { ...radar, area } : radar;
  });
}

export const radarsIn = (areas) => roomRadars(planZones(store)).filter((radar) => radar.area && areas.includes(radar.area));

/** One tab per sensor, lit while it sees someone. */
function RadarTabs({ radars, shown, onShow }) {
  return html`<div class="seg radar-tabs" role="tablist" style=${{ "--tabs": radars.length }}>
    ${radars.map(
      (radar) => html`<button
        type="button"
        role="tab"
        key=${radar.id}
        aria-selected=${String(radar.id === shown)}
        aria-pressed=${String(radar.id === shown)}
        onClick=${() => onShow(radar.id)}
      >
        <span class=${`radar-dot${radar.occupied ? " on" : ""}`}></span>${radar.label || radar.name}
      </button>`,
    )}
  </div>`;
}

/** The presence block of a room's panel: its sensors as tabs when there are several. */
export function PresenceBlock({ radars, onOpen }) {
  const [shown, setShown] = useState(radars[0]?.id);
  const radar = radars.find((candidate) => candidate.id === shown) || radars[0];
  if (!radar) return null;
  const Card = radar.kind === "bands" ? BandsCard : RadarCard;
  return html`<div class="group-title"><span>${t("radar.title")}</span></div>
    ${radars.length > 1 && html`<${RadarTabs} radars=${radars} shown=${radar.id} onShow=${setShown} />`}
    <${Card} key=${radar.id} radar=${radar} onOpen=${onOpen} />`;
}

// ---- the whole radar ------------------------------------------------------------------

function ZoneRow({ zone }) {
  return html`<div class=${`radar-zone${zone.occupied ? " occupied" : ""}`}>
    <span class="swatch" style=${{ background: zoneColor(zone.id) }}></span>
    <span class="grow">
      <strong>${zone.name || t("radar.zone_n", { n: zone.id })}</strong>
      ${zone.entity && html`<code>${zone.entity}</code>`}
    </span>
    <span class="radar-state">${zone.occupied ? t("radar.someone") : t("radar.nobody")}</span>
  </div>`;
}

function Editor({ radar, onDone }) {
  const original = useMemo(() => layersOf(radar), []);
  const [layers, setLayers] = useState(() => Object.fromEntries(Object.entries(original).map(([k, v]) => [k, new Set(v)])));
  const [names, setNames] = useState(() => Object.fromEntries(radar.zones.map((zone) => [zone.id, zone.name])));
  const [active, setActive] = useState(radar.zones[0] ? `z${radar.zones[0].id}` : null);
  const [label, setLabel] = useState(radar.label || "");
  const [saving, setSaving] = useState(false);
  const zoneIds = Object.keys(layers)
    .filter((key) => key.startsWith("z"))
    .map((key) => Number(key.slice(1)))
    .sort((a, b) => a - b);

  const paint = (cell, on) =>
    setLayers((current) => {
      const cells = current[active];
      if (!cells || cells.has(cell) === on) return current;
      const next = new Set(cells);
      if (on) next.add(cell);
      else next.delete(cell);
      return { ...current, [active]: next };
    });

  const addZone = () => {
    const free = Array.from({ length: MAX_ZONES }, (_, i) => i + 1).find((id) => !layers[`z${id}`]);
    if (!free) return;
    setLayers({ ...layers, [`z${free}`]: new Set() });
    setNames({ ...names, [free]: "" });
    setActive(`z${free}`);
  };
  const dropZone = (id) => {
    const { [`z${id}`]: _, ...rest } = layers;
    setLayers(rest);
    if (active === `z${id}`) setActive(null);
  };

  const save = async () => {
    setSaving(true);
    try {
      const before = Object.fromEntries(radar.zones.map((zone) => [zone.id, zone]));
      for (const id of new Set([...Object.keys(before).map(Number), ...zoneIds])) {
        const cells = layers[`z${id}`];
        const mask = cells ? encodeMask(cells) : null;
        const name = (names[id] || "").trim();
        if (!cells || cells.size === 0) {
          if (before[id]) await request("radar", { action: "remove", radar: radar.id, zone: id });
        } else if (!before[id] || before[id].mask !== mask) {
          await request("radar", { action: "zone", radar: radar.id, zone: id, mask, name });
        } else if ((before[id].name || "") !== name) {
          await request("radar", { action: "name", radar: radar.id, zone: id, name });
        }
      }
      for (const kind of MASK_KINDS) {
        const mask = encodeMask(layers[kind]);
        if (mask !== radar.masks[kind]) await request("radar", { action: "mask", radar: radar.id, kind, mask });
      }
      if (label.trim() !== (radar.label || "")) await request("radar", { action: "label", radar: radar.id, label });
      toast(t("radar.saved"));
      onDone();
    } catch (error) {
      toast(error.message);
    } finally {
      setSaving(false);
    }
  };

  const learn = () =>
    request("radar", { action: "learn", radar: radar.id })
      .then(() => toast(t("radar.learning")))
      .catch((error) => toast(error.message));

  const activeZone = active && active.startsWith("z") ? Number(active.slice(1)) : null;
  return html`
    <div class="radar-tools">
      <div class="radar-name">
        <input type="text" maxlength="24" placeholder=${t("radar.label_placeholder")} aria-label=${t("radar.label")} value=${label} onInput=${(event) => setLabel(event.currentTarget.value)} />
      </div>
      <div class="radar-layers" role="radiogroup" aria-label=${t("radar.paint")}>
        ${zoneIds.map(
          (id) => html`<button type="button" role="radio" aria-checked=${String(active === `z${id}`)} class="chip" style=${{ "--chip": zoneColor(id) }} onClick=${() => setActive(`z${id}`)}>
            <span class="swatch"></span>${names[id] || t("radar.zone_n", { n: id })}
          </button>`,
        )}
        ${zoneIds.length < MAX_ZONES && html`<button type="button" class="chip add" onClick=${addZone}><${Icon} name="plus" />${t("radar.new_zone")}</button>`}
      </div>
      <div class="radar-layers" role="radiogroup" aria-label=${t("radar.areas")}>
        ${MASK_KINDS.map(
          (kind) => html`<button type="button" role="radio" aria-checked=${String(active === kind)} class=${`chip mask ${kind}`} style=${{ "--chip": LAYER_COLOR[kind] }} onClick=${() => setActive(kind)}>
            <span class="swatch"></span>${t(`radar.mask.${kind}`)}
          </button>`,
        )}
      </div>
      ${activeZone &&
      html`<div class="radar-name">
        <input
          type="text"
          maxlength="40"
          placeholder=${t("radar.name_placeholder")}
          value=${names[activeZone] || ""}
          onInput=${(event) => setNames({ ...names, [activeZone]: event.currentTarget.value })}
        />
        <button type="button" class="btn small" title=${t("radar.delete")} onClick=${() => dropZone(activeZone)}><${Icon} name="trash" /></button>
      </div>`}
      <p class="radar-hint">${active ? t(active.startsWith("z") ? "radar.hint_zone" : `radar.hint.${active}`) : t("radar.hint_pick")}</p>
    </div>
    <div class="radar-frame"><${RadarMap} radar=${radar} layers=${layers} active=${active} onPaint=${active ? paint : null} /></div>
    <div class="radar-actions">
      <button type="button" class="btn" onClick=${onDone} disabled=${saving}>${t("radar.cancel")}</button>
      <button type="button" class="btn" onClick=${learn} disabled=${saving} title=${t("radar.learn_hint")}><${Icon} name="refresh" />${t("radar.learn")}</button>
      <span class="grow"></span>
      <button type="button" class="btn primary" onClick=${save} disabled=${saving}><${Icon} name="check" />${t(saving ? "radar.saving" : "radar.save")}</button>
    </div>
  `;
}

export function RadarSheet({ radarId, onClose }) {
  const zones = planZones(store);
  const all = roomRadars(zones);
  const [shownId, setShownId] = useState(radarId);
  const [editing, setEditing] = useState(false);
  const opened = all.find((candidate) => candidate.id === radarId);
  // The other sensors of the same room, as tabs: the one opened from the panel first shown.
  const siblings = opened?.area ? all.filter((candidate) => candidate.area === opened.area) : opened ? [opened] : [];
  const radar = siblings.find((candidate) => candidate.id === shownId) || opened;
  useWatch(radar?.kind === "map" ? radar.id : null);
  if (!radar) return null;
  const areaName = zones.names.get(radar.area) || store.areas.find((candidate) => candidate.id === radar.area)?.name;
  const show = (id) => {
    setShownId(id);
    setEditing(false);
  };
  const tabs = siblings.length > 1 && !editing && html`<${RadarTabs} radars=${siblings} shown=${radar.id} onShow=${show} />`;
  if (radar.kind === "bands") {
    return html`<${Sheet}
      label=${t("radar.title")}
      title=${areaName ? t("radar.title_in", { room: areaName }) : t("radar.title")}
      subtitle=${`${radar.label} · ${bandsSummary(radar)}`}
      onClose=${onClose}
      className="radar-sheet"
      actions=${!editing && html`<button type="button" class="btn small" onClick=${() => setEditing(true)}><${Icon} name="pen" /><span>${t("radar.configure")}</span></button>`}
    >
      ${tabs}
      ${editing ? html`<${BandsEditor} key=${radar.id} radar=${radar} onDone=${() => setEditing(false)} />` : html`<${BandsView} radar=${radar} />`}
    <//>`;
  }
  const facts = [
    radar.lux != null && `${radar.lux} lx`,
    radar.activity && radar.activity !== "none" && t(`radar.activity.${radar.activity}`),
    radar.install?.mode && t(`radar.install.${radar.install.mode}`),
  ].filter(Boolean);
  return html`<${Sheet}
    label=${t("radar.title")}
    title=${areaName ? t("radar.title_in", { room: areaName }) : t("radar.title")}
    subtitle=${siblings.length > 1 ? `${radar.label} · ${summary(radar)}` : summary(radar)}
    onClose=${onClose}
    className="radar-sheet"
    actions=${!editing && html`<button type="button" class="btn small" onClick=${() => setEditing(true)}><${Icon} name="pen" /><span>${t("radar.configure")}</span></button>`}
  >
    ${tabs}
    ${editing
      ? html`<${Editor} key=${radar.id} radar=${radar} onDone=${() => setEditing(false)} />`
      : html`
          <div class="radar-frame"><${RadarMap} radar=${radar} layers=${layersOf(radar)} /></div>
          <p class="radar-facts">
            ${facts.join(" · ")}
            ${radar.paused_until
              ? html` · <span class="muted">${t("radar.paused", { min: Math.max(1, Math.ceil((radar.paused_until * 1000 - Date.now()) / 60000)) })}</span>`
              : !radar.tracking && html` · <span class="muted">${t("radar.waking")}</span>`}
          </p>
          <div class="group-title"><span>${t("radar.zones")}</span></div>
          ${radar.zones.length
            ? html`<div class="rows card-ish">${radar.zones.map((zone) => html`<${ZoneRow} key=${zone.id} zone=${zone} />`)}</div>`
            : html`<p class="radar-empty">${t("radar.no_zones_hint")}</p>`}
        `}
  <//>`;
}
