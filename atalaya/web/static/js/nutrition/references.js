import { html, useState } from "../../vendor/preact-htm.js";
import { Field, fmt } from "./common.js";
import { names, profile, handDiameter } from "./places.js";

export function PlacePicker({ place, change, detected, settings = false }) {
  return html`<div class="nu-stack nu-places">
    <div class="nu-line nu-space">
      <b>${settings ? "Referencias por casa" : "Referencias"}</b>
      <small>${detected && detected !== "away" ? "Sugerencia · " + names[detected] : "Selección manual"}</small>
    </div>
    <div class="nu-switch" role="group" aria-label="Lugar de las medidas">
      ${Object.entries(names)
        .filter(([k]) => !settings || k !== "away")
        .map(
          ([k, v]) =>
            html` <button type="button" aria-pressed=${place === k} onClick=${() => place !== k && change(k)}>
              ${v}
            </button>`,
        )}
    </div>
    ${!settings && place === "away" && html`<small>Sin referencias de casa. Puedes elegir una o introducir la medida a mano.</small>`}
    ${place === "alegia" && detected === "alegia" && html`<small>Zona de Alegia, Gipuzkoa. Confirma que usas la vajilla o el espejo de allí.</small>`}
  </div>`;
}

function HandCheck({ photo, saved, diameter }) {
  const [length, setLength] = useState(saved || null),
    [points, mark] = useState([]);
  const r = photo.rim;
  const valid = r && r.ry / r.rx >= 0.9 && r.support >= 70;
  const estimate = handDiameter(r, points, length);
  function tap(e) {
    const box = e.currentTarget.getBoundingClientRect();
    const p = { x: (e.clientX - box.left) / box.width, y: (e.clientY - box.top) / box.height };
    mark(points.length === 2 ? [p] : [...points, p]);
  }
  return html`<details class="nu-hand">
    <summary>Contrastar con mi mano · opcional</summary>
    <div class="nu-stack">
      <small
        >Mano plana junto al plato, sin taparlo, a la altura del borde. Haz la foto desde arriba. Si analizas esta
        toma, se verá la mano.</small
      >
      ${
        valid
          ? html`
              <${Field}
                label="Muñeca a dedo corazón · cm"
                value=${length}
                onChange=${setLength}
                min="8"
                max="35"
                placeholder="Medida personal"
              />
              <small
                >${!points.length ? "1 · Toca el centro del pliegue de la muñeca." : points.length === 1 ? "2 · Toca la punta del dedo corazón." : "Toca de nuevo para repetir."}</small
              >
              <div class="nu-hand-map" onClick=${tap}>
                <img src=${photo.src} alt="Marca la muñeca y el dedo corazón en la foto cenital" />
                <svg viewBox=${"0 0 " + r.w + " " + r.h} preserveAspectRatio="none">
                  <ellipse
                    cx=${r.x}
                    cy=${r.y}
                    rx=${r.rx}
                    ry=${r.ry}
                    transform=${"rotate(" + r.angle + " " + r.x + " " + r.y + ")"}
                    fill="none"
                    stroke="#90ffda"
                    stroke-dasharray="4 3"
                  />
                  ${points.length === 2 && html`<line x1=${points[0].x * r.w} y1=${points[0].y * r.h} x2=${points[1].x * r.w} y2=${points[1].y * r.h} stroke="#ffc96b" stroke-width="2" />`}
                  ${points.map((p) => html`<circle cx=${p.x * r.w} cy=${p.y * r.h} r="4" fill="#ffc96b" stroke="#142327" />`)}
                </svg>
              </div>
              ${
                points.length === 2 &&
                html`<b role="status"
                  >${
                    estimate
                      ? "Diámetro orientativo · " +
                        fmt(estimate, 1) +
                        " cm" +
                        (diameter ? " · Diferencia de " + fmt(Math.abs(estimate - diameter), 1) + " cm" : "")
                      : "Comprueba la longitud de tu mano y los dos puntos."
                  }</b
                >`
              }
              <small
                >Solo sirve para comparar. Se mantiene el diámetro que indiques. Puedes guardar tu medida en
                Ajustes.</small
              >
            `
          : html`<small>Hace falta una vista más cenital con el borde completo y bien definido.</small>`
      }
    </div>
  </details>`;
}

export function PlateScale({ diameter, set, data, photo, place, change }) {
  const { plate, plates = [] } = profile(data, place);
  const diameters = [...new Set([plate, ...plates].filter(Boolean))];
  return html`<div class="nu-stack">
    <${PlacePicker} place=${place} change=${change} detected=${data.place} />
    ${
      diameters.length
        ? html`<div class="nu-diameters">
            ${diameters.map(
              (n) =>
                html`<button
                  type="button"
                  class="nu-btn"
                  aria-pressed=${diameter === n}
                  onClick=${() => set(diameter === n ? null : n)}
                >
                  Ø ${fmt(n, 1)} cm
                </button>`,
            )}
          </div>`
        : place !== "away" && html`<small>Guarda los diámetros de ${names[place]} en Ajustes de Nutrition.</small>`
    }
    <${Field}
      label="Diámetro exterior del plato · cm"
      value=${diameter}
      min="5"
      max="80"
      placeholder="Opcional"
      onChange=${set}
    />
    <${HandCheck} photo=${photo} saved=${data.handCm} diameter=${diameter} />
  </div>`;
}
