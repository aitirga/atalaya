import { useAutosave } from "./autosave.js";
import { html, useState } from "../../vendor/preact-htm.js";
import { Field, fmt } from "./common.js";
import { MAX_WEEKLY_LOSS, model } from "./model.js";

export function Settings({ row, energy, api, editor, days, day }) {
  const [values, set] = useState({ pace: 0, ...row });
  const field = (k, label, options = {}) =>
    html`<${Field} label=${label} value=${values[k]} onChange=${(v) => set({ ...values, [k]: v })} ...${options}/>`;
  const toggle = (k, label) => html`<label class="nu-check"><input type="checkbox" checked=${!!values[k]}
    onChange=${(e) => set({ ...values, [k]: e.target.checked })}/>${label}</label>`;
  const s = model(days, day, values, energy);
  const ready = (!energy || !values.adaptive || (values.adult && values.base)) &&
    [1, 2].every((n) => !!values["mirror" + n + "W"] === !!values["mirror" + n + "H"]);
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
    <h3>Fotos de comida</h3>
    ${field("plate", "Diámetro del plato habitual · cm", { min: 5, max: 80, placeholder: "Opcional" })}
    <div class="nu-fields">${field("plate2", "Segundo plato · cm", { min: 5, max: 80, placeholder: "Opcional" })}
    ${field("plate3", "Tercer plato · cm", { min: 5, max: 80, placeholder: "Opcional" })}</div>
    <small>Mide el borde exterior. Podrás usar esta medida con un toque cuando sea el mismo plato.</small>
    <h3>Escenarios de foto</h3>
    ${field("torsoCm", "Hombro a cadera · cm", { min: 25, max: 85, placeholder: "Estimar con el escáner" })}
    <small>Para afinar la escala, mide en línea recta desde el centro del hombro hasta la articulación de la cadera, en el mismo lado. Para corregir la perspectiva, mide el interior del marco.</small>
    ${[1, 2].map((i) => html`<div class="nu-fields">${field("mirror" + i + "W", "Espejo " + i + " · ancho (cm)")}${field("mirror" + i + "H", "Alto (cm)")}</div>`)}
    ${auto.status}
  </div>`;
}
