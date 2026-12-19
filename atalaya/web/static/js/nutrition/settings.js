import { PlacePicker } from "./references.js";
import { useAutosave } from "./autosave.js";
import { html, useState } from "../../vendor/preact-htm.js";
import { Field, fmt } from "./common.js";
import { MAX_WEEKLY_LOSS, model } from "./model.js";

export function Settings({ data, row, energy, api, editor, days, day }) {
  const [values, set] = useState({ pace: 0, ...row });
  const [place, locate] = useState(data.place === "alegia" ? "alegia" : "home");
  const home = place === "home";
  const refs = home ? values : values.alegia || {};
  const reference = (key,label,min,max) => html`<${Field} label=${label} value=${refs[key]} min=${min} max=${max} placeholder="Opcional"
    onChange=${(value)=>set(home ? {...values,[key]:value} : {...values,alegia:{...refs,[key]:value}})}/>`;
  const field = (k, label, options = {}) =>
    html`<${Field} label=${label} value=${values[k]} onChange=${(v) => set({ ...values, [k]: v })} ...${options}/>`;
  const toggle = (k, label) => html`<label class="nu-check"><input type="checkbox" checked=${!!values[k]}
    onChange=${(e) => set({ ...values, [k]: e.target.checked })}/>${label}</label>`;
  const s = model(days, day, values, energy);
  const complete = [values,values.alegia || {}].every((p)=>[1,2].every((n)=>
    (p["mirror"+n+"W"] == null) === (p["mirror"+n+"H"] == null)));
  const ready = (!energy || !values.adaptive || (values.adult && values.base)) && complete;
  const auto = useAutosave({ api, editor, id: row.id, draft: ready ? { ...values, kind: "config" } : null });
  return html`<div class="nu-stack">
    <div class="nu-fields">${field("height", "Altura · cm", { min: 100, max: 240 })}${field("target", "Peso objetivo · kg", { min: 30, max: 400 })}
      ${field("fastHours", "Ayuno · horas", { min: 1, max: 24, placeholder: "Opcional" })}
      ${field("minutes", "Deporte · min/semana", { min: 1, step: 1, placeholder: "Sin meta" })}
      ${!energy && field("meals", "Comidas al día", { min: 1, max: 30, step: 1 })}
      ${energy && field("base", values.adaptive ? "Mantenimiento · kcal" : "Meta diaria · kcal", { min: 1200, max: 6500, placeholder: "Sin meta" })}</div>
    ${
      energy &&
      html`<div class="nu-inset nu-stack">
      ${toggle("adaptive", "Ajustar según peso y actividad")}
      ${
        values.adaptive &&
        s.appleBase >= 1200 &&
        s.appleBase <= 6500 &&
        html`<button type="button" class="nu-link"
        onClick=${() => set({ ...values, base: s.appleBase })}>Usar mediana de reposo + actividad · ${fmt(s.appleBase)} kcal</button>`
      }
      ${values.adaptive && s.appleBase && html`<small>Comprueba que el reloj cubra días completos antes de usar su estimación.</small>`}
      ${
        values.adaptive &&
        html`<small>Introduce tu mantenimiento habitual, incluido tu ejercicio normal. Elige entre 0 (mantener peso) y 1 kg/semana.</small>
      ${field("pace", "Bajada deseada · kg/semana", { min: 0, max: MAX_WEEKLY_LOSS, step: 0.05, placeholder: "0" })}
      ${toggle("adult", "Soy adulto y no estoy en embarazo ni lactancia")}
      <small>Solo orientativo. Si tienes necesidades clínicas o antecedentes de trastornos alimentarios, evita el ajuste automático.</small>
      ${
        s.total
          ? html`<strong>Meta estimada · ${fmt(s.goal)} kcal</strong>
        <div>Base ${fmt(values.base)} · corrección ${fmt(s.learned)} · déficit ${fmt(s.deficit)} · extra ${fmt(s.credit)}</div>
        ${s.paceLimited && html`<small>El límite del 18 % del mantenimiento o el mínimo calórico reduce el ajuste a ≈ ${fmt(s.appliedPace, 2)} kg/semana.</small>`}
        <small>${
          s.observed != null
            ? "Gasto total estimado por balance: " + fmt(s.observed) + " kcal/día."
            : "Calibración en curso. Al menos 28 días entre pesajes, 20 pesajes y 90 % de diarios completos."
        }
          ${s.weights} pesajes en ${s.span} días · ${s.closed} diarios cerrados en el intervalo.
          El déficit requiere peso reciente, altura y objetivo.</small>`
          : html`<small>Indica mantenimiento y confirma el uso para activar el modelo.</small>`
      }`
      }
      </div>`
    }
    <div class="nu-inset nu-stack">
      <${PlacePicker} settings place=${place} change=${locate} detected=${data.place}/>
      <div key=${place} class="nu-stack">
        <h3>Vajilla · diámetro exterior</h3>
        ${reference("plate","Plato habitual · cm",5,80)}
        <div class="nu-fields">${reference("plate2","Segundo · cm",5,80)}${reference("plate3","Tercero · cm",5,80)}</div>
        <h3>Espejos · interior del marco</h3>
        ${[1,2].map((i)=>html`<div class="nu-fields">
          ${reference("mirror"+i+"W","Espejo "+i+" · ancho (cm)",15,500)}
          ${reference("mirror"+i+"H","Alto (cm)",20,500)}</div>`)}
      </div>
      ${!complete && html`<small role="alert">Completa ancho y alto de cada espejo en su casa para guardar.</small>`}
      <small>La cámara propone la casa según tu presencia en Home Assistant. Siempre puedes cambiarla antes de medir.</small>
    </div>
    <h3>Referencias personales</h3>
    ${field("torsoCm", "Hombro a cadera · cm", { min: 25, max: 85, placeholder: "Estimar con el escáner" })}
    <small>Mide en línea recta del centro del hombro a la articulación de la cadera del mismo lado.</small>
    ${field("handCm", "Muñeca a dedo corazón · cm", { min: 8, max: 35, placeholder: "Opcional" })}
    <small>Desde el centro del pliegue de la muñeca hasta la punta del dedo corazón. Sirve para contrastar el diámetro del plato.</small>
    ${auto.status}
  </div>`;
}
