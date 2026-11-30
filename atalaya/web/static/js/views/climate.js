// Every climate device, with the last day of the room's temperature.

import { html } from "../../vendor/preact-htm.js";
import { LineChart } from "../charts.js";
import { t } from "../i18n.js";
import { SectionHead, Thermostat, climateReading } from "../ui.js";

export function ClimateView({ home }) {
  const cards = home.rooms.flatMap((room) => room.climates.map((climate) => ({ climate, room })));
  if (!cards.length) return html`<div class="card empty">${t("climate.none")}</div>`;
  return html`<section>
    <${SectionHead} title=${t("tab.climate")} count=${t("climate.running", { on: home.climatesActive.length, total: cards.length })} />
    <div class="climate-grid">
      ${cards.map(({ climate, room }) => {
        const reading = climateReading(climate.state, room);
        const subtitle = [room.name, reading].filter(Boolean).join(" · ");
        return html`<${Thermostat} key=${climate.id} item=${climate} title=${climate.name} subtitle=${subtitle}>
          ${room.temperatureSensor && html`<${LineChart} id=${room.temperatureSensor} title=${t("room.last24")} />`}
        <//>`;
      })}
    </div>
  </section>`;
}
