import { html, useState } from "../../vendor/preact-htm.js";
import { Field, ico, fmt, dateLabel } from "./common.js";
import { model } from "./model.js";

export function Settings({ row, energy, save, days, day, busy }) {
  const [values, set] = useState({ pace: 0, ...row });
  const field = (k, label, options = {}) =>
    html`<${Field} label=${label} value=${values[k]} onChange=${(v) => set({ ...values, [k]: v })} ...${options}/>`;
  const toggle = (k, label) => html`<label class="nu-check"><input type="checkbox" checked=${!!values[k]}
    onChange=${(e) => set({ ...values, [k]: e.target.checked })}/>${label}</label>`;
  const s = model(days, day, values, energy);
  return html`<form class="nu-stack" onSubmit=${(e) => {
    e.preventDefault();
    save({ ...values, kind: "config" });
  }}>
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
        html`<small>Introduce tu mantenimiento habitual, incluido tu ejercicio normal. Usa 0 kg/semana para mantener peso.</small>
      ${field("pace", "Bajada deseada · kg/semana", { min: 0, max: 0.5, step: 0.05, placeholder: "0" })}
      ${toggle("adult", "Soy adulto y no estoy en embarazo ni lactancia")}
      <small>Solo orientativo. Si tienes necesidades clínicas o antecedentes de trastornos alimentarios, evita el ajuste automático.</small>
      ${
        s.total
          ? html`<strong>Meta estimada · ${fmt(s.goal)} kcal</strong>
        <div>Base ${fmt(values.base)} · corrección ${fmt(s.learned)} · déficit ${fmt(s.deficit)} · extra ${fmt(s.credit)}</div>
        ${s.floorApplied && html`<small>Se ha limitado el ajuste por debajo del objetivo.</small>`}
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
    <small>Mide el borde exterior. Podrás usar esta medida con un toque cuando sea el mismo plato.</small>
    <h3>Escenarios de foto</h3>
    <small>Opcional. Mide el interior del marco. Las esquinas corrigen la perspectiva y tu altura fija la escala del reflejo.</small>
    ${[1, 2].map((i) => html`<div class="nu-fields">${field("mirror" + i + "W", "Espejo " + i + " · ancho (cm)")}${field("mirror" + i + "H", "Alto (cm)")}</div>`)}
    <button class="nu-btn primary" disabled=${busy || !!(energy && values.adaptive && (!values.base || !values.adult))}>Guardar objetivos</button>
  </form>`;
}

function AppleReceipts({ data, refresh, busy }) {
  const feeds = [
    ["workouts", "Entrenamientos"],
    ["metrics", "Métricas"],
    ["active", "Energía activa"],
    ["resting", "En reposo"],
    ["weight", "Peso"],
  ];
  return html`<div class="nu-inset nu-stack">
    <div class="nu-line nu-space"><strong>Qué ha llegado</strong>
    <button class="nu-link" disabled=${busy} onClick=${refresh}>${ico("refresh")} Actualizar</button></div>
    ${feeds.map(([id, label]) => {
      const r = data.receipts?.[id];
      const stale = r && Date.now() - Date.parse(r.received) > 48 * 3600000;
      const time =
        r &&
        new Date(r.received).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      return html`<div class="nu-line nu-space"><span>${label}<br/>
        <small>${r ? (r.through ? "Hasta " + dateLabel(r.through) + " · " : "") + time : "Sin envío"}</small></span>
        <span class=${"nu-status " + (stale ? "near" : r ? "met" : "open")}>
        <em>${ico(!r ? "info" : stale ? "alert" : "check")}${!r ? "Pendiente" : stale ? "Hace más de 48 h" : r.count === 0 ? "Sin registros" : r.count === 1 ? "1 recibido" : r.count + " recibidos"}</em></span>
      </div>`;
    })}
    <small>Se muestra el último lote de cada tipo. Un día de descanso puede llegar sin sesiones. El iPhone debe estar desbloqueado para leer Salud y el envío en segundo plano puede retrasarse.</small>
  </div>`;
}

export function Apple({ data, task, api, busy, setData }) {
  const [key, setKey] = useState(""),
    [confirm, setConfirm] = useState("");
  const endpoint = data.appleEndpoint || new URL("api/nutrition/apple", location.href).href;
  const refresh = () => task(() => api("load"), setData);
  const link = (enable) =>
    task(
      () => api("link", { enable }),
      ({ token, ...rest }) => {
        setData(rest);
        setKey(token);
        setConfirm("");
      },
    );
  return html`<h3>Health Auto Export · Aitor</h3>
    ${data.demo && html`<small>Demo en memoria. Usa la versión instalada en casa para enlazar tu iPhone.</small>`}
    ${data.linked && html`<${AppleReceipts} data=${data} refresh=${refresh} busy=${busy}/>`}
    <p>En el iPhone, da acceso de lectura a Salud y configura dos envíos de
    <a target="_blank" rel="noopener noreferrer" href="https://help.healthyapps.dev/es/health-auto-export/automations/rest-api/">Health Auto Export</a>
    con la misma dirección y cabecera.</p>
    <code>${endpoint}</code>
    <button class="nu-link" onClick=${async (e) => {
      const button = e.currentTarget;
      try {
        await navigator.clipboard.writeText(endpoint);
        button.textContent = "Dirección copiada";
      } catch {
        button.textContent = "Selecciona y copia la dirección superior";
      }
    }}>${ico("copy")} Copiar dirección</button>
    ${location.protocol !== "https:" && html`<small>Para proteger la clave, abre Nutrition por HTTPS antes de crearla.</small>`}
    <ol><li>Entrenamientos en JSON v2, con energía activa. Desactiva rutas y muestras detalladas.</li>
    <li>Métricas en JSON v2. Activa «Summarize Data», agrupa por día y selecciona energía activa y en reposo en kcal y peso en kg.</li>
    <li>Selecciona POST sin compresión y el intervalo predeterminado de ayer y hoy. Prueba los dos envíos y pulsa Actualizar. Los reenvíos actualizan cada registro.</li></ol>
    ${
      key
        ? html`<small>Cabecera Authorization · visible solo al crear la clave</small><code>Bearer ${key}</code>
       <button class="nu-btn" onClick=${async (e) => {
         const btn = e.currentTarget;
         try {
           await navigator.clipboard.writeText("Bearer " + key);
           btn.textContent = "Copiada";
         } catch {
           btn.textContent = "Selecciona y copia el texto superior";
         }
       }}>${ico("copy")}Copiar valor</button>`
        : html`<small>Usa Authorization con el valor Bearer y tu clave. Si la cambias, actualiza ambos envíos.</small>`
    }
    ${data.synced && html`<small>Último envío · ${new Date(data.synced).toLocaleString("es-ES")}</small>`}
    ${(data.linked ? ["Renovar", "Revocar"] : ["Crear"]).map(
      (action) => html`<button class="nu-btn" disabled=${busy}
       onClick=${() => (!data.linked || confirm === action ? link(action !== "Revocar") : setConfirm(action))}>${confirm === action ? "Confirmar · " : ""}${action} clave</button>`,
    )}
    <small>La clave solo permite escribir en el registro de Apple de Aitor. Revocarla conserva el historial.</small>`;
}
