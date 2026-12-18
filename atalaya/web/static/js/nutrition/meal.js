import { html, useState, useEffect, useRef } from "../../vendor/preact-htm.js";
import { Field, Remove, Photo, ico, picture, fmt } from "./common.js";
import { nutrients, sum } from "./model.js";
import { mealPhoto, photoRequest } from "./plate.js";
import { toast } from "../store.js";

export function Search({ api, add, energy }) {
  const [term, type] = useState(""),
    [results, set] = useState(null),
    [error, warn] = useState("");
  useEffect(() => {
    let live = true;
    set(null);
    warn("");
    const text = term.trim();
    const id = setTimeout(
      async () => {
        if (/^\d+$/.test(text) && !/^\d{8,14}$/.test(text)) {
          warn("Escribe entre 8 y 14 dígitos");
          return;
        }
        try {
          const r = await api("search", { term: text });
          if (live) set(r.items);
        } catch (e) {
          if (live) warn(e.message);
        }
      },
      term ? 350 : 0,
    );
    return () => {
      clearTimeout(id);
      live = false;
    };
  }, [term]);
  return html`<input type="search" aria-label="Buscar alimento" placeholder="Arroz cocido o código de barras" value=${term} onInput=${(e) => type(e.target.value)}/>
    <small><a target="_blank" rel="noopener noreferrer" href="https://fdc.nal.usda.gov/">USDA</a> · También puedes buscar en inglés. Los códigos se consultan en <a target="_blank" rel="noopener noreferrer" href="https://world.openfoodfacts.org/">Open Food Facts</a> (ODbL).</small>
    <div class="nu-results">${
      error ||
      (!results
        ? "Buscando…"
        : !results.length
          ? "Sin coincidencias. Añade la etiqueta a mano."
          : results.map(
              (p) => html`<button class="nu-item" onClick=${() => add(p)}><span><strong>${p.name}</strong>
      <small>${p.source}${energy ? " · " + fmt(p.kcal) + " kcal / 100 g" : ""}</small></span>${ico("plus")}</button>`,
            ))
    }</div>`;
}

export function PlateScale({ diameter, set, saved }) {
  return html`<div><${Field} label="Diámetro exterior del plato · cm" value=${diameter} min=5 max=80 placeholder="Opcional" onChange=${set}/>
    ${
      saved &&
      html`<button type="button" class="nu-link" onClick=${() => set(diameter === saved ? null : saved)}>
      ${ico(diameter === saved ? "x" : "check")}${diameter === saved ? "Quitar medida" : "Usar mi plato · " + fmt(saved, 1) + " cm"}</button>`
    }</div>`;
}

function Vision({ data, analyse, busy }) {
  const [text, set] = useState(""),
    [photos, setPhotos] = useState([]),
    [diameter, change] = useState(null);
  const pick = async (i, file) => {
    const canvas = await picture(file, 1152);
    const next = photos.slice();
    next[i] = mealPhoto(canvas);
    setPhotos(next);
  };
  return html`<div class="nu-inset nu-stack">
    ${
      data.ai
        ? html`<div class="nu-fields">
    <${Photo} title="Desde arriba" image=${photos[0]?.src} onPick=${(f) => pick(0, f)}/>
    ${photos[0] && html`<${Photo} title="De lado" image=${photos[1]?.src} onPick=${(f) => pick(1, f)}/>`}</div>
    ${
      photos.length > 0 &&
      html`<small>Incluye el borde completo en ambas vistas para contrastar el volumen.</small>
     <${PlateScale} diameter=${diameter} set=${change} saved=${data.plate}/>`
    }
    <textarea placeholder="Ej. dos tostadas, medio aguacate y una cucharadita de aceite" maxLength=1000 value=${text} onInput=${(e) => set(e.target.value)}/>
    <small>Al analizar se envían las fotos sin metadatos y el texto a OpenAI. Atalaya no guarda los archivos. Revisa las porciones antes de registrar.</small>
    <button class="nu-btn" disabled=${busy || !(text.trim() || photos.length)}
      onClick=${() => analyse(photoRequest(photos, text, diameter))}>${ico("sparkles")} Analizar plato</button>`
        : html`<p>Para interpretar fotos o descripciones activa la IA de Atalaya con la clave de OpenAI en la configuración del servidor. Puedes usar el catálogo y el registro manual sin conexión a la IA.</p>`
    }
  </div>`;
}

function Ingredient({ p, index, edit, remove, energy }) {
  const fields = { kcal: "kcal", protein: "Proteína", carbs: "Hidratos", fat: "Grasas" };
  return html`<div class="nu-inset nu-stack">
    <div class="nu-line"><input aria-label="Ingrediente" placeholder="Alimento" value=${p.name} onInput=${(e) => edit({ name: e.target.value })}/>
      <button class="nu-icon" aria-label="Quitar ingrediente" onClick=${remove}>${ico("x")}</button></div>
    <div class="nu-fields"><${Field} label="Cantidad · g" value=${p.grams} min=.1 onChange=${(v) => edit({ grams: v })}/>
      ${energy && html`<${Field} label="kcal / 100 g" value=${p.kcal} min=0 onChange=${(v) => edit({ kcal: v })}/>`}</div>
    <small>${p.source}${p.low != null ? " · " + fmt(p.low) + "–" + fmt(p.high) + " g aprox." : ""}${p.ml ? " · ≈ " + p.ml + " ml" : ""}</small>
    ${
      energy &&
      html`<details><summary>Macros por 100 g</summary><div class="nu-fields">
      ${["protein", "carbs", "fat"].map((k) => html`<${Field} label=${fields[k] + " · g"} value=${p[k]} onChange=${(v) => edit({ [k]: v })}/>`)}</div></details>`
    }
  </div>`;
}

function Recipe({ dish, edit, register, data, busy, task, api, energy }) {
  const [factor, set] = useState(1),
    [sent, count] = useState(0),
    [confirm, ask] = useState(false);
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
    ask(false);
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
          !confirm
            ? ask(true)
            : task(
                () => api("shopping", { items: lines.slice(sent) }),
                (r) => {
                  count(sent + r.added);
                  ask(false);
                  toast(
                    r.added + sent < lines.length
                      ? "Envío incompleto. Revisa Compras adicionales."
                      : data.demo
                        ? "Envío simulado"
                        : "Ingredientes enviados",
                  );
                },
              )}>
        ${ico("cart")} ${sent === lines.length ? "Lista actualizada" : confirm ? "Confirmar compra compartida" : "Añadir a Compras adicionales"} (${sent}/${lines.length})</button>`
      }
    </div>
    <button class="nu-link" onClick=${edit}>${ico("pen")}${dish.id ? "Editar plato" : "Crear mi versión"}</button>`;
}
export const slot = () => {
  const h = new Date().getHours();
  return h < 11 ? "Desayuno" : h < 16 ? "Comida" : h < 20 ? "Merienda" : "Cena";
};
export function Meal({ row, data, api, energy, task, save, busy, day, ...props }) {
  const [dish, set] = useState({ name: "", slot: slot(), parts: [], ...row }),
    [mode, choose] = useState(row.mode || (row.id ? "" : "search"));
  const [template, keep] = useState(row.kind === "recipe"),
    end = useRef();
  const patch = (p) => set((v) => ({ ...v, ...p }));
  const add = (p) => {
    patch({ parts: [...dish.parts, p], name: dish.name || p.name });
    choose("");
    requestAnimationFrame(() => end.current?.scrollIntoView({ block: "nearest" }));
  };
  const submit = (parts, recipe) =>
    save({
      ...dish,
      name: dish.name.trim() || parts[0]?.name,
      parts,
      day,
      kind: recipe ? "recipe" : "meal",
      id: recipe === (row.kind === "recipe") ? row.id : undefined,
    });
  if (mode === "view")
    return html`<${Recipe} dish=${dish} edit=${() => choose("")} data=${data} api=${api} energy=${energy}
    busy=${busy} task=${task} register=${(parts) => submit(parts, false)}/>`;
  const valid =
    dish.parts.length > 0 && dish.parts.every((p) => p.name.trim() && p.grams > 0 && (!energy || p.kcal != null));
  const totals = energy ? nutrients(dish.parts) : null;
  return html`<div class="nu-line nu-options">
    <button class="nu-btn" aria-pressed=${mode === "search"} onClick=${() => choose("search")}>${ico("search")} Buscar</button>
    <button class="nu-btn" aria-pressed=${mode === "photo"} onClick=${() => choose("photo")}>${ico("camera")} Foto o texto</button>
    <button class="nu-btn" onClick=${() => add({ name: "", grams: 100, source: "Manual" })}>${ico("pen")} Manual</button></div>
    ${mode === "search" && html`<${Search} api=${api} energy=${energy} add=${add}/>`}
    ${
      mode === "photo" &&
      html`<${Vision} data=${data} busy=${busy} analyse=${(params) =>
        task(
          () => api("analyse", params),
          ({ draft }) => {
            patch({ ...draft, parts: [...dish.parts, ...draft.parts] });
            choose("");
          },
        )}/>`
    }
    ${dish.note && html`<p class="nu-inset">${dish.note}</p>`}
    <${Field} type="text" label="Nombre del plato" placeholder=${dish.parts[0]?.name || "Ej. Ensalada de verano"} value=${dish.name} onChange=${(name) => patch({ name })}/>
    ${
      !template &&
      html`<select aria-label="Momento del día" value=${dish.slot} onChange=${(e) => patch({ slot: e.target.value })}>
      ${["Desayuno", "Comida", "Merienda", "Cena", "Otro"].map((s) => html`<option value=${s}>${s}</option>`)}</select>`
    }
    ${dish.parts.map(
      (p, i) => html`<${Ingredient} p=${p} index=${i} energy=${energy}
       edit=${(v) => patch({ parts: dish.parts.map((it, j) => (i !== j ? it : { ...it, ...v, ...(!("grams" in v) ? { source: "Manual" } : {}) })) })}
       remove=${() => patch({ parts: dish.parts.filter((_, j) => i !== j) })}/>`,
    )}
    <div class="nu-line nu-space" ref=${end}><button class="nu-link" onClick=${(e) => {
      choose("search");
      e.target.closest(".panel-body").scrollTop = 0;
    }}>${ico("plus")} Ingrediente</button>
     <b>${energy ? fmt(totals.kcal) + " kcal" : fmt(sum(dish.parts, "grams")) + " g"}</b></div>
    ${row.kind !== "recipe" && html`<label class="nu-check"><input type="checkbox" checked=${template} onChange=${(e) => keep(e.target.checked)}/> Guardar como plato reutilizable</label>`}
    ${
      template &&
      html`<label class="nu-field">Preparación de una ración<textarea value=${dish.steps || ""} onInput=${(e) => patch({ steps: e.target.value })}/></label>
       <${Field} label="Enlace a receta de Cookidoo España" type="url" placeholder="https://cookidoo.es/recipes/…" value=${dish.cookidoo} onChange=${(cookidoo) => patch({ cookidoo })}/>`
    }
    ${energy && dish.parts.some((p) => p.low != null) && html`<small>Rango inicial orientativo · ${fmt(nutrients(dish.parts.map((p) => ({ ...p, grams: p.low ?? p.grams }))).kcal)}–${fmt(nutrients(dish.parts.map((p) => ({ ...p, grams: p.high ?? p.grams }))).kcal)} kcal. Las salsas y el aceite pueden cambiar el resultado.</small>`}
    <button class="nu-btn primary" disabled=${busy || !valid} onClick=${() => submit(dish.parts, template)}>${template ? "Guardar plato" : "Guardar comida"}</button>
    <${Remove} row=${row} busy=${busy} save=${save}/>`;
}
