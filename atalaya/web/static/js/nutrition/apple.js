import { readWorkouts } from "./apple-workouts.js";
import { shift } from "./model.js";
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { ico, fmt, dateLabel } from "./common.js";

const metrics = [
  ["active", "Energía activa", "kcal"],
  ["resting", "En reposo", "kcal"],
  ["exercise", "Ejercicio", "min"],
  ["distanceKm", "Andar y correr", "km"],
  ["floors", "Pisos subidos", ""],
  ["standHours", "Horas de pie", "h"],
  ["steps", "Pasos", ""],
  ["weight", "Último peso", "kg"],
  ["fat", "Grasa corporal", "%"],
  ["lean", "Masa magra", "kg"],
  ["sleep", "Sueño", "min"],
];

const workoutDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Madrid" });
const workoutTime = new Intl.DateTimeFormat("es-ES", { timeZone: "Europe/Madrid", hour: "2-digit", minute: "2-digit" });

// `only` is the day of an incomplete workout: just its sessions start ticked.
function ImportWorkouts({ data, task, api, busy, setData, only }) {
  const [message, report] = useState(""), [rows, offer] = useState([]), [range, period] = useState(90);
  const [reading, load] = useState(false);
  const [choices, chooseRow] = useState({});
  const pending = useRef();
  const box = useRef();
  useEffect(() => {
    if (only) box.current.scrollIntoView({ block: "center" });
    return () => pending.current?.abort();
  }, []);
  const existing = new Set(data.entries.filter((r) => r.kind === "workout" && r.start).map((r) => r.start));
  const manual = data.entries.filter((r) => r.kind === "workout" && r.source !== "Apple");
  const since = shift(data.today, 1 - range);
  const available = rows.filter((r) => !existing.has(r.start) && r.day <= data.today && (!range || r.day >= since));
  const matches = new Set(available.filter((r) => manual.some((m) =>
    m.day === r.day && Math.abs(m.minutes - r.minutes) <= 2)).map((r) => r.start));
  const checked = (r) => choices[r.start] ?? (!matches.has(r.start) && (!only || r.day === only));
  const selected = available.filter(checked).slice(0, 5000);
  async function choose(e) {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    load(true);
    chooseRow({});
    offer([]);
    report("Buscando entrenamientos…");
    pending.current = new AbortController();
    try {
      const found = await readWorkouts(file, (mb) => report("Leídos " + mb + " MB…"), pending.current.signal);
      offer(found.map((r) => ({ ...r, day: workoutDay.format(r.start) })));
      report(found.length ? fmt(found.length) + " entrenamientos en el archivo." : "No se encontraron entrenamientos en el XML.");
    } catch (e) {
      report(e.name === "AbortError" ? "Lectura cancelada." : "No se pudo leer el archivo. " + e.message);
    } finally { load(false); }
  }
  const save = () => task(() => api("importWorkouts", { workouts: selected }), (result) => {
    report("Sesiones añadidas · " + fmt(result.imported));
    offer([]);
    setData(result);
  });
  return html`<details ref=${box} class="nu-inset nu-apple-import" open=${!!only}>
    <summary>Importar entrenamientos de Salud</summary>
    <p>En Salud, toca tu foto y «Exportar todos los datos de salud». Elige aquí el ZIP o el XML. El archivo se lee solo en tu dispositivo.</p>
    ${reading ? html`<button class="nu-link" onClick=${() => pending.current.abort()}>Cancelar lectura</button>` :
      html`<label class="nu-btn nu-file">Elegir archivo<input type="file" accept=".zip,.xml" disabled=${busy} onChange=${choose}/></label>`}
    <small role="status">${message}</small>
    ${!!rows.length && html`<div class="nu-range">
      ${[30, 90, 365, 0].map((n) => html`<button aria-pressed=${range === n} onClick=${() => period(n)}>${n ? n + " d" : "Todo"}</button>`)}
    </div>
    <small>Solo se enviarán a Atalaya el deporte, la fecha y hora, la duración y las kcal activas disponibles. Se omiten las sesiones ya importadas.</small>
    ${matches.size > 0 && html`<small>Posibles coincidencias con registros manuales · ${matches.size}. Quedan sin marcar para evitar duplicados. Revísalas antes de importar.</small>`}
    ${available.length > 5000 && html`<small>Se importan hasta 5.000 sesiones por tanda.</small>`}
    ${!!available.length && html`<details><summary>Revisar sesiones</summary>
      <div class="nu-import-list">${available.map((r) => html`<label class="nu-check" key=${r.start}>
        <input type="checkbox" checked=${checked(r)} onChange=${(e) => chooseRow({ ...choices, [r.start]: e.target.checked })}/>
        ${r.day} · ${workoutTime.format(r.start)} · ${r.name} · ${fmt(r.minutes)} min${matches.has(r.start) ? " · Posible duplicado" : ""}
      </label>`)}</div></details>`}
    <button class="nu-btn primary" disabled=${busy || !selected.length} onClick=${save}>Importar ${fmt(selected.length)} ${selected.length === 1 ? "sesión" : "sesiones"}</button>`}
  </details>`;
}

export function Apple(props) {
  const { data, task, api, busy, setData } = props;
  const { phone, phones = [], readings = {}, stale = {}, available } = data.companion || {};
  const device = phones.find((p) => p.id === phone);
  const connect = (id) => task(() => api("companion", { phone: id }), setData);
  const refresh = () => task(() => api("load"), setData);
  useEffect(() => {
    const update = () => !document.hidden && refresh();
    document.addEventListener("visibilitychange", update);
    const timer = setInterval(update, 60000);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  return html`<section class="nu-ha nu-stack">
    <div class="nu-ha-intro">
      ${ico("phone")}
      <div><h3>Home Assistant</h3>
        <span>${available ? device.name + " · Sincronización activa" : phone ? "Esperando conexión" : phones.length ? "Sincronización en pausa" : "Conecta Salud desde tu iPhone"}</span>
      </div>
    </div>
    ${available && html`<div class="nu-health-values">
      ${metrics.filter(([k]) => !props.hiddenWeight || !["weight", "lean"].includes(k)).map(([key, label, unit]) => {
        const item = readings[key];
        return html`<div class="nu-inset"><small>${label}</small>
          <strong>${item ? fmt(item.value, 2) + " " + unit : stale[key] ? "Sin lectura hoy" : "Sin datos"}</strong>
          ${stale[key] && html`<small>Última lectura · ${dateLabel(stale[key])}</small>`}
          ${item && html`<small>${new Date(item.changed).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</small>`}
        </div>`;
      })}
    </div>
    ${Object.keys(stale).length > 0 && html`<small>Los totales de otros días quedan fuera del cálculo de hoy. Si faltan lecturas, abre Home Assistant en el iPhone desbloqueado y comprueba los permisos de Salud.</small>`}
    <small>Las fechas indican cambios del sensor. Solo se anotan cambios de peso desde la conexión. Se usa el mayor de los minutos de Apple y las sesiones, sin sumarlos. Sueño y composición corporal son solo de consulta.</small>`}
    <small>Home Assistant recibe totales del día. Para ver cada deporte, importa los entrenamientos desde Salud.</small>
    ${!data.demo && html`<${ImportWorkouts} only=${props.row?.importDay} ...${props}/>`}
    ${!data.demo && phones.filter((p) => p.id !== phone).map((p) =>
      html`<button class="nu-btn primary" disabled=${busy} onClick=${() => connect(p.id)}>Usar ${p.name}</button>`)}
    <div class="nu-line nu-space">
      <button class="nu-btn" disabled=${busy} onClick=${refresh}>${busy ? "Actualizando…" : "Actualizar lecturas"}</button>
      ${phone && html`<button class="nu-link" disabled=${busy} onClick=${() => connect(null)}>Pausar</button>`}
    </div>
    <details open=${!phones.length}>
      <summary>Configurar sensores en el iPhone</summary>
      <p>En Home Assistant abre Ajustes → Aplicación complementaria → Sensores → Sensores de Apple Health. Activa los datos que quieras compartir y concede permiso en Salud.</p>
      <p>Vincula el dispositivo a tu persona en Home Assistant. Si hay un único móvil compatible, se conecta automáticamente. Desbloquea el iPhone y actualiza las lecturas si faltan datos.</p>
    </details>
  </section>`;
}
