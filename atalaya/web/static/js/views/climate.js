// Every climate device, with the last day of the room's temperature.

import { html } from "../../vendor/preact-htm.js";
import { LineChart } from "../charts.js";
import { degrees, num, t } from "../i18n.js";
import { FanMode, HvacModes, SectionHead, TargetStepper, hvacTag } from "../ui.js";

export function ClimateView({ home }) {
  const cards = home.rooms.flatMap((room) => room.climates.map((climate) => ({ climate, room })));
  if (!cards.length) return html`<div class="card empty">${t("climate.none")}</div>`;
  return html`<section>
    <${SectionHead} title=${t("tab.climate")} count=${`${home.climatesActive.length} / ${cards.length}`} />
    <div class="climate-grid">
      ${cards.map(({ climate, room }) => {
        const attributes = climate.state.a;
        const humidity = attributes.current_humidity ?? room.humidity;
        return html`<article class="card climate-card" key=${climate.id}>
          <div class="climate-top">
            <div>
              <h3>${climate.name}</h3>
              <div class="muted">${room.name || t("room.other")}</div>
              <div style="margin-top:6px">${hvacTag(climate.state)}</div>
            </div>
            <div class="now">
              <div class="big">${degrees(attributes.current_temperature ?? room.temperature)}</div>
              <div class="muted">${humidity != null ? `${num(humidity)} % ${t("climate.humidity")}` : " "}</div>
            </div>
          </div>
          <${HvacModes} item=${climate} />
          <div class="climate-controls">
            <${FanMode} item=${climate} />
            <span class="grow"></span>
            <span class="muted">${t("climate.target")}</span>
            <${TargetStepper} item=${climate} />
          </div>
          ${room.temperatureSensor && html`<${LineChart} id=${room.temperatureSensor} title=${t("room.last24")} />`}
        </article>`;
      })}
    </div>
  </section>`;
}
