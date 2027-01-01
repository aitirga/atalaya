import { html, useState, useRef, useEffect } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";

export const ico = (name) => html`<${Icon} name=${name} />`;
export const SLOTS = ["Desayuno", "Comida", "Merienda", "Cena", "Otro"];
export const SLOT_ICON = { Desayuno: "sun", Comida: "pot", Merienda: "plant", Cena: "moon", Otro: "layers" };
/** The moment of the day as pills, each with the icon the diary groups it under. */
export const SlotPills = ({ value, onChange, disabled = false }) =>
  html`<${Pills} className="nu-slots" label="Momento del día" value=${value} disabled=${disabled} onChange=${onChange}
    options=${SLOTS.map((s) => ({ value: s, label: s, icon: SLOT_ICON[s] }))}/>`;
export const fmt = (val, n = 0) => (val == null ? "—" : val.toLocaleString("es-ES", { maximumFractionDigits: n }));
export const delta = (x, unit = "") => (x == null ? "—" : (x > 0 ? "+" : "") + fmt(x, 1) + unit);
export const dateLabel = (day) => new Date(day + "T12:00").toLocaleDateString("es-ES", { day: "numeric", month: "short" });
/**
 * A typed number, whichever key the keyboard offers: "78,5", "78.5", " 78,5 kg" and "1.234,5" all read
 * as numbers (the last separator is the decimal one). Anything else is null.
 */
export function parseDecimal(text) {
  let s = String(text ?? "").replace(/[^\d.,-]/g, "");
  s = s.replace(/[.,](?=.*[.,])/g, "").replace(",", ".");
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(s)) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}
const decimalText = (v) => (v == null || v === "" ? "" : String(v).replace(".", ","));
/**
 * A number field as text with the decimal keypad: a type="number" field drops a comma on some
 * keyboards and a point on others, so the text the person types is kept as is and read here.
 */
export function DecimalInput({ value, onValue, inputRef, ...props }) {
  const [text, setText] = useState(() => decimalText(value));
  const last = useRef(value ?? null);
  useEffect(() => {
    if ((value ?? null) !== last.current) {
      last.current = value ?? null;
      setText(decimalText(value));
    }
  }, [value]);
  return html`<input ref=${inputRef} type="text" inputmode="decimal" autocomplete="off" autocorrect="off" spellcheck="false"
    ...${props} value=${text} onInput=${(e) => {
      const raw = e.currentTarget.value.replace(/[^\d.,-]/g, "");
      setText(raw);
      last.current = parseDecimal(raw);
      onValue(last.current);
    }}/>`;
}
export function Field({ label, value, onChange, type = "number", ...props }) {
  return html`<label class="nu-field">${label}${
    type === "number"
      ? html`<${DecimalInput} value=${value} onValue=${onChange} ...${props}/>`
      : html`<input type=${type} value=${value ?? ""} onInput=${(e) => onChange(e.target.value)} ...${props}/>`
  }</label>`;
}
/** Confirm destructive actions only. */
export function Remove({ row, save, busy }) {
  return (
    row.id &&
    html`<button type="button" class="nu-btn nu-delete" disabled=${busy}
    onClick=${() => {
      const what = row.scene ? "este bloque de medidas" : row.name || "este registro";
      if (confirm("¿Eliminar " + what + (row.day ? " del " + dateLabel(row.day) : "") + "?" + (row.scene ? " Las fotos privadas se conservan." : "")))
        save({ kind: "delete", id: row.id }, row.id.startsWith("apple-") ? null : row);
    }}>${ico("trash")}Eliminar</button>`
  );
}

let proxy = null;
/**
 * iOS opens the keyboard only for a focus inside the tap itself. Call this in the tap that opens a
 * search: a hidden field takes the focus until the real one mounts and calls takeFocus.
 */
export function primeKeyboard() {
  if (!matchMedia("(pointer: coarse)").matches) return;
  proxy?.remove();
  proxy = document.createElement("input");
  proxy.setAttribute("aria-hidden", "true");
  proxy.tabIndex = -1;
  Object.assign(proxy.style, { position: "fixed", top: "0", left: "0", width: "1px", height: "1px", opacity: "0", fontSize: "16px" });
  document.body.append(proxy);
  proxy.focus({ preventScroll: true });
  const mine = proxy;
  setTimeout(() => mine.remove(), 2000);
}
export function takeFocus(el) {
  el?.focus({ preventScroll: true });
  proxy?.remove();
  proxy = null;
}
export function Shortcuts({ show, evolution, hiddenWeight }) {
  return html`<div class="nu-shortcuts">
    <button class="nu-btn" onClick=${() => { primeKeyboard(); show("measure", "Peso"); }}>${ico("plus")} Peso</button>
    <button class="nu-btn" onClick=${() => show("body", "Escáner corporal")}>${ico("plus")} Medidas</button>
    ${evolution && html`<button class="nu-btn" onClick=${evolution}>${ico("pulse")} ${hiddenWeight ? "Tendencias" : "Evolución"}</button>`}
  </div>`;
}

export async function requestNutrition(person, action, params = {}, signal) {
  const body = JSON.stringify({ ...params, action, person });
  const resp = await fetch("api/nutrition", {
    method: "POST",
    cache: "no-store",
    keepalive: action === "autosave" && body.length < 16000,
    headers: { "Content-Type": "application/json" },
    body,
    signal,
  });
  if (!resp.ok) {
    const message = resp.status === 413 ? "Fotos demasiado grandes" : (await resp.text()).slice(0, 160);
    throw Object.assign(new Error(message || "Vuelve a abrir Nutrition"), { status: resp.status });
  }
  return resp.json();
}

async function decode(file) {
  try {
    return await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    // Safari can decode some camera formats in an <img> but not as an ImageBitmap.
    const image = new Image();
    try {
      image.src = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      await image.decode();
      return image;
    } catch {
      throw new Error("No se pudo leer la foto. Prueba con una imagen JPEG o PNG.");
    }
  }
}

export async function picture(file, limit = 1408) {
  const image = await decode(file);
  const canvas = document.createElement("canvas");
  // The WASM mask must have aligned rows, even for odd-width iPhone crops.
  const scale = Math.min(1, limit / Math.max(image.width, image.height));
  canvas.width = Math.max(16, Math.round((image.width * scale) / 16) * 16);
  canvas.height = Math.max(16, Math.round((image.height * scale) / 16) * 16);
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close?.();
  return canvas;
}

export function Photo({ title, onPick, image, busy, capture }) {
  const [error, set] = useState("");
  return html`<label class="nu-file">
    ${image ? html`<img src=${image} alt="" />` : ico("camera")}${title}
    <input type="file" accept="image/*" capture=${capture} disabled=${busy} onChange=${async (e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (file)
        try {
          set("");
          await onPick(file);
        } catch (err) {
          set(err.message || "Usa una foto JPG o PNG");
        }
    }}/>
    ${error && html`<span role="alert">${error}</span>`}
  </label>`;
}
