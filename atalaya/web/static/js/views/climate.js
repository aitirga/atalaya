// Every room's temperature in one chart (humidity on demand), then each climate device.

import { html, useMemo, useState } from "../../vendor/preact-htm.js";
import { LineChart, TimeChart, useHistories } from "../charts.js";
import { Icon } from "../icons.js";
import { degrees, num, t } from "../i18n.js";
import { isDown } from "../model.js";
import { SectionHead, Thermostat, climateReading, climateTone, useFold } from "../ui.js";
import { ClimatePlan } from "./climate-plan.js";

// Rooms keep their colour whatever is shown or hidden: the colour follows the room, never its rank.
const SERIES = 8;
const colorOf = (index) => `var(--series-${(index % SERIES) + 1})`;
const OUTDOOR_COLOR = "var(--text-3)";
const RANGES = [
  [24, "temps.day"],
  [168, "temps.week"],
];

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
      }
    : null;
  return outdoor ? [...rooms, outdoor] : rooms;
}

function Temperatures({ home }) {
  const [hours, setHours] = useState(() => Number(readPref("temps.hours", 24)) || 24);
  const [humidity, setHumidity] = useState(() => readPref("temps.humidity", "0") === "1");
  const [hidden, setHidden] = useState(() => new Set());
  const fold = useFold("climate.temps");
  const all = climateSeries(home);
  const temperatureIds = useMemo(() => all.map((item) => item.temperatureSource), [all.map((item) => item.temperatureSource).join()]);
  const humidityIds = useMemo(
    () => (humidity ? all.map((item) => item.humiditySource).filter(Boolean) : []),
    [humidity, all.map((item) => item.humiditySource).join()],
  );
  // A folded chart asks Home Assistant for no history.
  const temperatures = useHistories(fold[0] ? temperatureIds : [], hours);
  const humidities = useHistories(fold[0] ? humidityIds : [], hours);
  if (!all.length) return null;

  const visible = all.filter((item) => !hidden.has(item.key));
  const flip = (key) =>
    setHidden((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else if (all.length - next.size > 1) next.add(key);
      return next;
    });
  const pickHours = (value) => {
    setHours(value);
    writePref("temps.hours", value);
  };
  const flipHumidity = () => {
    setHumidity(!humidity);
    writePref("temps.humidity", humidity ? "0" : "1");
  };
  const damp = visible.filter((item) => item.humiditySource);

  return html`<section>
    <${SectionHead} title=${t("temps.title")} fold=${fold}>
      <div class="filters">
        <button type="button" class="chip-toggle" aria-pressed=${String(humidity)} onClick=${flipHumidity}>
          <${Icon} name="drop" /><span>${t("temps.humidity")}</span>
        </button>
        <span class="seg" role="group" aria-label=${t("temps.range")}>
          ${RANGES.map(
            ([value, label]) => html`<button type="button" aria-pressed=${String(hours === value)} onClick=${() => pickHours(value)}>${t(label)}</button>`,
          )}
        </span>
      </div>
    <//>
    ${fold[0] &&
    html`<div class="card temps">
      <div class="legend" role="group" aria-label=${t("temps.legend")}>
        ${all.map(
          (item) => html`<button
            type="button"
            class=${`legend-item${item.dashed ? " dashed" : ""}`}
            aria-pressed=${String(!hidden.has(item.key))}
            title=${t("temps.toggle", { name: item.name })}
            onClick=${() => flip(item.key)}
          >
            <i style=${`--c:${item.color}`}></i>
            <span class="legend-name">${item.name}</span>
            <span class="legend-value">${degrees(item.temperature)}</span>
            ${humidity && html`<span class="legend-sub">${item.humidity != null ? `${num(item.humidity)} %` : "–"}</span>`}
          </button>`,
        )}
      </div>
      <${TimeChart}
        label=${t("temps.title")}
        hours=${hours}
        height=${240}
        series=${visible.map((item) => ({ ...item, points: temperatures[item.temperatureSource], live: item.temperature }))}
      />
      ${humidity &&
      html`<div class="chart-title">${t("temps.humidity")}</div>
        ${damp.length
          ? html`<${TimeChart}
              label=${t("temps.humidity")}
              hours=${hours}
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
function Unit({ climate, room, color }) {
  const fold = useFold(`climate.unit.${climate.id}`, !["off", "down"].includes(climateTone(climate.state)));
  const reading = climateReading(climate.state, room);
  const subtitle = [climate.areaName || room.name, reading].filter(Boolean).join(" · ");
  return html`<${Thermostat} item=${climate} title=${climate.name} subtitle=${subtitle} fold=${fold}>
    ${room.temperatureSource && html`<${LineChart} id=${room.temperatureSource} title=${t("room.last24")} color=${color} live=${room.temperature} />`}
  <//>`;
}

function Units({ home }) {
  const fold = useFold("climate.devices");
  const cards = home.rooms.flatMap((room) => room.climates.map((climate) => ({ climate, room })));
  if (cards.length === 0) return html`<div class="card empty">${t("climate.none")}</div>`;
  const colors = Object.fromEntries(climateSeries(home).map((item) => [item.key, item.color]));
  return html`<section>
    <${SectionHead} title=${t("climate.devices")} count=${t("climate.running", { on: home.climatesActive.length, total: cards.length })} fold=${fold} />
    ${fold[0] &&
    html`<div class="climate-grid">
      ${cards.map(({ climate, room }) => html`<${Unit} key=${climate.id} climate=${climate} room=${room} color=${colors[room.id || "other"]} />`)}
    </div>`}
  </section>`;
}

export function ClimateView({ home }) {
  return html`
    <${Temperatures} home=${home} />
    <${Units} home=${home} />
    <${ClimatePlan} />
  `;
}
