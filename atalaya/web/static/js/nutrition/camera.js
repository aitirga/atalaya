import { readPhotoInfo } from "./photo-info.js";
import { PlateView, previewOf } from "./plate-view.js";
import { applyShares, gramsOf, linkParts } from "./plate-grams.js";
import { mealAnalysis, WorkerChoice, poll } from "./precision.js";
import { mealSweep, replaceView } from "./sweep.js";
import { useAutosave, validMeal, captureKey } from "./autosave.js";
import { html, useState, useEffect, useRef } from "../../vendor/preact-htm.js";
import { DecimalInput, Field, SlotPills, dateLabel, fmt, ico, picture, requestNutrition } from "./common.js";
import { LiveCamera } from "./live-camera.js";
import { PlateScale } from "./references.js";
import { Search, slot } from "./meal.js";
import { mealPhoto, photoRequest } from "./plate.js";
import { nutrients, sum } from "./model.js";

function Pick({ title, busy, onFile }) {
  return html`<label class="nu-btn nu-pick">${ico("gallery")}${title}
    <input type="file" accept="image/*" aria-label=${title} disabled=${busy} onChange=${(e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (file) onFile(file);
    }}/>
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

function Viewfinder({ photos, busy, clear, check }) {
  return html`<div class="nu-frame">
    <img src=${photos[0].src} alt="Plato visto desde arriba" />
    ${check && html`<${Rim} photo=${photos[0]}/>`}
    ${photos[1] && html`<img class="nu-side" src=${photos[1].src} alt="Vista lateral" />`}
    <button class="nu-icon" aria-label="Quitar fotos" disabled=${busy} onClick=${clear}>${ico("x")}</button>
  </div>`;
}

function Review({ draft, preview, patch, api, data, busy, reset, photo, editor }) {
  const [adding, add] = useState(false);
  const { parts } = draft;
  const valid = validMeal(draft, data.energy) && draft.day && draft.day <= data.today;
  const auto = useAutosave({ api, editor, draft: valid ? draft : null, skipInitial: false });
  const remove = async (i) => {
    if (parts.length === 1 && auto.id) {
      if (confirm("¿Eliminar la comida completa?")) await reset(auto.id);
    } else if (confirm("¿Quitar " + parts[i].name + "?")) {
      patch({ parts: parts.filter((_, j) => i !== j) });
    }
  };
  const amount = data.energy ? fmt(nutrients(parts).kcal) + " kcal" : fmt(sum(parts, "grams")) + " g";
  return html`<div class="nu-line nu-space">
      ${photo && html`<img class="nu-thumb" src=${photo} alt="Tu foto" />`}
      <div>
        <h2>Revisa el plato</h2>
        <small>${data.energy ? "Estimación" : "Cantidad"} · ${amount}</small>
      </div>
      ${auto.status}
    </div>
    ${draft.mealPhotos?.length > 0 && auto.id && !auto.error && !auto.saving && html`<small>Fotos guardadas en tu diario privado · ${draft.mealPhotos.length}</small>`}
    ${preview && html`<${PlateView} preview=${preview} grams=${gramsOf(parts, "photo")}
      change=${busy ? null : (shares, regions) => patch((v) => ({ parts: applyShares(v.parts, "photo", regions, shares) }))}/>`}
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
    <${SlotPills} value=${draft.slot} disabled=${busy} onChange=${(slot) => patch({ slot })}/>
    <div class="nu-fields">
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
              ><small>${p.source}${p.ml ? " · ≈ " + fmt(p.ml) + " ml" : ""}${p.method ? " · " + p.method : ""}${p.low != null ? (p.low === p.high ? " · " + fmt(p.grams, 1) + " g fijos" : " · " + fmt(p.low) + "–" + fmt(p.high) + " g") : ""}</small></span
            >
            <${DecimalInput}
              disabled=${busy}
              aria-label=${p.name + " en gramos"}
              value=${p.grams}
              onValue=${(grams) => patch({ parts: parts.map((v, j) => (i === j ? { ...p, low: undefined, high: undefined, grams } : v)) })}
            />
            g
            <button
              class="nu-icon"
              disabled=${busy || (parts.length === 1 && (auto.saving || !!auto.error))}
              aria-label=${"Quitar " + p.name}
              onClick=${() => remove(i)}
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
    <button class="nu-btn primary" disabled=${busy || !valid || auto.saving || !!auto.error} onClick=${() => reset()}>
      ${ico("camera")} Otra comida
    </button>
    <a class="nu-btn" href="#/casa/tools/nutrition">Ver diario ${ico("chevron")}</a>`;
}

// Only a short-lived opaque job id survives a reload in this tab, never an image.
export function QuickMeal({ person }) {
  const cacheKey = "nu-pending-" + person;
  const remember = (job) => {
    try {
      if (job) sessionStorage.setItem(cacheKey, JSON.stringify(job));
      else sessionStorage.removeItem(cacheKey);
    } catch { /* Private mode can disable storage. */ }
  };
  const [data, set] = useState(null),
    [photos, show] = useState([]),
    [place, locate] = useState(null),
    [gpu, enable] = useState(true),
    [base, depth] = useState(null),
    [preview, display] = useState(null),
    [check, setCheck] = useState(false),
    [camera, open] = useState(0),
    [text, describe] = useState(""),
    [diameter, scale] = useState(null),
    [mass, weigh] = useState(null),
    [draft, edit] = useState(null),
    [error, warn] = useState(""),
    [busy, wait] = useState("");
  const ref = useRef(null), editor = useRef(null);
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
  const load = () => run("Abriendo Nutrition…", async (signal) => {
    const current = await api("camera", {}, signal);
    let job;
    try { job = JSON.parse(sessionStorage.getItem(cacheKey)); } catch { /* storage disabled */ }
    if (job && current.energy && !current.demo && Date.now() - job.at < 515000) {
      wait("Recuperando tu análisis…");
      try {
        const result = await poll(api, job.key, wait, signal);
        if (signal.aborted) return;
        const shown = previewOf(result,null,result.diameter);
        display(shown);
        edit({ ...result.draft, parts: linkParts(result.draft.parts, shown, "photo"), day: job.day, slot: job.slot, kind: "meal" });
      } catch (e) {
        if (e.status !== 404 && (e.status || e instanceof TypeError)) throw e;
        warn("No se pudo recuperar el análisis anterior. Puedes hacer otra foto.");
      }
    }
    remember(null);
    set(current);
  });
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
    display(null);
    depth(null);
    setCheck(false);
    locate(null);
    open(0);
    edit(null);
    describe("");
    scale(null);
    weigh(null);
    warn("");
  };
  const accept = (next) => {
    show(next);
    open(null);
    setCheck(false);
    warn("");
    window.scrollTo(0,0);
  };
  const collect = (frames) => accept(mealSweep(frames, mealPhoto));
  const pick = (file) =>
    run("Preparando foto…", async () => {
      const canvas = await picture(file, 1152);
      await readPhotoInfo(canvas, file);
      if (Math.min(canvas.width, canvas.height) < 180)
        throw new Error("La foto es demasiado pequeña. Usa la original.");
      accept(replaceView(photos,1,mealPhoto(canvas)));
    });
  const analyse = () =>
    run("Identificando alimentos y estimando porciones…", async (signal) => {
      const input = { ...photoRequest(photos, text, diameter, data.energy && !data.demo), mass, base: photos[1] && diameter ? base : null };
      const job = { key: captureKey(), day: data.today, slot: slot(), at: Date.now() };
      if (data.worker && gpu) remember(job);
      let result;
      try {
        result = await mealAnalysis(api, input, data.worker && gpu, wait, signal, job.key);
      } catch (e) {
        if (!signal.aborted && !(e instanceof TypeError)) remember(null);
        throw e;
      }
      if (signal.aborted) return;
      remember(null);
      const shown = previewOf(result, photos[0]?.src, diameter);
      display(shown);
      edit({ ...result.draft, parts: linkParts(result.draft.parts, shown, "photo"), day: job.day, slot: job.slot, kind: "meal" });
      window.scrollTo(0, 0);
    });
  const next = (id) =>
    run(id ? "Eliminando…" : "Abriendo cámara…", async (signal) => {
      if (id) await api("removePhotoMeal", { id }, signal);
      reset();
      set(await api("camera", {}, signal));
      window.scrollTo(0, 0);
    });
  const leave = async (e) => {
    const link = e.target.closest("a[href]");
    if (!link || !editor.current || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    if (await editor.current()) location.hash = link.hash;
  };
  return html`<main class="nu nu-editor nu-camera" onClick=${leave}>
    <div class="nu-line nu-space">
      <a class="nu-line" href="#/casa/tools/nutrition"><span class="nu-logo">${ico("pulse")}</span>Nutrition</a>
      ${data && html`<span class="nu-person">${data.name} · ${data.demo ? "Demo" : dateLabel(data.today)}</span>`}
      <a class="nu-icon" aria-label="Cerrar e ir a Live" href="#/">${ico("x")}</a>
    </div>
    ${
      data &&
      (draft
          ? html`<${Review}
              data=${data}
              draft=${draft} preview=${preview}
              editor=${editor}
              patch=${(v) => edit((now) => ({ ...now, ...(typeof v === "function" ? v(now) : v) }))}
              photo=${photos[0]?.src}
              api=${api}
              busy=${!!busy}
              reset=${next}
            />`
          : camera !== null
            ? html`<${LiveCamera} food sequence=${!photos.length && collect} side=${camera === 1}
                sweep=${!camera && data.ai && collect}
                take=${(canvas) => accept(replaceView(photos,camera,mealPhoto(canvas)))}
                cancel=${photos.length ? () => open(null) : null}/>`
            : html`<h2>Foto de comida</h2>
              <${Viewfinder}
                photos=${photos}
                check=${check}
                clear=${() => {
                  reset();
                }}
                busy=${!!busy}
              />
              <div class="nu-fields nu-retake">
                ${["Desde arriba", "De lado"].map((label,i)=>html`<button class="nu-btn" disabled=${!!busy}
                  onClick=${()=>{open(i);window.scrollTo(0,0);}}>
                  ${ico(photos[i] ? "refresh" : "camera")}${label}</button>`)}
              </div>
              ${data.worker && data.ai && html`<${WorkerChoice} enabled=${gpu} change=${enable} busy=${!!busy}/>`}
              <div class="nu-inset nu-stack">
                <small>${photos[1] ? (2 + (photos[0].extra?.length || 0)) + " vistas · " : "Una vista · "}Para calcular el volumen usa un plato llano y confirma el diámetro.</small>
                <${PlateScale} diameter=${diameter} set=${scale} data=${data} photo=${photos[0]}
                  place=${place || data.place || "away"} change=${(next)=>{locate(next); scale(null); depth(null);}}/>
                ${gpu && data.worker && photos[1] && diameter && html`<${Field} label="Desnivel interior del borde al fondo · cm" value=${base} min=0 max=4 placeholder="Plano · 0" onChange=${depth}/>`}
              </div>
              ${!data.ai && html`<div class="nu-inset">IA desactivada. Puedes probar la cámara en este dispositivo y añadir los ingredientes en el diario.</div>`}
              ${
                photos.length > 0 &&
                html`<details class="nu-extra" onToggle=${(e) => setCheck(e.target.open)}>
                    <summary>Revisar el borde, peso o notas</summary>
                    <div class="nu-stack">
                      <small>${guide(photos)}</small>
                      ${!photos[1] && html`<small>Añade una vista lateral del mismo plato para estimar la altura.</small>`}
                      ${
                        photos[1]
                          ? html`<button class="nu-btn" disabled=${!!busy} onClick=${() => show([{ src: photos[0].src, rim: photos[0].rim, info: photos[0].info }])}>
                              Quitar vista lateral
                            </button>`
                          : html`<${Pick} title="De Fotos" busy=${!!busy} onFile=${pick} />`
                      }
                      <div class="nu-fields nu-scale">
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
                  ${data.ai && html`<button class="nu-btn primary" disabled=${!!busy || (gpu && base != null && (base < 0 || base > 4)) || (mass != null && (mass < 1 || mass > 10000)) || (diameter != null && (diameter < 5 || diameter > 80))} onClick=${analyse}>${ico("sparkles")} Analizar plato</button>`}
                  ${mass != null && (mass < 1 || mass > 10000) && html`<small>Indica entre 1 y 10.000 g o deja el peso vacío.</small>`}
                  ${diameter != null && (diameter < 5 || diameter > 80) && html`<small>Indica entre 5 y 80 cm o deja el diámetro vacío.</small>`}`
              }
              ${data.ai && html`<small>Al analizar se envían hasta dos fotos sin metadatos y tus notas a OpenAI. Se guardan automáticamente los ingredientes y cantidades. ${data.energy && !data.demo && "Tu diario privado guarda copias comprimidas con fecha, hora y ubicación si están disponibles."}</small>`}`)
    }
    ${busy && html`<div class="nu-busy" role="status"><progress />${busy}</div>`}
    ${error && html`<div class="nu-error" role="alert">${error}</div>`}
    ${!data && error && html`<button class="nu-btn" onClick=${load}>Reintentar</button>`}
    ${data && !draft && html`<a class="nu-link" href="#/casa/tools/nutrition">${ico("pen")} Abrir diario</a>`}
  </main>`;
}
