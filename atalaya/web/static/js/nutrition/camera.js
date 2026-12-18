import { html, useState, useEffect, useRef } from "../../vendor/preact-htm.js";
import { Field, dateLabel, fmt, ico, picture, requestNutrition } from "./common.js";
import { Search, slot, PlateScale } from "./meal.js";
import { mealPhoto, photoRequest } from "./plate.js";
import { nutrients, sum } from "./model.js";

function Pick({ title, busy, onFile, camera, primary, icon }) {
  return html`<label class=${"nu-btn nu-pick " + (primary ? "primary" : "")}>
    ${ico(icon || (camera ? "camera" : "gallery"))}${title}
    <input
      type="file"
      accept="image/*"
      aria-label=${title}
      capture=${camera ? "environment" : undefined}
      disabled=${busy}
      onChange=${(e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) onFile(file);
      }}
    />
  </label>`;
}

function Rim({ photo }) {
  const r = photo.rim;
  if (!r) return null;
  return html`<svg class="nu-rim" aria-hidden="true" viewBox=${"0 0 " + r.w + " " + r.h}>
    <ellipse cx=${r.x} cy=${r.y} rx=${r.rx} ry=${r.ry}
      transform=${"rotate(" + [r.angle, r.x, r.y].join(" ") + ")"}
      fill="none" stroke="#009877" stroke-width="2" stroke-dasharray="6 4"/>
  </svg>`;
}

function guide(photos) {
  const [a, b] = photos.map((p) => p.rim);
  if (!a) return "Sin borde circular claro. Centra el plato y deja espacio alrededor.";
  if (a.ry / a.rx < 0.82) return "La primera vista parece inclinada. Hazla desde arriba.";
  if (!photos[1]) return "Revisa que la línea verde siga el borde de tu plato.";
  if (!b) return "No se distingue el borde lateral. Prueba otro ángulo.";
  if (b.ry / b.rx > 0.77 || b.ry / b.rx > a.ry / a.rx - 0.16)
    return "Vistas demasiado parecidas. Baja el teléfono para la segunda.";
  return "Se ven dos ángulos distintos. El diámetro sirve para contrastar la porción.";
}

function Viewfinder({ photos, busy, pick, clear, check }) {
  return html`<div class="nu-frame">
      ${
        photos.length
          ? html`<img src=${photos[0].src} alt="Plato visto desde arriba" />
              ${check && html`<${Rim} photo=${photos[0]}/>`}
              ${photos[1] && html`<img class="nu-side" src=${photos[1].src} alt="Vista lateral" />`}
              <button class="nu-icon" aria-label="Quitar fotos" disabled=${busy} onClick=${clear}>${ico("x")}</button>`
          : html`<div class="nu-framing" aria-hidden="true">
                <svg viewBox="0 0 280 184" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round">
                  <path
                    d="M25 42V20a6 6 0 0 1 6-6h22m174 0h22a6 6 0 0 1 6 6v22m0 100v22a6 6 0 0 1-6 6h-22m-174 0H31a6 6 0 0 1-6-6v-22"
                  />
                  <circle cx="140" cy="92" r="73" stroke-opacity=".38" />
                  <circle cx="140" cy="92" r="61" stroke-dasharray="2 6" stroke-opacity=".7" />
                  <path
                    d="M55 44v21q0 11-7 11v64M41 44v21q0 11 7 11M48 44v22M232 140V44q-13 12-13 49h13"
                    stroke-opacity=".7"
                  /></svg
                >${ico("camera")}
              </div>
              <span>Desde arriba, con todo el borde a la vista</span>`
      }
    </div>
    ${
      !photos.length &&
      html`<div class="nu-stack">
        <${Pick} camera primary title="Hacer foto" busy=${busy} onFile=${(f) => pick(0, f)} />
        <${Pick} title="Elegir de Fotos" busy=${busy} onFile=${(f) => pick(0, f)} />
      </div>`
    }`;
}

function Review({ draft, patch, api, data, busy, save, back, photo }) {
  const [adding, add] = useState(false);
  const { parts } = draft;
  const valid = draft.name.trim() && parts.length && parts.every((p) => p.grams >= 0.1 && p.grams <= 10000);
  const amount = data.energy ? fmt(nutrients(parts).kcal) + " kcal" : fmt(sum(parts, "grams")) + " g";
  return html`<div class="nu-line nu-space">
      ${photo && html`<img class="nu-thumb" src=${photo} alt="Tu foto" />`}
      <div>
        <h2>Revisa el plato</h2>
        <small>${data.energy ? "Estimación" : "Cantidad"} · ${amount}</small>
      </div>
      <button class="nu-icon" aria-label="Volver a la foto" disabled=${busy} onClick=${back}>${ico("back")}</button>
    </div>
    <textarea
      rows="2"
      class="nu-title-edit"
      aria-label="Nombre del plato"
      value=${draft.name}
      maxlength="150"
      placeholder="Nombre del plato"
      disabled=${busy}
      onInput=${(e) => patch({ name: e.target.value })}
    ></textarea>
    <div class="nu-fields">
      <select disabled=${busy} aria-label="Momento del día" value=${draft.slot} onChange=${(e) => patch({ slot: e.target.value })}>
        ${["Desayuno", "Comida", "Merienda", "Cena", "Otro"].map((s) => html`<option value=${s}>${s}</option>`)}
      </select>
      <input
        type="date"
        disabled=${busy}
        aria-label="Fecha de la comida"
        min="2000-01-01"
        max=${data.today}
        value=${draft.day}
        onChange=${(e) => patch({ day: e.target.value })}
      />
    </div>
    <div>
      ${parts.map(
        (p, i) =>
          html`<div class="nu-quantity">
            <span
              ><b>${p.name}</b
              ><small>${p.source}${p.low != null ? (p.low===p.high?" · "+fmt(p.grams,1)+" g fijos":" · " + fmt(p.low) + "–" + fmt(p.high) + " g") : ""}</small></span
            >
            <input
              type="number"
              disabled=${busy}
              step="any"
              min=".1"
              max="10000"
              inputmode="decimal"
              aria-label=${p.name + " en gramos"}
              value=${p.grams ?? ""}
              onInput=${(e) => patch({ parts: parts.map((v, j) => (i === j ? { ...p, low: undefined, high: undefined, grams: e.target.value === "" ? null : Number(e.target.value) } : v)) })}
            />
            g
            <button
              class="nu-icon"
              disabled=${busy}
              aria-label=${"Quitar " + p.name}
              onClick=${() => patch({ parts: parts.filter((_, j) => i !== j) })}
            >
              ${ico("x")}
            </button>
          </div>`,
      )}
    </div>
    ${
      data.energy &&
      parts.some((p) => p.low != null) &&
      html`<small>Rango orientativo · ${["low", "high"]
        .map((k) => fmt(nutrients(parts.map((p) => ({ ...p, grams: p[k] ?? p.grams }))).kcal))
        .join("–")} kcal</small>`
    }
    ${draft.note && html`<p>${draft.note}</p>`}
    <button class="nu-link" disabled=${busy} onClick=${() => add(!adding)}>
      ${ico(adding ? "x" : "plus")}${adding ? "Cerrar buscador" : "Añadir ingrediente"}
    </button>
    ${
      adding &&
      html`<${Search}
        api=${api}
        energy=${data.energy}
        add=${(p) => {
          patch({ parts: [...parts, p] });
          add(false);
        }}
      />`
    }
    <button class="nu-btn primary" disabled=${busy || !valid || !draft.day || draft.day > data.today} onClick=${save}>
      ${ico("check")} Guardar comida · ${amount}
    </button>`;
}

function token() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (x) => x.toString(16).padStart(2, "0")).join("");
}

export function QuickMeal({ person }) {
  const [data, set] = useState(null),
    [photos, show] = useState([]),
    [check, setCheck] = useState(false),
    [text, describe] = useState(""),
    [diameter, scale] = useState(null),
    [mass, weigh] = useState(null),
    [draft, edit] = useState(null),
    [done, finish] = useState(false),
    [error, warn] = useState(""),
    [busy, wait] = useState("");
  const ref = useRef(null),
    key = useRef(null);
  const api = (action, params, signal) => requestNutrition(person, action, params, signal);
  async function run(status, fn) {
    if (ref.current) return;
    const controller = new AbortController();
    ref.current = controller;
    warn("");
    wait(status);
    try {
      await fn(controller.signal);
    } catch (e) {
      if (!controller.signal.aborted) {
        if ([401, 403, 409].includes(e.status)) {
          set(null);
          reset();
        }
        warn(e instanceof TypeError ? "No hay conexión. Reintenta en unos segundos." : e.message);
      }
    } finally {
      if (ref.current === controller) {
        ref.current = null;
        wait("");
      }
    }
  }
  const load = () => run("Abriendo Nutrition…", async (signal) => set(await api("camera", {}, signal)));
  useEffect(() => {
    document.documentElement.style.overflow = "";
    window.scrollTo(0, 0);
    load();
    return () => {
      ref.current?.abort();
      ref.current = null;
    };
  }, [person]);
  const reset = () => {
    show([]);
    setCheck(false);
    edit(null);
    finish(false);
    describe("");
    scale(null);
    weigh(null);
    warn("");
    key.current = null;
  };
  const pick = (n, file) =>
    run("Preparando foto…", async () => {
      const canvas = await picture(file, 1152);
      if (Math.min(canvas.width, canvas.height) < 180) throw new Error("La foto es demasiado pequeña. Usa la original.");
      show([...photos.slice(0, n), mealPhoto(canvas)]);
    });
  const analyse = () =>
    run("Identificando alimentos y estimando porciones…", async (signal) => {
      const result = await api("analyse", { ...photoRequest(photos, text, diameter), mass }, signal);
      if (signal.aborted) return;
      key.current = token();
      edit({ ...result.draft, day: data.today, slot: slot(), kind: "meal" });
      window.scrollTo(0, 0);
    });
  const save = () =>
    run("Guardando…", async (signal) => {
      await api("savePhoto", { key: key.current, row: draft }, signal);
      reset();
      finish(true);
      window.scrollTo(0, 0);
    });
  return html`<main class="nu nu-editor nu-camera">
    <div class="nu-line nu-space">
      <a class="nu-line" href="#/casa/tools/nutrition"><span class="nu-logo">${ico("pulse")}</span>Nutrition</a>
      ${data && html`<span class="nu-person">${data.name} · ${data.demo ? "Demo" : dateLabel(data.today)}</span>`}
      <a class="nu-icon" aria-label="Cerrar e ir a Life" href="#/">${ico("x")}</a>
    </div>
    ${
      data &&
      (done
        ? html`<div class="nu-confirm" role="status">
              ${ico("check")}
              <h2>Comida guardada</h2>
            </div>
            <button
              class="nu-btn primary"
              onClick=${() => {
                reset();
                load();
              }}
            >
              ${ico("camera")} Otra comida
            </button>
            <a class="nu-btn" href="#/casa/tools/nutrition">Ver diario ${ico("chevron")}</a>`
        : draft
          ? html`<${Review}
              data=${data}
              draft=${draft}
              patch=${(v) => edit({ ...draft, ...v })}
              photo=${photos[0]?.src}
              api=${api}
              busy=${!!busy}
              save=${save}
              back=${() => {
                edit(null);
                warn("");
              }}
            />`
          : html`<h2>Foto de comida</h2>
              <${Viewfinder}
                photos=${photos}
                check=${check}
                pick=${pick}
                clear=${() => {
                  reset();
                }}
                busy=${!!busy}
              />
              ${!data.ai && html`<div class="nu-inset">IA desactivada. Puedes probar la cámara en este dispositivo y añadir los ingredientes en el diario.</div>`}
              ${
                photos.length > 0 &&
                html`<details class="nu-extra" onToggle=${(e) => setCheck(e.target.open)}>
                    <summary>${photos[1] ? "2 fotos" : "Otra vista"}, diámetro o notas</summary>
                    <div class="nu-stack">
                      <small>${guide(photos)}</small>
                      ${!photos[1] && html`<small>Añade una vista lateral del mismo plato para estimar la altura.</small>`}
                      ${
                        photos[1]
                          ? html`<button class="nu-btn" disabled=${!!busy} onClick=${() => show(photos.slice(0, 1))}>
                              Quitar vista lateral
                            </button>`
                          : html`<div class="nu-fields">
                              <${Pick} camera title="De lado" busy=${!!busy} onFile=${(f) => pick(1, f)} />
                              <${Pick} title="De Fotos" busy=${!!busy} onFile=${(f) => pick(1, f)} />
                            </div>`
                      }
                      <div class="nu-fields nu-scale">
                        <${PlateScale} diameter=${diameter} set=${scale} saved=${data.plate}/>
                        <${Field} label="Peso sin el plato · g" value=${mass} min=1 max=10000 placeholder="Opcional" onChange=${weigh}/>
                      </div>
                      <input
                        type="text"
                        aria-label="Detalles de la comida"
                        maxlength="1000"
                        value=${text}
                        placeholder="Aceite, salsas, cantidades…"
                        onInput=${(e) => describe(e.target.value)}
                      />
                    </div>
                  </details>
                  ${data.ai && html`<button class="nu-btn primary" disabled=${!!busy || (mass != null && (mass < 1 || mass > 10000)) || (diameter != null && (diameter < 5 || diameter > 80))} onClick=${analyse}>${ico("sparkles")} Analizar plato</button>`}
                  ${mass != null && (mass < 1 || mass > 10000) && html`<small>Indica entre 1 y 10.000 g o deja el peso vacío.</small>`}
                  ${diameter != null && (diameter < 5 || diameter > 80) && html`<small>Indica entre 5 y 80 cm o deja el diámetro vacío.</small>`}`
              }
              ${data.ai && html`<small>Al analizar se envían las fotos sin metadatos y tus notas a OpenAI. Atalaya guarda solo los datos que confirmes.</small>`}`)
    }
    ${busy && html`<div class="nu-busy" role="status"><progress />${busy}</div>`}
    ${error && html`<div class="nu-error" role="alert">${error}</div>`}
    ${!data && error && html`<button class="nu-btn" onClick=${load}>Reintentar</button>`}
    ${data && !done && !draft && html`<a class="nu-link" href="#/casa/tools/nutrition">${ico("pen")} Abrir diario</a>`}
  </main>`;
}
