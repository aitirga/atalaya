// The overview: what is on, how warm it is, and every room at a glance.

import { html, useEffect } from "../../vendor/preact-htm.js";
import { Sparkline } from "../charts.js";
import { Icon, conditionIcon } from "../icons.js";
import { degrees, num, stateLabel, t, weekday } from "../i18n.js";
import { isDown, isOn, lightColor, shortName } from "../model.js";
import { call } from "../store.js";
import {
  ClimateControl,
  CoverButtons,
  CoverControl,
  Kpi,
  LightControl,
  RunButton,
  SectionHead,
  SwitchControl,
  TargetStepper,
  Toggle,
  coverValue,
  hvacTag,
} from "../ui.js";

const LOW_BATTERY = 20;

export function attention(home) {
  return [
    ...home.offline.map((item) => ({ icon: "alert", text: t("attention.unavailable", { name: item.name }) })),
    ...home.batteries
      .filter((battery) => battery.level < LOW_BATTERY)
      .map((battery) => ({ icon: "battery", text: t("attention.battery", { name: battery.name, pct: num(battery.level) }) })),
    ...home.updates.map((update) => ({
      icon: "up",
      text: t("attention.update", { name: update.state.a.title || update.name, version: update.state.a.latest_version || "" }),
    })),
  ];
}

function Summary({ home }) {
  const atHome = home.people.filter((person) => person.state.s === "home");
  const weather = home.weather;
  return html`<div class="kpis">
    <${Kpi} label=${t("kpi.lights")} value=${home.lightsOn.length} sub=${t("kpi.lights.sub", { total: home.lights.length })} />
    ${home.indoorAverage != null &&
    html`<${Kpi} label=${t("kpi.indoor")} value=${degrees(home.indoorAverage)} sub=${t("kpi.indoor.sub", { n: home.indoorCount })} />`}
    ${weather &&
    html`<${Kpi} label=${t("kpi.outdoor")} value=${degrees(weather.a.temperature)} sub=${t(`weather.${weather.s}`)} />`}
    ${home.climates.length > 0 &&
    html`<${Kpi} label=${t("kpi.climate")} value=${home.climatesActive.length} sub=${t("kpi.climate.sub", { total: home.climates.length })} />`}
    ${home.coverAverage != null &&
    html`<${Kpi} label=${t("kpi.covers")} value=${num(home.coverAverage)} unit="%" sub=${t("kpi.covers.sub")} />`}
    ${home.people.length > 0 &&
    html`<${Kpi}
      label=${t("kpi.people")}
      value=${html`${atHome.length}<small> / ${home.people.length}</small>`}
      sub=${atHome.map((person) => person.name).join(", ") || t("kpi.people.none")}
    />`}
  </div>`;
}

function Forecast({ weather }) {
  if (!weather?.daily?.length) return null;
  return html`<section>
    <${SectionHead} title=${t("home.forecast")} />
    <div class="card forecast">
      ${weather.daily.map(
        (day) => html`<div class="day">
          <span class="dname">${weekday(day.datetime)}</span>
          <${Icon} name=${conditionIcon(day.condition)} />
          <span><span class="hi">${degrees(day.high, 0)}</span><span class="lo">${degrees(day.low, 0)}</span></span>
          <span class="cond">${t(`weather.${day.condition}`)}</span>
        </div>`,
      )}
    </div>
  </section>`;
}

function setLights(lights, on) {
  return call("light", on ? "turn_on" : "turn_off", lights.map((light) => light.id));
}

function RoomCard({ room, onOpen }) {
  const name = room.name || t("room.other");
  const lightsOn = room.lights.filter((light) => isOn(light.state));
  const usable = room.lights.filter((light) => !isDown(light.state));
  return html`<article class="card room">
    <button type="button" class="room-head" aria-label=${t("room.details", { name })} onClick=${onOpen}>
      <h3>${name}</h3>
      ${room.temperature != null &&
      html`<span class="reading">
        ${degrees(room.temperature)}${room.humidity != null && html`<small>${num(room.humidity)} %</small>`}
      </span>`}
      <${Icon} name="chevron" />
    </button>
    ${room.temperatureSensor && html`<div class="room-spark"><${Sparkline} id=${room.temperatureSensor} label=${t("room.last24")} /></div>`}
    ${room.lights.length > 0 &&
    html`<div class="room-row">
        <span class="rlabel">
          <${Icon} name="bulb" />
          <span>${t("room.lights")} · ${t("room.lights.count", { on: lightsOn.length, total: room.lights.length })}</span>
        </span>
        <${Toggle}
          lit
          on=${lightsOn.length > 0}
          label=${`${name}: ${t("room.lights")}`}
          disabled=${usable.length === 0}
          onChange=${(next) => setLights(usable, next)}
        />
      </div>
      <div class="chips">
        ${room.lights.map((light) => {
          const down = isDown(light.state);
          const color = lightColor(light.state);
          return html`<button
            type="button"
            class=${`chip${isOn(light.state) ? " on" : ""}${down ? " off-line" : ""}`}
            aria-pressed=${String(isOn(light.state))}
            disabled=${down}
            title=${down ? stateLabel(light.state.s) : light.name}
            onClick=${() => call("light", "toggle", light.id)}
          >
            <span class="swatch" style=${color ? `background:${color}` : ""}></span>
            <span class="name">${shortName(light.name, room.name)}</span>
          </button>`;
        })}
      </div>`}
    ${room.climates.map(
      (climate) => html`<div class="room-row">
        <span class="rlabel"><${Icon} name="thermo" /><span>${shortName(climate.name, room.name)}</span></span>
        ${hvacTag(climate.state)}
        <${TargetStepper} item=${climate} />
      </div>`,
    )}
    ${room.covers.map(
      (cover) => html`<div class="room-row">
        <span class="rlabel"><${Icon} name="blinds" /><span>${shortName(cover.name, room.name)}</span></span>
        <span class="rvalue">${coverValue(cover.state)}</span>
        <${CoverButtons} item=${cover} />
      </div>`,
    )}
  </article>`;
}

/** Everything in one room. Floats over the page instead of pushing it around. */
export function RoomPanel({ room, onClose }) {
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [onClose]);

  const name = room.name || t("room.other");
  const usable = room.lights.filter((light) => !isDown(light.state));
  const anyOn = room.lights.some((light) => isOn(light.state));
  const group = (title, items, Control, extra) =>
    items.length > 0 &&
    html`<div class="group-title"><span>${title}</span><span class="grow"></span>${extra}</div>
      ${items.map((item) => html`<${Control} key=${item.id} item=${item} roomName=${room.name} />`)}`;

  return html`<div class="scrim" onClick=${onClose}></div>
    <aside class="panel" role="dialog" aria-label=${name}>
      <header class="panel-head">
        <h2>${name}</h2>
        ${room.temperature != null &&
        html`<span class="muted">${degrees(room.temperature)}${room.humidity != null ? ` · ${num(room.humidity)} %` : ""}</span>`}
        <button type="button" class="iconbtn" aria-label=${t("close")} title=${t("close")} onClick=${onClose}><${Icon} name="x" /></button>
      </header>
      <div class="panel-body">
        ${group(
          t("room.lights"),
          room.lights,
          LightControl,
          html`<${Toggle} lit on=${anyOn} label=${`${name}: ${t("room.lights")}`} disabled=${usable.length === 0} onChange=${(next) => setLights(usable, next)} />`,
        )}
        ${group(t("room.climate"), room.climates, ClimateControl)} ${group(t("room.covers"), room.covers, CoverControl)}
        ${group(t("room.switches"), room.switches, SwitchControl)}
        ${room.sensors.length > 0 &&
        html`<div class="group-title">${t("room.sensors")}</div>
          ${room.sensors.map(
            (sensor) => html`<div class="kv">
              <span>${shortName(sensor.name, room.name)}</span>
              <span>${isDown(sensor.state) ? stateLabel(sensor.state.s) : `${num(sensor.state.s, 1)} ${sensor.state.a.unit_of_measurement || ""}`}</span>
            </div>`,
          )}`}
      </div>
    </aside>`;
}

export function HomeView({ home, onOpenRoom }) {
  const issues = attention(home);
  const shown = issues.slice(0, 5);
  return html`
    <${Summary} home=${home} />
    ${issues.length > 0 &&
    html`<section>
      <${SectionHead} title=${t("home.attention")} count=${issues.length}>
        ${issues.length > shown.length && html`<a href="#/system">+${issues.length - shown.length}</a>`}
      <//>
      <div class="card list">
        ${shown.map((issue) => html`<div class="item"><${Icon} name=${issue.icon} style="color:var(--warn)" /><span class="grow">${issue.text}</span></div>`)}
      </div>
    </section>`}
    <section>
      <${SectionHead} title=${t("home.quick")} />
      <div class="actions">
        ${home.runnables.map(
          (item) => html`<${RunButton} key=${item.id} label=${item.name} onRun=${() => call(item.id.split(".")[0], "turn_on", item.id)} />`,
        )}
        <${RunButton} icon="power" label=${t("home.all_off")} disabled=${home.lightsOn.length === 0} onRun=${() => setLights(home.lightsOn, false)} />
      </div>
    </section>
    <section>
      <${SectionHead} title=${t("home.rooms")} count=${home.rooms.length} />
      ${home.rooms.length === 0
        ? html`<div class="card empty">${t("home.no_rooms")}</div>`
        : html`<div class="rooms">
            ${home.rooms.map((room) => html`<${RoomCard} key=${room.id || "other"} room=${room} onOpen=${() => onOpenRoom(room.id || "other")} />`)}
          </div>`}
    </section>
    <${Forecast} weather=${home.forecast} />
  `;
}
