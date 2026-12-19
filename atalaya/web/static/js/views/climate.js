// The house in 3D, every room's temperature in one chart (humidity on demand), then each climate device.
// The charts show a whole day (or week) that can be stepped back and forth; behind the temperatures,
// grey bars show the heating in tado's three strengths (charts.js, spending.py, tado.py).

import { html, useEffect, useMemo, useState } from "../../vendor/preact-htm.js";
import { LineChart, TimeChart, heatingHours, levelAt, strengthName, useHeating, useHistories } from "../charts.js";
import { Icon } from "../icons.js";
import { degrees, num, t } from "../i18n.js";
import { isDown } from "../model.js";
import { effectiveLang, store } from "../store.js";
import { useTadoLink } from "../tado-link.js";
import { SectionHead, Thermostat, climateReading, climateTone, useFold } from "../ui.js";
import { ClimatePlan, HELPERS, climatePlan } from "./climate-plan.js";
import "../strings-house.js";
import { HouseView } from "./house.js";
import { SunStrip } from "./sun-strip.js";

// Rooms keep their colour whatever is shown or hidden: the colour follows the room, never its rank.
const SERIES = 8;
const colorOf = (index) => `var(--series-${(index % SERIES) + 1})`;
const OUTDOOR_COLOR = "var(--text-3)";
// The sensors behind a room's average share its colour, each with its own dash.
const DASHES = ["6 4", "1.5 4", "10 4 2 4"];
const SPANS = ["day", "week"];

function readPref(key, fallback) {
  try {
    return localStorage.getItem(`atalaya.${key}`) ?? fallback;
  } catch {
    return fallback;
  }
}

function writePref(key, value) {
  try {
    localStorage.setItem(`atalaya.${key}`, value);
  } catch {
    /* storage can be blocked; the choice just lasts this visit */
  }
}

/** The rooms that have a temperature, each with its colour, plus the weather outside. */
export function climateSeries(home) {
  const rooms = home.rooms
    .filter((room) => room.temperatureSource)
    .map((room, index) => ({
      key: room.id || "other",
      name: room.name || t("room.other"),
      color: colorOf(index),
      temperature: room.temperature,
      temperatureSource: room.temperatureSource,
      humidity: room.humidity,
      humiditySource: room.humiditySource,
      parts: (room.temperatureParts || []).map((part, i) => {
        const damp = (room.humidityParts || []).find((item) => item.device && item.device === part.device);
        return {
          key: `${room.id || "other"}:${part.id}`,
          name: part.name,
          color: colorOf(index),
          dash: DASHES[i % DASHES.length],
          temperature: part.value,
          temperatureSource: part.id,
          humidity: damp?.value ?? null,
          humiditySource: damp?.id || null,
        };
      }),
    }));
  const weather = home.weather && !isDown(home.weather) ? home.weather : null;
  const outdoor = home.forecast?.entity_id
    ? {
        key: "outdoor",
        name: t("hero.outdoor"),
        color: OUTDOOR_COLOR,
        dashed: true,
        temperature: weather?.a.temperature ?? null,
        temperatureSource: home.forecast.entity_id,
        humidity: weather?.a.humidity ?? null,
        humiditySource: null,
        parts: [],
      }
    : null;
  return outdoor ? [...rooms, outdoor] : rooms;
}

function readSet(key) {
  try {
    return new Set(JSON.parse(readPref(key, "[]")));
  } catch {
    return new Set();
  }
}

/** The legend's line sample for a sensor behind an average: its dash, in the room's colour. */
const DashSample = ({ dash }) =>
  html`<svg class="legend-dash" viewBox="0 0 24 6" aria-hidden="true"><line x1="2" y1="3" x2="22" y2="3" style=${`stroke-dasharray:${dash}`} /></svg>`;

/** The lowest and highest reading of a series in the window, or null. */
function rangeOf(points, start, end) {
  const inside = (points || []).filter(([when]) => when >= start && when < end).map(([, value]) => value);
  return inside.length > 1 ? { low: Math.min(...inside), high: Math.max(...inside) } : null;
}

/** The comfort the house aims at in this season, drawn as a soft band on the temperatures. */
function comfortTarget() {
  const plan = climatePlan(store.states);
  const key = plan?.season === "winter" ? HELPERS.comfort : plan?.season === "summer" ? HELPERS.summer : null;
  const value = key ? Number(store.states[key]?.s) : NaN;
  return Number.isFinite(value) ? { value, margin: 0.5, label: t("temps.comfort", { t: degrees(value, 0) }) } : null;
}

/** The heaters as grey bars for a chart, named for its legend and tooltip. */
function heatBands(heaters, only) {
  return heaters
    .filter((heater) => !only || heater.entity === only)
    .map((heater) => ({ key: heater.entity, name: t("heat.band"), segments: heater.segments, method: heater.method }));
}

// ---- the window: a day or a week, this one or one before -------------------------------

const shortDate = (date) => date.toLocaleDateString(effectiveLang(), { weekday: "short", day: "numeric", month: "short" });

/** [start, end] in unix seconds of the day (or the week, from Monday) `offset` steps from this one. */
export function windowOf(span, offset, today = new Date()) {
  const start = new Date(today);
  start.setHours(0, 0, 0, 0);
  if (span === "week") start.setDate(start.getDate() - ((start.getDay() + 6) % 7) + offset * 7);
  else start.setDate(start.getDate() + offset);
  const end = new Date(start);
  end.setDate(end.getDate() + (span === "week" ? 7 : 1));
  return [start.getTime() / 1000, end.getTime() / 1000];
}

function windowLabel(span, offset, start, end) {
  if (span === "week") {
    if (offset === 0) return t("temps.this_week");
    if (offset === -1) return t("temps.last_week");
    const format = { day: "numeric", month: "short" };
    const last = new Date((end - 86400) * 1000);
    return `${new Date(start * 1000).toLocaleDateString(effectiveLang(), format)} – ${last.toLocaleDateString(effectiveLang(), format)}`;
  }
  if (offset === 0) return t("temps.today");
  if (offset === -1) return t("temps.yesterday");
  return shortDate(new Date(start * 1000));
}

const OLDEST = { day: -365, week: -52 };

function useWindow() {
  const [span, setSpan] = useState(() => (readPref("temps.span", "day") === "week" ? "week" : "day"));
  const [offset, setOffset] = useState(0);
  // A page left open past midnight moves on to the new day.
  const [, setDay] = useState(() => new Date().getDate());
  useEffect(() => {
    const timer = setInterval(() => setDay(new Date().getDate()), 60 * 1000);
    return () => clearInterval(timer);
  }, []);
  const [start, end] = windowOf(span, offset);
  return {
    span,
    offset,
    start,
    end,
    label: windowLabel(span, offset, start, end),
    pick(value) {
      setSpan(value);
      setOffset(0);
      writePref("temps.span", value);
    },
    step(by) {
      setOffset((current) => Math.min(0, Math.max(OLDEST[span], current + by)));
    },
    reset: () => setOffset(0),
  };
}

function WindowPicker({ win }) {
  return html`<span class="seg" role="group" aria-label=${t("temps.range")}>
      ${SPANS.map(
        (value) => html`<button type="button" aria-pressed=${String(win.span === value)} onClick=${() => win.pick(value)}>${t(`temps.${value}`)}</button>`,
      )}
    </span>
    <span class="day-nav" role="group" aria-label=${t("temps.when")}>
      <button type="button" class="round" aria-label=${t("temps.prev")} title=${t("temps.prev")} onClick=${() => win.step(-1)}>
        <${Icon} name="chevron" />
      </button>
      <button type="button" class="day-nav-label" title=${win.offset ? t("temps.back") : ""} onClick=${win.reset} disabled=${win.offset === 0}>
        ${win.label}
      </button>
      <button type="button" class="round" aria-label=${t("temps.next")} title=${t("temps.next")} onClick=${() => win.step(1)} disabled=${win.offset === 0}>
        <${Icon} name="chevron" />
      </button>
    </span>`;
}

// ---- the heating's note, and linking tado ------------------------------------------------

function noteKey(method) {
  return method === "tado" ? "heat.note_tado" : method === "measured" ? "heat.note_measured" : "heat.note";
}

/** A button to link tado, and then the code to confirm on tado's page. */
function TadoLinkButton({ onLinked }) {
  const { pending, busy, link } = useTadoLink(onLinked);
  if (pending)
    return html`<span class="tado-pending">
      ${t("tado.confirm", { code: pending.code })}
      <a href=${pending.url} target="_blank" rel="noopener">${t("tado.open")}</a>
    </span>`;
  return html`<button type="button" class="note-action" disabled=${busy} onClick=${link}>${t("tado.link")}</button>`;
}

/** What the grey bars are, and, while tado is not linked, a button to link it (it is unlinked in Integraciones). */
function HeatNote({ method, tado, onLinked }) {
  return html`<div class="chart-note">
    <i></i>
    <span>${t(noteKey(method))}</span>
    ${tado && !tado.linked && !store.guest && html`<${TadoLinkButton} onLinked=${onLinked} />`}
  </div>`;
}

// ---- the charts ---------------------------------------------------------------------------

function Temperatures({ home, win, heating, onLinked }) {
  const [humidity, setHumidity] = useState(() => readPref("temps.humidity", "0") === "1");
  const [heat, setHeat] = useState(() => readPref("temps.heat", "1") === "1");
  // Outside starts hidden: the rooms are what this chart is for, and the weather is a click away in the legend.
  const [hidden, setHidden] = useState(() => new Set(["outdoor"]));
  // The sensors behind an average are drawn too; whichever ones get hidden stay hidden on this device.
  const [hiddenParts, setHiddenParts] = useState(() => readSet("temps.parts.hidden"));
  const fold = useFold("climate.temps");
  const all = climateSeries(home);
  // Each line on the chart: a room (or its average), and under it any of its sensors picked in the legend.
  const lines = all.flatMap((item) => [
    ...item.parts.filter((part) => !hiddenParts.has(part.key)).map((part) => ({ ...part, name: `${part.name} · ${item.name}` })),
    ...(hidden.has(item.key) ? [] : [item.parts.length ? { ...item, name: `${item.name} · ${t("temps.average")}` } : item]),
  ]);
  const temperatureIds = useMemo(() => lines.map((item) => item.temperatureSource), [lines.map((item) => item.temperatureSource).join()]);
  const humidityIds = useMemo(
    () => (humidity ? lines.map((item) => item.humiditySource).filter(Boolean) : []),
    [humidity, lines.map((item) => item.humiditySource).join()],
  );
  // A folded chart asks Home Assistant for no history.
  const temperatures = useHistories(fold[0] ? temperatureIds : [], win.start, win.end);
  const humidities = useHistories(fold[0] ? humidityIds : [], win.start, win.end);
  const { heaters, tado } = heating;
  if (!all.length) return null;
  const flipHeat = () => {
    setHeat(!heat);
    writePref("temps.heat", heat ? "0" : "1");
  };
  const now = Date.now() / 1000;
  const current = win.start <= now && now < win.end;
  const first = heaters[0];
  const level = first ? levelAt(first.segments, now) : 0;
  const heatValue = current ? (level ? t(strengthName(level)) : t("heat.resting")) : t("heat.hours", { h: num(heatingHours(first?.segments), 1) });

  const flip = (key) =>
    setHidden((existing) => {
      const next = new Set(existing);
      if (next.has(key)) next.delete(key);
      else if (lines.length > 1) next.add(key);
      return next;
    });
  const flipPart = (key) =>
    setHiddenParts((existing) => {
      const next = new Set(existing);
      if (next.has(key)) next.delete(key);
      else if (lines.length > 1) next.add(key);
      writePref("temps.parts.hidden", JSON.stringify([...next]));
      return next;
    });
  const flipHumidity = () => {
    setHumidity(!humidity);
    writePref("temps.humidity", humidity ? "0" : "1");
  };
  const damp = lines.filter((item) => item.humiditySource);

  return html`<section>
    <${SectionHead} title=${t("temps.title")} fold=${fold}>
      <div class="filters">
        <button type="button" class="chip-toggle" aria-pressed=${String(humidity)} onClick=${flipHumidity}>
          <${Icon} name="drop" /><span>${t("temps.humidity")}</span>
        </button>
        <${WindowPicker} win=${win} />
      </div>
    <//>
    ${fold[0] &&
    html`<div class="card temps">
      <div class="legend" role="group" aria-label=${t("temps.legend")}>
        ${all.map((item) => {
          const range = item.key === "outdoor" ? null : rangeOf(temperatures[item.temperatureSource], win.start, win.end);
          const button = html`<button
            type="button"
            class=${`legend-item${item.dashed ? " dashed" : ""}${range ? " ranged" : ""}`}
            aria-pressed=${String(!hidden.has(item.key))}
            title=${t("temps.toggle", { name: item.name })}
            onClick=${() => flip(item.key)}
          >
            <i style=${`--c:${item.color}`}></i>
            <span class="legend-name">${item.name}</span>
            <span class="legend-value">${current ? degrees(item.temperature) : ""}</span>
            ${(item.parts.length || (humidity && current)) &&
            html`<span class="legend-sub">
              ${[item.parts.length ? t("temps.average") : "", humidity && current ? (item.humidity != null ? `${num(item.humidity)} %` : "–") : ""]
                .filter(Boolean)
                .join(" · ")}
            </span>`}
            ${range &&
            html`<span class="legend-range" title=${t("temps.range_of", { name: item.name })}>
              <span>↓ ${degrees(range.low, 1)}</span><span>↑ ${degrees(range.high, 1)}</span>
            </span>`}
          </button>`;
          if (!item.parts.length) return button;
          return html`<div class="legend-group" style=${`--c:${item.color}`}>
            ${button}
            <div class="legend-parts" role="group" aria-label=${t("temps.parts", { name: item.name })}>
              ${item.parts.map(
                (part) => html`<button
                  type="button"
                  class="legend-part"
                  aria-pressed=${String(!hiddenParts.has(part.key))}
                  title=${t("temps.toggle", { name: part.name })}
                  onClick=${() => flipPart(part.key)}
                >
                  <${DashSample} dash=${part.dash} />
                  <span class="legend-part-name">${part.name}</span>
                  <b>${current ? degrees(part.temperature) : ""}</b>
                  ${humidity && current && html`<small>${part.humidity != null ? `${num(part.humidity)} %` : "–"}</small>`}
                </button>`,
              )}
            </div>
          </div>`;
        })}
        ${first &&
        html`<button
          type="button"
          class="legend-item heat"
          aria-pressed=${String(heat)}
          title=${t(noteKey(first.method))}
          onClick=${flipHeat}
        >
          <i></i>
          <span class="legend-name">${t("heat.band")}</span>
          <span class="legend-value">${heatValue}</span>
        </button>`}
      </div>
      <${SunStrip} start=${win.start} end=${win.end} colors=${new Map(all.flatMap((item) => item.key.split("+").map((id) => [id, item.color])))} />
      <${TimeChart}
        label=${t("temps.title")}
        start=${win.start}
        end=${win.end}
        height=${240}
        bands=${heat ? heatBands(heaters) : []}
        target=${comfortTarget()}
        series=${lines.map((item) => ({ ...item, points: temperatures[item.temperatureSource], live: item.temperature }))}
      />
      ${first && html`<${HeatNote} method=${first.method} tado=${tado} onLinked=${onLinked} />`}
      ${humidity &&
      html`<div class="chart-title">${t("temps.humidity")}</div>
        ${damp.length
          ? html`<${TimeChart}
              label=${t("temps.humidity")}
              start=${win.start}
              end=${win.end}
              height=${160}
              unit="%"
              digits=${0}
              series=${damp.map((item) => ({ ...item, points: humidities[item.humiditySource], live: item.humidity }))}
            />`
          : html`<div class="empty">${t("temps.no_humidity")}</div>`}`}
    </div>`}
  </section>`;
}

/** One unit: off or unreachable ones start folded, and each keeps how it was last left on this device. */
function Unit({ climate, room, color, win, heating, onLinked }) {
  const fold = useFold(`climate.unit.${climate.id}`, !["off", "down"].includes(climateTone(climate.state)));
  const bands = heatBands(heating.heaters, climate.id);
  const reading = climateReading(climate.state, room);
  const subtitle = [climate.areaName || room.name, reading].filter(Boolean).join(" · ");
  return html`<${Thermostat} item=${climate} title=${climate.name} subtitle=${subtitle} fold=${fold}>
    ${room.temperatureSource &&
    html`<${LineChart} id=${room.temperatureSource} title=${win.label} color=${color} live=${room.temperature} bands=${bands} start=${win.start} end=${win.end} />`}
    ${bands.length > 0 && html`<${HeatNote} method=${bands[0].method} tado=${heating.tado} onLinked=${onLinked} />`}
  <//>`;
}

function Units({ home, win, heating, onLinked }) {
  const fold = useFold("climate.devices");
  const cards = home.rooms.flatMap((room) => room.climates.map((climate) => ({ climate, room })));
  if (cards.length === 0) return html`<div class="card empty">${t("climate.none")}</div>`;
  const colors = Object.fromEntries(climateSeries(home).map((item) => [item.key, item.color]));
  return html`<section>
    <${SectionHead} title=${t("climate.devices")} count=${t("climate.running", { on: home.climatesActive.length, total: cards.length })} fold=${fold} />
    ${fold[0] &&
    html`<div class="climate-grid">
      ${cards.map(
        ({ climate, room }) =>
          html`<${Unit} key=${climate.id} climate=${climate} room=${room} color=${colors[room.id || "other"]} win=${win} heating=${heating} onLinked=${onLinked} />`,
      )}
    </div>`}
  </section>`;
}

/** The temperatures chart on its own, with its own day or week: under a party guest's map (guest.js). */
export function TemperatureCharts({ home }) {
  const win = useWindow();
  const heating = useHeating(win.start, win.end, true);
  return html`<${Temperatures} home=${home} win=${win} heating=${heating} onLinked=${() => {}} />`;
}

export function ClimateView({ home, onOpenRoom }) {
  const win = useWindow();
  const [version, setVersion] = useState(0);
  const heating = useHeating(win.start, win.end, true, version);
  const onLinked = () => setVersion((value) => value + 1);
  return html`
    ${store.floorplan?.plan && html`<${HouseView} home=${home} onOpenRoom=${onOpenRoom} compact />`}
    <${Temperatures} home=${home} win=${win} heating=${heating} onLinked=${onLinked} />
    <${Units} home=${home} win=${win} heating=${heating} onLinked=${onLinked} />
    <${ClimatePlan} />
  `;
}
