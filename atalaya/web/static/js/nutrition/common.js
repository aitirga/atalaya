import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";

export const ico = (name) => html`<${Icon} name=${name} />`;
export const fmt = (val, n = 0) => (val == null ? "—" : val.toLocaleString("es-ES", { maximumFractionDigits: n }));
export const delta = (x, unit = "") => (x == null ? "—" : (x > 0 ? "+" : "") + fmt(x, 1) + unit);
export const dateLabel = (day) => new Date(day + "T12:00").toLocaleDateString("es-ES", { day: "numeric", month: "short" });
export const asNum = (e) => (e.target.value === "" ? null : Number(e.target.value));
export function Field({ label, value, onChange, type = "number", ...props }) {
  return html`<label class="nu-field">${label}<input type=${type} step=${type === "number" ? "any" : undefined}
    inputmode=${type === "number" ? "decimal" : undefined} value=${value ?? ""}
    onInput=${(e) => onChange(type === "number" ? asNum(e) : e.target.value)} ...${props}/></label>`;
}
export function Remove({ row, save, busy }) {
  const [confirm, set] = useState(false);
  return (
    row.id &&
    html`<button type="button" class="nu-btn nu-delete" disabled=${busy}
    onClick=${() => (confirm ? save({ kind: "delete", id: row.id }) : set(true))}>${ico("trash")}${confirm ? "Confirmar borrado" : "Eliminar"}</button>`
  );
}
export async function picture(file, limit = 1408) {
  const image = await createImageBitmap(file, { imageOrientation: "from-image" });
  const canvas = document.createElement("canvas");
  // The WASM mask must have aligned rows, even for odd-width iPhone crops.
  const scale = Math.min(1, limit / Math.max(image.width, image.height));
  canvas.width = Math.max(16, Math.round((image.width * scale) / 16) * 16);
  canvas.height = Math.max(16, Math.round((image.height * scale) / 16) * 16);
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  return canvas;
}

export function Photo({ title, onPick, image, busy }) {
  const [error, set] = useState("");
  return html`<label class="nu-file">
    ${image ? html`<img src=${image} alt="" />` : ico("camera")}${title}
    <input type="file" accept="image/*" disabled=${busy} onChange=${async (e) => {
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
