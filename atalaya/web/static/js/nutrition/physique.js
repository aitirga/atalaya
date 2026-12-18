import { html } from "../../vendor/preact-htm.js";
import { fmt, delta, dateLabel } from "./common.js";

export function comparable(a, b) {
  return a.scene === b.scene && a.stature === b.stature && a.rectified === b.rectified && a.paired === b.paired;
}

// Relative shape from segmented sections. Describe the external contour, not body composition.
export function describeShape(row, previous) {
  const messages = [];
  const { chestWidth: chest, waistWidth: waist, bellyWidth: belly, hipWidth: hip } = row;
  if (chest && waist && hip) {
    const difference = 100 * (chest / hip - 1);
    messages.push(
      Math.abs(difference) < 5
        ? "Pecho y cadera tienen un ancho frontal similar."
        : (difference > 0 ? "El pecho es un " : "La cadera es un ") +
            fmt(100 * (Math.max(chest, hip) / Math.min(chest, hip) - 1)) +
            " % más " +
            (difference > 0 ? "ancho que la cadera." : "ancha que el pecho."),
    );
    const taper = 100 * (1 - waist / ((chest + hip) / 2));
    messages.push(
      Math.abs(taper) < 4
        ? "El torso mantiene una anchura bastante uniforme."
        : "La cintura es un " +
            fmt(Math.abs(taper)) +
            " % más " +
            (taper > 0 ? "estrecha" : "ancha") +
            " que la media de pecho y cadera.",
    );
  }
  if (waist && belly) {
    const d = belly - waist;
    messages.push(
      Math.abs(d) < 1
        ? "El abdomen y la cintura tienen anchuras próximas."
        : "El abdomen mide " + fmt(Math.abs(d), 1) + " cm " + (d > 0 ? "más" : "menos") + " de ancho que la cintura.",
    );
  }
  if (previous) {
    const changes = [
      ["chestWidth", "pecho"],
      ["waistWidth", "cintura"],
      ["bellyWidth", "abdomen"],
      ["hipWidth", "cadera"],
    ]
      .filter(([k]) => row[k] && previous[k])
      .map(([k, label]) => ({ label, cm: row[k] - previous[k] }))
      .sort((a, b) => Math.abs(b.cm) - Math.abs(a.cm));
    if (changes.length) {
      const max = changes[0];
      messages.push(
        "Desde el " +
          dateLabel(previous.day) +
          ", la mayor diferencia frontal está en " +
          max.label +
          " (" +
          delta(max.cm, " cm") +
          "). Comprueba si se repite con la misma postura.",
      );
    }
  }
  return messages;
}

function silhouette(samples) {
  const points = samples.map((v, i) => [v, i]).filter(([v]) => v);
  const coords = (sign) => points.map(([v, i]) => [85 + sign * v * 1.6, 12 + i * 4.9].join(","));
  return [...coords(-1), ...coords(1).reverse()].join(" ");
}

export function Physique({ row, previous }) {
  if (!row?.scene) return null;
  const messages = describeShape(row, previous);
  const samples = row.sections?.filter(Boolean).length || 0;
  return html`<div class="nu-inset nu-stack">
    <strong>Lectura del físico · Espejo ${row.scene}</strong>
    ${
      samples >= 20 &&
      html`<svg viewBox="0 0 170 142" style="height:156px;width:100%" role="img" aria-label="Secciones frontales del pecho a la cadera">
      <polygon points=${silhouette(row.sections)} fill="#3ec69b24" stroke="var(--ok)" stroke-width="1.5"/>
      ${row.sections.map((v, i) => v && html`<path d=${"M" + (85 - v * 1.6) + " " + (12 + i * 4.9) + "h" + v * 3.2} stroke="var(--ok)" opacity=".34"/>`)}
      ${previous?.sections && html`<polygon points=${silhouette(previous.sections)} fill="none" stroke="#dc9232" stroke-width="1.5" stroke-dasharray="4 2"/>`}
    </svg>`
    }
    <small>${samples} de 25 secciones frontales · ${row.rectified ? "Perspectiva corregida" : "Escala por altura"}${previous ? " · Anterior en ámbar" : ""}</small>
    ${messages.map((msg) => html`<p>${msg}</p>`)}
    ${row.waist && row.hip && html`<small>Relación cintura / cadera · ${fmt(row.waist / row.hip, 2)} por perímetro</small>`}
    <small>${!previous ? "Primera referencia comparable. " : ""}La ropa, el giro y la respiración cambian el contorno. Una foto no mide fuerza, grasa ni masa muscular.</small>
  </div>`;
}
