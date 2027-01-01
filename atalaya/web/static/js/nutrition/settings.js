import { PlacePicker } from "./references.js";
import { useAutosave } from "./autosave.js";
import { html, useState } from "../../vendor/preact-htm.js";
import { Field, fmt } from "./common.js";
import { Pills } from "../pills.js";
import { MAX_WEEKLY_LOSS, model, validGuidance } from "./model.js";

function PaceSummary({ stats: s }) {
  if (!s.desiredPace) return null;
  const reasons = {
    profile: "Revisa la altura y el peso objetivo para activar el déficit.",
    weight: "Falta un pesaje de los últimos siete días. El déficit queda en pausa.",
    target: "El último peso o la tendencia ya alcanzó el objetivo. El déficit queda en pausa.",
    remaining: "El ajuste se reduce para no superar el peso que falta por perder.",
    guidance: "Completa los dos límites de la pauta para aplicar el cálculo.",
    limit: "Se ha alcanzado el déficit máximo de la pauta.",
    floor: "La meta diaria no puede bajar de " + fmt(s.floor) + " kcal.",
    percent: "El déficit se limita al 18 % del mantenimiento corregido (" + fmt(s.total) + " kcal).",
  };
  return html`<div aria-live="polite">
    <strong>Objetivo semanal · ${fmt(s.desiredPace, 2)} kg</strong>
    ${s.relaxed && html`<small>Objetivo reducido a 1 kg/semana tras cumplir dos semanas consecutivas. No subirá por una semana sin cumplir.</small>`}
    ${s.review && html`<div>${s.review.loss == null ? "Sin dos semanas comparables" : "Última semana · " + (s.review.loss >= 0 ? "bajada de " : "subida de ") + fmt(Math.abs(s.review.loss), 2) + " kg"}
      · Próxima revisión ${s.review.next.split("-").reverse().join("/")}</div>`}
    <div>Equivalente del déficit de hoy · ≈ ${fmt(s.appliedPace, 2)} kg/semana</div>
    ${s.paceReason && html`<small>${reasons[s.paceReason]}</small>`}
    ${s.fit.slope != null && html`<div>Tendencia registrada · ${fmt(7 * s.fit.slope, 2)} kg/semana</div>`}
  </div>`;
}

export function Settings({ hiddenWeight, data, row, energy, api, editor, days, day }) {
  const [values, set] = useState({ pace: 0, autoBase: row.base == null, ...row });
  const [place, locate] = useState(data.place === "alegia" ? "alegia" : "home");
  const home = place === "home";
  const refs = home ? values : values.alegia || {};
  const reference = (key,label,min,max) => html`<${Field} label=${label} value=${refs[key]} min=${min} max=${max} placeholder="Opcional"
    onChange=${(value)=>set(home ? {...values,[key]:value} : {...values,alegia:{...refs,[key]:value}})}/>`;
  const field = (k, label, options = {}) =>
    html`<${Field} label=${label} value=${values[k]} onChange=${(v) => set({ ...values, [k]: v })} ...${options}/>`;
  const toggle = (k, label) => html`<label class="nu-check"><input type="checkbox" checked=${!!values[k]}
    onChange=${(e) => set({ ...values, [k]: e.target.checked })}/>${label}</label>`;
  const s = model(days, day, { height: null, ...values }, energy, data.body);
  const complete = [values,values.alegia || {}].every((p)=>[1,2].every((n)=>
    (p["mirror"+n+"W"] == null) === (p["mirror"+n+"H"] == null)));
  const validPace = values.pace == null || (values.pace >= 0 && values.pace <= MAX_WEEKLY_LOSS);
  const completePlan = !values.adaptive || !values.guided || validGuidance(values);
  const validProfile = !values.adaptive || !values.pace || (values.height && values.target && values.target >= 18.5 * (values.height / 100) ** 2);
  const validBasal = !values.adaptive || !values.autoBase || values.basal == null ||
    (values.basal >= 1000 && values.basal <= 6500);
  const validBorn = values.born == null || (Number.isInteger(values.born) && values.born >= 1900 && values.born <= 2020);
  // The server's estimate (evolution.py) answers for the automatic maintenance.
  const body = values.autoBase && data.body?.upkeep?.[day];
  const ready = validBorn && validBasal && validProfile && completePlan && validPace && (!energy || !values.adaptive || (values.adult && (values.autoBase || values.base))) && complete;
  const auto = useAutosave({ api, editor, id: row.id, draft: ready ? { ...values, kind: "config" } : null });
  return html`<div class="nu-stack">
    <div class="nu-fields">${field("height", "Altura · cm", { min: 100, max: 240 })}${field("target", "Peso objetivo · kg", { min: 30, max: 400 })}
      ${field("fastHours", "Ayuno · horas", { min: 1, max: 24, placeholder: "Opcional" })}
      ${field("minutes", "Deporte · min/semana", { min: 1, step: 1, placeholder: "Sin meta" })}
      ${!energy && field("meals", "Comidas al día", { min: 1, max: 30, step: 1 })}
      ${energy && !(values.adaptive && values.autoBase) && field("base", values.adaptive ? "Mantenimiento · kcal" : "Meta diaria · kcal", { min: 1200, max: 6500, placeholder: "Sin meta" })}</div>
    ${
      energy &&
      html`<div class="nu-inset nu-stack">
      ${toggle("adaptive", "Ajustar según peso y actividad")}
      ${values.adaptive && toggle("autoBase", "Aprender mi mantenimiento automáticamente")}
      ${values.adaptive && values.autoBase && html`<div class="nu-stack">
        ${field("basal", "Basal aproximado · kcal/día", { min: 1000, max: 6500, placeholder: "Opcional, sin actividad" })}
        ${!validBasal && html`<small role="alert">Indica entre 1.000 y 6.500 kcal o deja el campo vacío.</small>`}
        <small>Introduce tu estimación en reposo. Puedes cambiarla o borrarla. La actividad se añade aparte.</small>
        ${field("born", "Año de nacimiento", { min: 1900, max: 2020, placeholder: "Opcional" })}
        <div class="nu-field">Sexo para el cálculo
            <${Pills} wrap label="Sexo para el cálculo" value=${values.sex ?? ""} options=${[{ value: "", label: "Sin indicar" }, { value: "female", label: "Mujer" }, { value: "male", label: "Hombre" }]}
              onChange=${(v) => set({ ...values, sex: v || null })}/></div>
        <small>Con la edad y el sexo, las ecuaciones de gasto aciertan más. Sin ellos se usa la media de ambas y un margen más ancho.</small>
        ${!validBorn && html`<small role="alert">Revisa el año de nacimiento.</small>`}
        ${s.basal && html`<div class="nu-inset nu-stack">
          <strong>Reposo estimado · ${fmt(s.basal)} kcal/día</strong>
          ${body ? html`<small>Combina ecuaciones, reloj y tu cifra según lo que suele fallar cada una. Detalle en Deporte y peso › Tu metabolismo.</small>`
          : html`<small>Inicio ${fmt(values.basal)} · ${s.restDays ? "Apple Salud " + fmt(s.resting) + " kcal de mediana en " + s.restDays + " días" : "Esperando días completos de Apple Salud"}.</small>
          <small>Tu cifra inicial pesa como siete días. Se actualiza con el reposo de las últimas cuatro semanas. El peso y las comidas ajustan el mantenimiento total.</small>`}
        </div>`}
        <strong>${s.total ? "Mantenimiento estimado · " + fmt(s.total) + (s.margin ? " ± " + fmt(s.margin) : "") + " kcal/día" : "Calculando el mantenimiento"}</strong>
        ${body && s.total && html`<small>Se corrige cada día con tus pesajes y tus comidas, en las kcal que apuntas en el diario.</small>`}
        ${!body && !s.basal && html`<small>${s.appleBase ? "Apple Salud · reposo + actividad de " + s.watchDays + " días, suma de medianas de " + fmt(s.appleBase) + " kcal/día."
          : "Apple Salud · " + s.watchDays + " de 7 días necesarios con reposo y actividad en las últimas dos semanas."}</small>`}
        ${!body && s.observed != null && html`<small>Comidas y peso · ${fmt(s.observed)} kcal/día según la tendencia de ${s.span} días.</small>`}
        ${values.adult && !s.total && html`<small>Se guardará tu objetivo sin aplicar un déficit hasta tener datos de Apple o suficientes pesajes y comidas. Cierra el diario al terminar cada día.</small>`}
      </div>`}
      ${
        values.adaptive &&
        html`<small>Elige entre 0 (mantener peso) y ${fmt(MAX_WEEKLY_LOSS, 2)} kg/semana. La meta se recalcula con tus pesajes y los entrenamientos registrados.</small>
      ${field("pace", "Bajada deseada · kg/semana", { min: 0, max: MAX_WEEKLY_LOSS, step: 0.05, placeholder: "0" })}
      ${!validProfile && html`<small role="alert">Revisa la altura y el peso objetivo para guardar la bajada deseada.</small>`}
      ${!validPace && html`<small role="alert">Indica entre 0 y ${fmt(MAX_WEEKLY_LOSS, 2)} kg/semana para guardar.</small>`}
      ${values.pace > 1 && validPace && html`<small>Tras dos semanas seguidas cumpliendo el objetivo, el ritmo baja a 1 kg/semana. Se comparan las medianas de semanas completas con al menos tres días de pesaje en cada una.</small>`}
      ${toggle("adult", "Soy adulto y no estoy en embarazo ni lactancia")}
      ${toggle("guided", "Usar los límites de mi pauta profesional")}
      ${values.guided && html`<small>Introduce los dos límites acordados con tu profesional. Sustituyen los topes del 18 % y del 80 %. El ajuste nunca baja de 1.200 kcal/día.</small>
        ${field("intakeFloor", "Ingesta mínima · kcal/día", {min:1200, max:values.autoBase ? 6500 : values.base})}
        ${field("deficitLimit", "Déficit máximo · kcal/día", {min:0, max:values.autoBase ? 6500 : values.base})}
        ${!completePlan && html`<small role="alert">Revisa ambos límites de la pauta. El mínimo de ingesta debe ser de al menos 1.200 kcal.</small>`}`}
      <small>Solo orientativo. Si tienes necesidades clínicas o antecedentes de trastornos alimentarios, evita el ajuste automático.</small>
      ${
        !validPace || !completePlan ? null : s.total
          ? html`<strong>Meta del círculo · ${fmt(s.startingGoal)} kcal</strong>
        <small>Entrenamientos · ${fmt(s.credit)} kcal. Meta de ingesta con entrenamientos · ${fmt(s.goal)} kcal.</small>
        <div>${body ? "Ecuaciones y reloj" : "Base"} ${fmt(s.base)} · corrección ${fmt(s.learned)}</div>
        <small>Gasto sin actividad habitual · ${fmt(s.baseline)} kcal. Déficit aplicado · ${fmt(s.deficit)} kcal. Mínimo de ingesta · ${fmt(s.floor)} kcal.</small>
        ${!hiddenWeight && html`<${PaceSummary} stats=${s}/>`}
        <small>${
          body
            ? "La corrección gana peso con cada diario cerrado y cada pesaje. "
            : s.observed != null
            ? "Gasto total estimado por balance: " + fmt(s.observed) + " kcal/día."
            : "Calibración en curso. Al menos 28 días entre pesajes, 20 pesajes y 90 % de diarios completos."
        }
          ${s.weights} pesajes en ${s.span} días · ${s.closed} diarios cerrados en el intervalo.
          El déficit requiere peso reciente, altura y objetivo.</small>`
          : !values.adult ? html`<small>Confirma el uso para activar el cálculo.</small>` : values.autoBase
            ? html`<small>Balance · ${s.weights} pesajes en ${s.span} días y ${s.closed} diarios cerrados. Se requieren 20 pesajes, 28 días entre pesajes y el 90 % de diarios completos.</small>`
            : html`<small>Indica el mantenimiento o activa el cálculo automático.</small>`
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
