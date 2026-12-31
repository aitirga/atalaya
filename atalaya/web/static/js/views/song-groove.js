// «Ritmo»: the same few choices in Ensayo and En directo, for the whole song at once. It leaves the bar and the
// words in use, so what is chosen is heard while playing. What is finer is in Ajustes, or in the mixer when live.
import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import {
  ENERGIES, GROUPS, energyOf, groupOf, rhythmName, songStyle, startsBefore, withEnergy, withGroup, withPickup, withStyle,
} from "../songs-groove.js";
import { FAMILIES, METERS, STYLES } from "../songs-styles.js";
import { MixerTempo } from "./song-arranger.js";
import { Drawer } from "./song-drawer.js";

const familyOf = (style) => FAMILIES.find((one) => one.value === style?.family)?.value ?? FAMILIES[0].value;

export function Groove({ plan, band, song, leads = false, locked, apply, history, more, close, temporary = false }) {
  const style = songStyle(plan), group = groupOf(plan), name = rhythmName(plan);
  const [family, choose] = useState(() => familyOf(style));
  const pickup = plan.pickup || 0;
  const cells = METERS[plan.meter].cells;
  return html`<${Drawer} class="sa-groove" title="Ritmo" subtitle=${`${name} · ${plan.meter}`} close=${close} actions=${history}>
    <${MixerTempo} bpm=${plan.bpm} current=${band.cursor?.bpm} locked=${locked} patch=${({ bpm }) => apply({ ...plan, bpm }, "tempo")} />
    <p class="sg-note sa-leads" role="status">${locked ? "El tempo sube en cada vuelta. Pulsa Parar para cambiarlo."
      : leads ? "Manda el piano: la banda va a tu paso." : "Manda la banda, a tempo fijo."}</p>
    <${Pills} label="Tipo de música" options=${FAMILIES} value=${family} onChange=${choose} />
    <div class="sa-cards" role="group" aria-label="Ritmo de toda la canción">
      ${STYLES.filter((one) => one.family === family).map((one) => html`<button type="button" key=${one.id}
        aria-pressed=${String(one === style)} disabled=${locked} onClick=${() => apply(withStyle(plan, one))}>
        <b>${one.name}</b><small data-changes=${one.meter === plan.meter ? null : ""}>${one.meter === plan.meter ? `${one.bpm} BPM` : `Pasa a ${one.meter}`}</small></button>`)}
    </div>
    <div class="sa-choice"><span>Suena</span>
      <${Pills} label="Instrumentos" options=${GROUPS} value=${group} onChange=${(next) => apply(withGroup(plan, next), "group")} /></div>
    ${name !== "Propio" && html`<div class="sa-choice"><span>Fuerza</span>
      <${Pills} label="Intensidad" options=${ENERGIES} value=${energyOf(plan)} onChange=${(next) => apply(withEnergy(plan, next), "energy")} /></div>`}
    ${!temporary && (pickup > 0 || startsBefore(song)) && html`<div class="sa-choice" role="group" aria-label="Anacrusa">
      <span>Anacrusa<small>Antes del primer compás</small></span>
      <button type="button" class="btn small" aria-label="Una corchea menos de anacrusa" disabled=${!pickup} onClick=${() => apply(withPickup(plan, pickup - 1), "pickup")}>−</button>
      <output>${pickup ? `${pickup} ${pickup === 1 ? "corchea" : "corcheas"}` : "Sin ella"}</output>
      <button type="button" class="btn small" aria-label="Una corchea más de anacrusa" disabled=${pickup >= cells - 1} onClick=${() => apply(withPickup(plan, pickup + 1), "pickup")}>+</button></div>`}
    ${temporary && html`<p class="sg-note">Solo para hoy: el ensayo guardado no cambia.</p>`}
    <button type="button" class="btn small sa-more" onClick=${more}><${Icon} name="settings" />Más ajustes</button>
  <//>`;
}
