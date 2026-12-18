import { html, useEffect } from "../../vendor/preact-htm.js";
import { ico, fmt } from "./common.js";

const metrics = [
  ["active", "Energía activa", "kcal"],
  ["resting", "En reposo", "kcal"],
  ["exercise", "Ejercicio", "min"],
  ["steps", "Pasos", ""],
  ["weight", "Último peso", "kg"],
  ["fat", "Grasa corporal", "%"],
  ["lean", "Masa magra", "kg"],
  ["sleep", "Sueño", "min"],
];

export function Apple(props) {
  const { data, task, api, busy, setData } = props;
  const { phone, phones = [], readings = {}, available } = data.companion || {};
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
      ${metrics.map(([key, label, unit]) => {
        const item = readings[key];
        return html`<div class="nu-inset"><small>${label}</small>
          <strong>${item ? fmt(item.value, 2) + " " + unit : "Sin datos"}</strong>
          ${item && html`<small>${new Date(item.changed).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</small>`}
        </div>`;
      })}
    </div>
    <small>Las fechas indican cambios del sensor. Solo se anotan cambios de peso desde la conexión. Los minutos de ejercicio se usan en días sin sesiones. Sueño y composición corporal son solo de consulta.</small>`}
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
