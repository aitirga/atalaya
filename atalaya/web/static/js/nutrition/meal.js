import { when } from "./photo-info.js";
import { names } from "./places.js";
import { PlateScale } from "./references.js";
import { PlateView, previewOf } from "./plate-view.js";
import { applyShares, gramsOf, linkParts } from "./plate-grams.js";
import { mealAnalysis, WorkerChoice } from "./precision.js";
import { mealSweep, replaceView } from "./sweep.js";
import { captureKey, useAutosave, validMeal } from "./autosave.js";
import { html, useState, useEffect, useRef } from "../../vendor/preact-htm.js";
import { Field, Remove, ico, fmt, primeKeyboard, takeFocus, SlotPills } from "./common.js";
import { descriptive, slotOf } from "./portions.js";
import { Portion, measure } from "./portion-ui.js";
import { LiveCamera } from "./live-camera.js";
import { ScanButton } from "./scanner.js";
import { nutrients, recentFoods, sum } from "./model.js";
import { mealPhoto, photoRequest } from "./plate.js";
import { toast } from "../store.js";

/**
 * One field for everything: a food from the catalog, a barcode (typed or scanned), or a whole meal
 * in words for the AI («una cena con 50 piezas de sushi y un poco de yakisoba»).
 */
/** Before typing: the foods of late and one's dishes, one tap each. */
function QuickPicks({ data, add, addAll, energy }) {
  const [taken, take] = useState([]);
  const foods = recentFoods(data?.entries);
  const dishes = [...(data?.entries || []).filter((r) => r.kind === "recipe").reverse(), ...(data?.recipes || [])].slice(0, 8);
  if (!foods.length && !dishes.length) return html`<p class="nu-hint">Escribe un alimento, escanea su código o describe la comida entera.</p>`;
  return html`<div class="nu-picks">
    ${foods.length > 0 && html`<div class="nu-picks-row"><small>${ico("repeat")} Recientes</small><div class="nu-chips">
      ${foods.map(
        (p) => html`<button type="button" class=${"nu-chip" + (taken.includes(p.name) ? " taken" : "")} onClick=${() => {
          add(p, true);
          take([...taken, p.name]);
        }}>${ico(taken.includes(p.name) ? "check" : "plus")}<span>${p.name}</span><small>${fmt(p.grams)} ${measure(p)}</small></button>`,
      )}</div></div>`}
    ${dishes.length > 0 && addAll && html`<div class="nu-picks-row"><small>${ico("pot")} Mis platos</small><div class="nu-chips">
      ${dishes.map(
        (m) => html`<button type="button" class="nu-chip dish" onClick=${() => {
          addAll(m.parts, m.name);
        }}>${ico("plus")}<span>${m.name}</span>${energy && html`<small>${fmt(nutrients(m.parts).kcal)} kcal</small>`}</button>`,
      )}</div></div>`}
  </div>`;
}

export function Search({ api, add, addAll, energy, data, describe, busy }) {
  const [term, type] = useState(""),
    [results, set] = useState(null),
    [error, warn] = useState("");
  const field = useRef(),
    scanned = useRef(null);
  useEffect(() => takeFocus(field.current), []);
  const text = term.trim(),
    ai = !!data?.ai && !!describe,
    long = descriptive(text);
  // A sentence does not match the catalog word by word; only the AI reads it.
  const lookup = !(ai && long && (text.split(/\s+/).length > 4 || text.length > 60));
  useEffect(() => {
    let live = true;
    set(null);
    warn("");
    if (!lookup || !text) return;
    const id = setTimeout(
      async () => {
        if (/^\d+$/.test(text) && !/^\d{8,14}$/.test(text)) {
          warn("Escribe entre 8 y 14 dígitos");
          return;
        }
        try {
          const r = await api("search", { term: text.slice(0, 150) });
          if (!live) return;
          set(r.items);
          // A scanned product goes straight into the meal.
          if (scanned.current === text) {
            scanned.current = null;
            if (r.items.length) {
              add(r.items[0]);
              toast("Añadido · " + r.items[0].name);
            } else warn("Open Food Facts no conoce este código. Añade la etiqueta a mano.");
          }
        } catch (e) {
          if (live) warn(e.message);
        }
      },
      term && !scanned.current ? 350 : 0,
    );
    return () => {
      clearTimeout(id);
      live = false;
    };
  }, [term, lookup]);
  const ask = () => describe(text);
  const submit = (e) => {
    e.preventDefault();
    if (ai && long) ask();
    else if (results?.length === 1) add(results[0]);
  };
  const aiButton =
    ai &&
    text &&
    !/^\d+$/.test(text) &&
    (long || (results && !results.length)) &&
    html`<button type="button" class="nu-item nu-ai" disabled=${busy} onClick=${ask}>
      <span class="nu-badge">${ico("sparkles")}</span>
      <span><strong>Calcular con IA</strong><small>«${text.length > 70 ? text.slice(0, 70) + "…" : text}»</small></span>${ico("chevron")}</button>`;
  return html`<form class="nu-searchbar" onSubmit=${submit} role="search">
      <input ref=${field} type="search" enterkeyhint=${ai && long ? "go" : "search"} aria-label="Buscar alimento o describir la comida" maxLength=${ai ? 1000 : 150}
        placeholder=${ai ? "Busca o describe tu comida" : "Arroz cocido o código de barras"} value=${term}
        onInput=${(e) => type(e.target.value)}/>
      ${term && html`<button type="button" class="nu-clear" aria-label="Borrar" onClick=${() => (type(""), takeFocus(field.current))}>${ico("x")}</button>`}
      <${ScanButton} onClose=${() => takeFocus(field.current)} onError=${warn}
        onCode=${(code) => {
          scanned.current = code;
          type(code);
        }}/>
    </form>
    <div class="nu-results">
      ${aiButton}
      ${
        error
          ? html`<p class="nu-hint">${error}</p>`
          : !text
            ? html`<${QuickPicks} data=${data} add=${add} addAll=${addAll} energy=${energy}/>`
            : !lookup
            ? ""
            : !results
              ? html`<p class="nu-hint">Buscando…</p>`
              : !results.length
                ? !aiButton &&
                  html`<p class="nu-hint">Sin coincidencias. ${ai ? "Describe la comida con más palabras o añádela a mano." : "Añade la etiqueta a mano."}</p>`
                : results.map(
                    (p) => html`<button class="nu-item" onClick=${() => add(p)}><span><strong>${p.name}</strong>
      <small>${p.source}${energy ? " · " + fmt(p.kcal) + " kcal / 100 g" : ""}</small></span>${ico("plus")}</button>`,
                  )
      }
    </div>
    <small class="nu-credit"><a target="_blank" rel="noopener noreferrer" href="https://fdc.nal.usda.gov/">USDA</a> · también en inglés. Códigos en <a target="_blank" rel="noopener noreferrer" href="https://world.openfoodfacts.org/">Open Food Facts</a> (ODbL).${ai ? " Las descripciones se envían a OpenAI al calcular." : ""}</small>`;
}

function Vision({ data, analyse, busy }) {
  const [text, set] = useState(""),
    [photos, setPhotos] = useState([]),
    [place, locate] = useState(data.place || "away"),
    [gpu, enable] = useState(true),
    [stage, notify] = useState(""),
    [camera, open] = useState(0),
    [diameter, change] = useState(null);
  const accept = (next) => {
    setPhotos(next);
    open(null);
  };
  const collect = (frames) => accept(mealSweep(frames, mealPhoto));
  if (camera !== null)
    return html`<${LiveCamera} food sequence=${!photos.length && collect} side=${camera === 1}
      sweep=${!camera && data.ai && collect}
      take=${(canvas) => accept(replaceView(photos,camera,mealPhoto(canvas)))}
      cancel=${() => open(null)}/>`;
  return html`<div class="nu-inset nu-stack">
    <div class="nu-fields">
    <button class="nu-file" onClick=${() => open(0)}>${photos[0] ? html`<img src=${photos[0].src} alt=""/>` : ico("camera")} Desde arriba</button>
    ${photos[0] && html`<button class="nu-file" onClick=${() => open(1)}>${photos[1] ? html`<img src=${photos[1].src} alt=""/>` : ico("camera")} De lado</button>`}</div>
    ${
      photos.length > 0 &&
      html`<small>${photos[0].extra?.length ? (2 + photos[0].extra.length) + " tomas · " : ""}Incluye el borde completo para contrastar el volumen.</small>
     <${PlateScale} diameter=${diameter} set=${change} data=${data} photo=${photos[0]} place=${place} change=${(next)=>{locate(next); change(null);}}/>
     ${data.worker && html`<${WorkerChoice} enabled=${gpu} change=${enable} busy=${busy}/>`}
     ${busy && stage && html`<small role="status">${stage}</small>`}`
    }
    ${
      data.ai
        ? html`<textarea placeholder="Ej. dos tostadas, medio aguacate y una cucharadita de aceite" maxLength=1000 value=${text} onInput=${(e) => set(e.target.value)}/>
    <small>Al analizar se envían hasta dos fotos sin metadatos y el texto a OpenAI. ${data.album ? "Tu diario privado guarda copias comprimidas con fecha, hora y ubicación si están disponibles." : "Las imágenes no se archivan."} El resultado se guarda solo y puedes ajustar las porciones.</small>
    <button class="nu-btn" disabled=${busy || !(text.trim() || photos.length)}
      onClick=${() => analyse(photoRequest(photos, text, diameter, data.album), data.worker && gpu, notify)}>${ico("sparkles")} Analizar plato</button>`
        : html`<p>Para interpretar fotos o descripciones activa la IA de Atalaya con la clave de OpenAI en la configuración del servidor. Puedes usar el catálogo y el registro manual sin conexión a la IA.</p>`
    }
  </div>`;
}

function Ingredient({ p, edit, remove, energy, locked }) {
  const fields = { kcal: "kcal", protein: "Proteína", carbs: "Hidratos", fat: "Grasas" };
  const kcal = energy && p.kcal != null ? (p.kcal * (p.grams || 0)) / 100 : null;
  return html`<div class="nu-inset nu-ingredient">
    <div class="nu-ing-head">
      <input class="nu-ing-name" aria-label="Ingrediente" placeholder="Alimento" value=${p.name} onInput=${(e) => edit({ name: e.target.value })}/>
      <span class="nu-ing-total"><b>${fmt(p.grams, 1)} ${measure(p)}</b>${kcal != null && html`<small>${fmt(kcal)} kcal</small>`}</span>
      <button class="nu-icon" aria-label="Quitar ingrediente" disabled=${locked} onClick=${remove}>${ico("x")}</button>
    </div>
    <${Portion} food=${p} set=${(grams) => edit({ grams })}/>
    <details class="nu-exact"><summary>Ajustar a mano · ${p.source}${p.low != null ? " · " + fmt(p.low) + "–" + fmt(p.high) + " g aprox." : ""}${p.ml ? " · ≈ " + p.ml + " ml" : ""}${p.method ? " · " + p.method : ""}</summary>
      <div class="nu-fields"><${Field} label="Cantidad · g" value=${p.grams} min=.1 onChange=${(v) => edit({ grams: v })}/>
      ${energy && html`<${Field} label="kcal / 100 g" value=${p.kcal} min=0 onChange=${(v) => edit({ kcal: v })}/>`}</div>
    ${
      energy &&
      html`<div class="nu-fields">
      ${["protein", "carbs", "fat"].map((k) => html`<${Field} label=${fields[k] + " · g / 100 g"} value=${p[k]} onChange=${(v) => edit({ [k]: v })}/>`)}</div>`
    }</details>
  </div>`;
}

function Recipe({ dish, edit, register, data, busy, task, api, energy }) {
  const [factor, set] = useState(1),
    [sent, count] = useState(0);
  const parts = dish.parts.map((p) => ({ ...p, grams: Math.round(p.grams * factor * 10) / 10 }));
  const lines = parts.map((p) => fmt(p.grams, 1) + " g " + p.name);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText([dish.name, ...lines, dish.steps || ""].join("\n"));
      toast("Receta copiada");
    } catch {
      toast("Selecciona la receta para copiarla");
    }
  };
  return html`<${Field} label="Raciones" value=${factor} min=.1 max=20 onChange=${(v) => {
    set(v);
    count(0);
  }}/>
    <ul>${lines.map((line) => html`<li>${line}</li>`)}</ul>
    <p class="nu-steps">${dish.steps || "Sin instrucciones"}</p>
    <button class="nu-btn primary" disabled=${busy || factor <= 0 || factor > 20} onClick=${() => register(parts)}>Registrar${energy ? " · " + fmt(nutrients(parts).kcal) + " kcal" : ""}</button>
    <div class="nu-inset nu-stack"><h3>${ico("thermomix")} Thermomix</h3>
      <small>Copia los pasos en «Recetas creadas» de Cookidoo o abre la receta asociada para sincronizar en la máquina.</small>
      <div class="nu-line"><button class="nu-btn" onClick=${copy}>${ico("copy")} Copiar</button>
      <a class="nu-btn" href=${dish.cookidoo || "https://cookidoo.es/foundation/es-ES/articles/learn-about-importing-recipes"} target="_blank" rel="noopener noreferrer">Cookidoo ${ico("external")}</a></div>
      ${
        data.shopping &&
        html`<button class="nu-btn" disabled=${busy || sent === lines.length || !factor || factor > 20}
        onClick=${() =>
          task(
            () => api("shopping", { items: lines.slice(sent) }),
            (r) => {
              count(sent + r.added);
              toast(
                r.added + sent < lines.length
                  ? "Envío incompleto. Revisa Compras adicionales."
                  : data.demo
                    ? "Envío simulado"
                    : "Ingredientes enviados a la lista compartida",
              );
            },
          )}>
        ${ico("cart")} ${sent === lines.length ? "Lista actualizada" : "Añadir a Compras adicionales"} (${sent}/${lines.length})</button>`
      }
    </div>
    <button class="nu-link" onClick=${edit}>${ico("pen")}${dish.id ? "Editar plato" : "Crear mi versión"}</button>`;
}
export const slot = () => {
  const h = new Date().getHours();
  return h < 11 ? "Desayuno" : h < 16 ? "Comida" : h < 20 ? "Merienda" : "Cena";
};
function MealPhotos({ photos }) {
  const [index, select] = useState(0);
  const src = (key) => "api/nutrition/meal-photos/" + encodeURIComponent(key);
  const [open, toggle] = useState(false), [info, setInfo] = useState(null);
  const key = photos[index] || photos[0];
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    fetch(src(key)+"/info", {cache:"no-store", signal:controller.signal})
      .then(r=>r.ok ? r.json() : null)
      .then(data=>{ if (!controller.signal.aborted) setInfo({key,data}); })
      .catch(()=>{ if (!controller.signal.aborted) setInfo({key,data:null}); });
    return () => controller.abort();
  }, [open,key]);
  const details = info?.key===key && info.data;
  return html`<details class="nu-dish-album" onToggle=${e=>toggle(e.currentTarget.open)}>
    <summary>${photos.length===1 ? "Foto del plato" : "Fotos del plato · " + photos.length}</summary>
    <img src=${src(photos[index] || photos[0])} alt="Foto de la comida" loading="lazy"/>
    ${details && html`<div class="nu-photo-info">
      <b>${details.taken ? "Captura · " + when(details.taken) : "Registro · " + when(details.registered)}</b>
      <small>${names[details.place] || (details.latitude!=null ? "Ubicación" : "Sin ubicación")}
        ${details.latitude!=null && " · " + details.latitude.toFixed(5) + ", " + details.longitude.toFixed(5)}
        ${details.accuracy!=null && " · ±" + Math.round(details.accuracy) + " m"}</small>
      <small>${details.source==="file" ? "Archivo importado" : "Cámara"}${details.locationSource==="presence" ? " · Ubicación aproximada de Home Assistant" : details.locationSource==="exif" ? " · GPS de la foto" : ""}</small>
    </div>`}
    ${photos.length>1 && html`<div class="nu-line">
      ${photos.map((key,i)=>html`<button type="button" aria-label=${"Ver foto " + (i+1)}
        aria-pressed=${i===index} onClick=${()=>select(i)}><img src=${src(key)} loading="lazy" alt=""/></button>`)}
    </div>`}
  </details>`;
}

export function Meal({ row, data, api, energy, task, save, busy, day, editor, show }) {
  const [preview, display] = useState(null);
  const [dish, set] = useState({ name: "", slot: slot(), parts: [], ...row }),
    [mode, choose] = useState(row.mode || (row.id ? "" : "search"));
  const template = row.kind === "recipe",
    end = useRef();
  const patch = (p) => set((v) => ({ ...v, ...p }));
  // `stay` keeps the search open, so several recent foods go in one after another.
  const add = (p, stay = false) => {
    const { id, ...food } = p;
    set((v) => ({ ...v, parts: [...v.parts, food], name: v.name || food.name }));
    if (stay) return;
    choose("");
    requestAnimationFrame(() => end.current?.scrollIntoView({ block: "nearest" }));
  };
  // A whole dish of «Mis platos» at once, its name too when the meal has none.
  const addAll = (parts, name) => {
    set((v) => ({ ...v, parts: [...v.parts, ...parts.map(({ id, ...p }) => p)], name: v.name || name }));
    choose("");
    requestAnimationFrame(() => end.current?.scrollIntoView({ block: "nearest" }));
  };
  const record = {
    ...dish, name: dish.name.trim() || dish.parts[0]?.name, day, kind: template ? "recipe" : "meal",
  };
  const valid = validMeal(record, energy);
  const auto = useAutosave({
    api, editor, id: row.id, draft: valid ? record : null, skipInitial: !row.copy,
  });
  const remove = (i) => {
    if (dish.parts.length === 1 && auto.id) {
      if (confirm("Es el último ingrediente. ¿Eliminar también " + record.name + "?"))
        save({ kind: "delete", id: auto.id }, { ...record, id: auto.id });
    } else if (confirm("¿Quitar " + (dish.parts[i].name || "este ingrediente") + "?")) {
      patch({ parts: dish.parts.filter((_, j) => i !== j) });
    }
  };
  // A meal in words: the AI drafts the ingredients and the words name the moment of the day.
  const describe = (text) =>
    task(
      () => api("analyse", { text }),
      ({ draft }) => {
        set((v) => ({
          ...v,
          note: draft.note,
          name: v.name || draft.name,
          slot: slotOf(text) || v.slot,
          parts: [...v.parts, ...draft.parts],
        }));
        choose("");
        requestAnimationFrame(() => end.current?.scrollIntoView({ block: "nearest" }));
      },
    );
  const search = () => {
    primeKeyboard();
    choose("search");
  };
  if (mode === "view")
    return html`<${Recipe} dish=${dish} edit=${() => choose("")} data=${data} api=${api} energy=${energy}
    busy=${busy} task=${task} register=${(parts) => save({ name: dish.name, day, slot: dish.slot, parts, kind: "meal" })}/>`;
  const totals = energy ? nutrients(dish.parts) : null;
  return html`<div class="nu-line nu-options">
    <button class="nu-btn" aria-pressed=${mode === "search"} onClick=${search}>${ico("search")} Buscar</button>
    <button class="nu-btn" aria-pressed=${mode === "photo"} onClick=${() => choose("photo")}>${ico("camera")} Foto</button>
    <button class="nu-btn" onClick=${() => add({ name: "", grams: 100, source: "Manual" })}>${ico("pen")} Manual</button></div>
    ${dish.parts.length > 0 && auto.status}
    ${data.album && !template && dish.mealPhotos?.length > 0 && auto.id && !auto.saving && !auto.error &&
      html`<${MealPhotos} photos=${dish.mealPhotos}/>`}
    ${mode === "search" && html`<${Search} api=${api} energy=${energy} add=${add} addAll=${addAll} data=${data} describe=${describe} busy=${busy}/>`}
    ${
      mode === "photo" &&
      html`<${Vision} data=${data} busy=${busy} analyse=${(params, gpu, notify) =>
        task(
          () => mealAnalysis(api, params, gpu, notify),
          (result) => {
            const { draft } = result;
            const seen = previewOf(result, params.photos[0] && "data:image/jpeg;base64,"+params.photos[0], params.diameter);
            const shown = seen && { ...seen, token: captureKey() };
            display(shown);
            set((v) => ({ ...v, ...draft, parts: [...v.parts, ...linkParts(draft.parts, shown, shown?.token)],
              ...(!template && draft.mealPhotos ? {mealPhotos:[...(v.mealPhotos || []),...draft.mealPhotos]} : {}) }));
            choose("");
          },
        )}/>`
    }
    ${preview && html`<${PlateView} preview=${preview} grams=${gramsOf(dish.parts, preview.token)}
      change=${(shares, regions) => set((v) => ({ ...v, parts: applyShares(v.parts, preview.token, regions, shares) }))}/>`}
    ${dish.note && html`<p class="nu-inset">${dish.note}</p>`}
    <${Field} type="text" label="Nombre del plato" placeholder=${dish.parts[0]?.name || "Ej. Ensalada de verano"} value=${dish.name} onChange=${(name) => patch({ name })}/>
    ${
      !template &&
      html`<${SlotPills} value=${dish.slot} onChange=${(slot) => patch({ slot })}/>`
    }
    ${dish.parts.map(
      (p, i) => html`<${Ingredient} p=${p} energy=${energy}
       edit=${(v) => patch({ parts: dish.parts.map((it, j) => (i !== j ? it : { ...it, ...v, ...(!("grams" in v) ? { source: "Manual" } : {}) })) })}
       locked=${busy || (dish.parts.length === 1 && (auto.saving || auto.error))} remove=${() => remove(i)}/>`,
    )}
    <div class="nu-line nu-space" ref=${end}><button class="nu-link" onClick=${(e) => {
      search();
      e.target.closest(".panel-body").scrollTop = 0;
    }}>${ico("plus")} Ingrediente</button>
     <b>${energy ? fmt(totals.kcal) + " kcal" : fmt(sum(dish.parts, "grams")) + " g"}</b></div>
    ${!template && valid && html`<button class="nu-link" disabled=${busy || auto.saving || !!auto.error}
      onClick=${() => show("meal", "Mi plato", { kind: "recipe", name: record.name, parts: record.parts, copy: true, mode: "edit" })}>
      ${ico("plus")} Copiar a mis platos</button>`}
    ${
      template &&
      html`<label class="nu-field">Preparación de una ración<textarea value=${dish.steps || ""} onInput=${(e) => patch({ steps: e.target.value })}/></label>
       <${Field} label="Enlace a receta de Cookidoo España" type="url" placeholder="https://cookidoo.es/recipes/…" value=${dish.cookidoo} onChange=${(cookidoo) => patch({ cookidoo })}/>`
    }
    ${energy && dish.parts.some((p) => p.low != null) && html`<small>Rango inicial orientativo · ${fmt(nutrients(dish.parts.map((p) => ({ ...p, grams: p.low ?? p.grams }))).kcal)}–${fmt(nutrients(dish.parts.map((p) => ({ ...p, grams: p.high ?? p.grams }))).kcal)} kcal. Las salsas y el aceite pueden cambiar el resultado.</small>`}
    ${dish.parts.length > 0 && html`<${Remove} row=${{ ...record, id: auto.id }} busy=${busy || auto.saving || !!auto.error} save=${save}/>`}`;
}
