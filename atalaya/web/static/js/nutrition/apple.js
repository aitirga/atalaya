import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { ico, dateLabel, fmt } from "./common.js";
import { applePath, delivery, exportTemplate, receiptState, streams } from "./health-export.js";

function Copy({ value, label, secret = false }) {
  const [message, notify] = useState(""),
    [visible, show] = useState(false);
  useEffect(() => {
    show(false);
    notify("");
  }, [value]);
  useEffect(() => {
    if (!secret) return;
    const hide = () => document.hidden && show(false);
    document.addEventListener("visibilitychange", hide);
    return () => document.removeEventListener("visibilitychange", hide);
  }, [secret]);
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => notify(""), 3800);
    return () => clearTimeout(timer);
  }, [message]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      notify("Copiado");
    } catch {
      show(true);
      notify("Mantén pulsado el texto para copiarlo.");
    }
  };
  return html`<div class="nu-ha-copy">
    ${(!secret || visible) && html`<code>${value}</code>`}
    <div class="nu-line">
      <button class="nu-btn" onClick=${copy}>${ico(message === "Copiado" ? "check" : "copy")}${label}</button>
      ${
        secret &&
        html`<button
          class="nu-icon"
          aria-label=${visible ? "Ocultar valor" : "Mostrar valor"}
          aria-pressed=${visible}
          onClick=${() => show(!visible)}
        >
          ${ico(visible ? "eyeoff" : "eye")}
        </button>`
      }
    </div>
    ${message && html`<small role="status">${message}</small>`}
  </div>`;
}

function Prepare({ linked, create, busy, go, endpoint, demo }) {
  const secure = !demo && location.protocol !== "https:" && exportTemplate(endpoint, "metrics");
  return html`<div class="nu-stack">
    <div class="nu-ha-intro">
      ${ico("life")}
      <div>
        <h3>Conecta tu iPhone</h3>
        <span>Salud → Health Auto Export → Atalaya</span>
      </div>
    </div>
    <div>
      <strong>1. Abre Health Auto Export</strong>
      <p>Instala la <a target="_blank" rel="noopener noreferrer"
        href="https://apps.apple.com/es/app/health-auto-export-json-csv/id1115567069">app para iPhone</a>.
        Los envíos automáticos requieren <a target="_blank" rel="noopener noreferrer"
        href="https://help.healthyapps.dev/es/health-auto-export/purchases/pricing/">Premium</a> tras los 7 días de prueba.
      </p>
    </div>
    <div>
      <strong>2. Permite la lectura en Salud</strong>
      <p>
        Elige entrenamientos, energía activa, energía en reposo y peso. Puedes revisarlo en <b>Salud → Resumen → tu foto → Privacidad → Apps → Health Auto Export</b>.
      </p>
    </div>
    <div>
      <strong>3. Usa una clave para los dos envíos</strong>
      <p>
        Primero enviarás los totales diarios y después las sesiones. Mantén esta ventana abierta para copiar la misma
        clave en ambos pasos.
      </p>
    </div>
    ${
      secure &&
      html`<a class="nu-btn primary" href=${new URL(endpoint).origin + "/" + applePath}
          >Continuar por HTTPS en el iPhone ${ico("chevron")}</a
        >
        <small>Abre el enlace en un iPhone vinculado a Aitor antes de crear la clave.</small>`
    }
    ${!secure && !demo && !exportTemplate(endpoint, "metrics") && html`<small>Para proteger la clave, abre Atalaya por HTTPS desde el iPhone.</small>`}
    ${
      linked
        ? html`<button class="nu-btn primary" onClick=${() => go(1)}>Configurar métricas ${ico("chevron")}</button>`
        : !secure &&
          html`<button class="nu-btn primary" disabled=${busy} onClick=${create}>
            Crear clave y continuar ${ico("chevron")}
          </button>`
    }
    <small>Solo Aitor. La clave permite enviar datos a Nutrition sin dar acceso de lectura al diario.</small>
  </div>`;
}

function Manual({ endpoint, feed }) {
  return html`<details>
    <summary>Configuración manual y URL</summary>
    <div class="nu-stack">
      <p>
        En Health Auto Export, ve a <b>Exportar → Automatizado → Nueva automatización</b>. Si ya aparece
        «${streams[feed].name}», ábrela y toca Editar.
      </p>
      <p>Nombre <b>${streams[feed].name}</b>. Elige <b>API REST → JSON → Continuar</b>. Pega esta dirección en URL.</p>
      <${Copy} value=${endpoint} label="Copiar dirección" />
      <p>
        La app prepara el POST y el tipo de contenido. Solo tienes que añadir la cabecera Authorization indicada arriba.
      </p>
      <p>
        Elige <b>${streams[feed].title}</b> y <b>Versión 2</b>. Usa el intervalo <b>Predeterminado</b> para incluir ayer
        y hoy. Evita «Desde la última sincronización» porque puede recortar los totales diarios.
      </p>
      <p>Prueba con una frecuencia de <b>1 hora</b>. Revisa las opciones de este paso y guarda.</p>
    </div>
  </details>`;
}

function Send({ feed, go, data, secret, endpoint }) {
  const metrics = feed === "metrics";
  const template = !data.demo && exportTemplate(endpoint, feed);
  const existing = data.receipts?.[feed];
  return html`<div class="nu-stack">
    <div class="nu-line nu-space">
      <h3>${streams[feed].title}</h3>
      <span class="nu-person">${metrics ? "1" : "2"} de 2</span>
    </div>
    <p>
      ${metrics ? "Envía el gasto del día y los pesajes de Salud." : "Envía las sesiones y su duración. Las kcal de cada sesión se usan si Apple las incluye."}
    </p>
    <div class="nu-inset nu-stack">
      <strong>Encabezados HTTP</strong>
      <div class="nu-line nu-space"><small>Clave</small><code>Authorization</code></div>
      ${
        secret
          ? html`<small
                >El valor ya incluye «Bearer» y un espacio. Cópialo antes de abrir la plantilla. Pégalo solo en
                Valor.</small
              >
              <${Copy} secret value=${"Bearer " + secret} label="Copiar valor de Authorization" />`
          : html`<p>
              Usa el mismo valor <b>Bearer …</b> que en la otra configuración del iPhone. Si lo has perdido, renueva la
              clave y cámbiala en las dos.
            </p>`
      }
    </div>
    ${existing && html`<small>Ya hay un envío de este tipo. Para cambiarlo, abre «${streams[feed].name}» en Health Auto Export y toca Editar.</small>`}
    ${
      template &&
      !existing &&
      html`<a class="nu-btn primary" href=${template} rel="noreferrer">${ico("phone")}Crear plantilla en el iPhone</a>
        <small
          >Se crea desactivada y sin clave. Si ya tienes «${streams[feed].name}», edítala. Si el enlace falla, sigue la
          configuración manual.</small
        >`
    }
    <${Manual} endpoint=${endpoint} feed=${feed} />
    <div>
      <strong>Antes de enviar</strong>
      <ol>
        <li>
          Comprueba la URL de Atalaya. En <b>Editar → Encabezados HTTP</b>, escribe <b>Authorization</b> en Clave y pega
          el texto copiado en Valor.
        </li>
        ${
          metrics
            ? html`<li>
                  En <b>Seleccionar métricas de salud</b> deja solo «Energía activa», «Energía basal quemada» y «Peso y
                  masa corporal». Usa kcal y kg.
                </li>
                <li>Activa <b>Resumir datos</b> y elige <b>Agrupación temporal → Día</b>.</li>`
            : html`<li>
                En <b>Entrenamientos</b> desactiva «Incluir datos de ruta» e «Incluir métricas del entrenamiento». Basta
                el resumen de cada sesión.
              </li>`
        }
        <li>
          Revisa <b>JSON v2</b> y <b>Predeterminado</b>. Activa el envío, guarda y toca <b>Ejecutar ahora</b> con el
          iPhone desbloqueado.
        </li>
      </ol>
    </div>
    <button class="nu-btn" onClick=${() => go(metrics ? 2 : 3)}>
      ${metrics ? "Configurar entrenamientos" : "Comprobar envíos"} ${ico("chevron")}
    </button>
  </div>`;
}

function Checks({ receipts = {}, refresh, busy, go }) {
  const feeds = [
    ["metrics", "Métricas", 1],
    ["workouts", "Entrenamientos", 2],
    ["active", "Energía activa", 1],
    ["resting", "Energía en reposo", 1],
    ["weight", "Peso", 1],
  ];
  return html`<div class="nu-stack">
    <div class="nu-line nu-space">
      <h3>Qué ha llegado</h3>
      <button class="nu-link" disabled=${busy} onClick=${refresh}>${ico("refresh")} Actualizar</button>
    </div>
    <p role="status">${delivery(receipts)}</p>
    <div class="nu-ha-receipts">
      ${feeds.map(([id, label, step]) => {
        const r = receipts[id];
        const state = receiptState(r);
        const time =
          r &&
          new Date(r.received).toLocaleString("es-ES", {
            day: "numeric",
            month: "short",
            hour: "2-digit",
            minute: "2-digit",
          });
        return html`<button onClick=${() => go(step)} class="nu-status ${state.color}">
          <span><b>${label}</b><small>${r ? "Recibido " + time : "Ver configuración"}</small></span>
          <span
            ><em>${ico(state.icon)}${state.text}</em>
            ${r?.through && html`<small>Datos hasta ${dateLabel(r.through)}</small>`}</span
          >
        </button>`;
      })}
    </div>
    <small
      >Último lote de cada tipo. Un pesaje aparece si lo has registrado en Salud. Los totales de energía activa incluyen
      los entrenamientos y se cuentan una sola vez.</small
    >
    <details>
      <summary>Importar días anteriores</summary>
      <p>
        En cada envío, pulsa <b>Carga manual → Inicio y Fin → Iniciar exportación</b>. Elige días completos. Puedes
        repetir fechas. Los totales se actualizan y cada sesión conserva su identificador.
      </p>
    </details>
    <details>
      <summary>Faltan datos o aparece un error</summary>
      <p>Abre el envío en Health Auto Export y revisa <b>Registros de actividad</b>.</p>
      <p>
        <b>Solo tengo una configuración.</b> Elige el paso Métricas o Deporte que falta. Si la clave ya no se ve, copia
        el valor de Authorization de tu primer envío.
      </p>
      <p>
        <b>Sin envío.</b> Revisa los permisos y la URL. Activa la actualización en segundo plano, quita el modo de bajo
        consumo y prueba con el iPhone desbloqueado. iOS puede retrasar la frecuencia elegida.
      </p>
      <p>
        <b>401.</b> Comprueba Authorization. El valor empieza por «Bearer» seguido de un solo espacio y la clave actual.
      </p>
      <p>
        <b>400 o 415.</b> Usa JSON v2. Para métricas, resume por día. Revisa las unidades en Ajustes → Preferencias de
        unidades. Desactiva «Localizar unidades».
      </p>
      <p>
        <b>413.</b> Acorta las fechas de la carga manual o activa «Solicitudes por lotes». Desactiva rutas y muestras
        detalladas.
      </p>
      <p>
        <b>Envío vacío.</b> Prueba con una fecha con registros en Salud. Revisa las métricas elegidas y los orígenes
        preferidos.
      </p>
    </details>
  </div>`;
}

function Manage({ change, busy }) {
  const [confirm, ask] = useState("");
  return html`<details class="nu-ha-manage" onToggle=${(e) => !e.currentTarget.open && ask("")}>
    <summary>Gestionar la clave</summary>
    <p>
      Solo puede verse al crearla. Renovar invalida la anterior y tendrás que actualizar los dos envíos. Revocar los
      detiene. El historial se conserva en ambos casos.
    </p>
    ${
      confirm
        ? html`<div class="nu-stack">
            <strong
              >${confirm === "Renovar" ? "¿Sustituir la clave de ambos envíos?" : "¿Dejar de recibir datos del iPhone?"}</strong
            >
            <button
              class="nu-btn nu-delete"
              disabled=${busy}
              onClick=${() => {
                change(confirm === "Renovar");
                ask("");
              }}
            >
              ${confirm} clave ahora
            </button>
            <button class="nu-btn" disabled=${busy} onClick=${() => ask("")}>Cancelar</button>
          </div>`
        : html`<div class="nu-fields">
            <button class="nu-btn" onClick=${() => ask("Renovar")}>Renovar clave</button>
            <button class="nu-btn nu-delete" onClick=${() => ask("Revocar")}>Revocar clave</button>
          </div>`
    }
  </details>`;
}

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
    <details class="nu-stack">
      <summary>Health Auto Export · Historial y entrenamientos</summary>
      <small>Opcional. Puedes importar días anteriores y sesiones con nombre y duración. Si usas Home Assistant, evita otro envío automático de métricas.</small>
      <${ExportSetup} ...${props}/>
    </details>
  </section>`;
}

function ExportSetup({ data, task, api, busy, setData }) {
  const [secret, keep] = useState(""),
    [step, setStep] = useState(data.linked ? 3 : 0);
  const title = useRef(null);
  const endpoint = data.appleEndpoint || new URL("api/nutrition/apple", location.href).href;
  const go = (n) => {
    setStep(n);
    title.current?.closest(".panel-body")?.scrollTo(0, 0);
    title.current?.focus({ preventScroll: true });
  };
  const refresh = () =>
    task(
      () => api("load"),
      (next) => {
        if (!next.linked) {
          keep("");
          go(0);
        }
        setData(next);
      },
    );
  const change = (enable) =>
    task(
      () => api("link", { enable }),
      ({ token, ...rest }) => {
        setData(rest);
        keep(token);
        go(enable ? 1 : 0);
      },
    );
  const labels = ["iPhone", "Métricas", "Deporte", "Prueba"];
  const view = data.linked ? step : 0;
  const choose = (n) => {
    go(n);
    if (n === 3) refresh();
  };
  return html`<section class="nu-ha nu-stack">
    <div class="nu-line nu-space" tabindex="-1" ref=${title}>
      <strong>Health Auto Export</strong><small aria-live="polite">Paso ${view + 1} de 4</small>
    </div>
    <div class="nu-ha-index" role="group" aria-label="Pasos para enlazar el iPhone">
      ${labels.map(
        (label, i) =>
          html`<button
            disabled=${busy || (i > 0 && !data.linked)}
            aria-current=${view === i ? "step" : undefined}
            onClick=${() => choose(i)}
          >
            ${label}
          </button>`,
      )}
    </div>
    ${data.demo && html`<small>Demo en memoria. Abre tu Atalaya instalada para usar las plantillas en el iPhone.</small>`}
    ${
      view === 0
        ? html`<${Prepare} ...${data} create=${() => change(true)} busy=${busy} go=${choose} endpoint=${endpoint} />`
        : view === 3
          ? html`<${Checks} receipts=${data.receipts} refresh=${refresh} busy=${busy} go=${choose} />`
          : html`<${Send}
              key=${view}
              feed=${view === 1 ? "metrics" : "workouts"}
              go=${choose}
              data=${data}
              secret=${secret}
              endpoint=${endpoint}
            />`
    }
    ${data.linked && html`<${Manage} key=${view} change=${change} busy=${busy} />`}
    <a
      class="nu-link"
      href="https://help.healthyapps.dev/es/health-auto-export/automations/rest-api/"
      target="_blank"
      rel="noopener noreferrer"
      >${ico("book")}Guía oficial de Health Auto Export</a
    >
  </section>`;
}
