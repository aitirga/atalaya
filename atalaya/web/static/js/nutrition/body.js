import { html, useState, useRef, useEffect } from "../../vendor/preact-htm.js";
import { Physique, comparable } from "./physique.js";
import { scan, measure, sceneOf, labels } from "./geometry.js";
import { Photo, picture, fmt, delta, ico } from "./common.js";

// Coarse colour samples from the left/right background, excluding the subject's central region.
function fingerprint(canvas) {
  const small = document.createElement("canvas");
  small.width = 10;
  small.height = 8;
  const ctx = small.getContext("2d");
  ctx.drawImage(canvas, 0, 0, 10, 8);
  const bytes = ctx.getImageData(0, 0, 10, 8).data;
  return Array.from({ length: 48 }, (_, i) => bytes[4 * (10 * Math.floor(i / 6) + (i % 6 < 3 ? 0 : 9)) + (i % 3)]);
}
async function detect(worker, canvas) {
  const image = await createImageBitmap(canvas);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new Error("Se agotó el tiempo del modelo local. Vuelve a abrir el escáner.")),
      45000,
    );
    worker.onerror = () => {
      clearTimeout(timer);
      reject(new Error("No se pudo abrir el modelo. Comprueba la instalación."));
    };
    worker.onmessage = ({ data }) => {
      clearTimeout(timer);
      if (data.error) reject(new Error(data.error));
      else resolve(data);
    };
    worker.postMessage(image, [image]);
  });
}
function Overlay({ view, lines, bands, previous, onCorner, calibrated, side }) {
  const { w, h } = view.pose;
  const lastBands = side ? previous?.depths : previous?.sections;
  const size = Math.round(h * 0.022);
  return html`<div class="nu-overlay">
    <img src=${view.image} alt=${side ? "Perfil" : "Frontal"}/>
    <svg viewBox=${"0 0 " + w + " " + h} onClick=${(e) => {
      if (!calibrated) return;
      const rect = e.currentTarget.getBoundingClientRect();
      onCorner([((e.clientX - rect.left) * w) / rect.width, ((e.clientY - rect.top) * h) / rect.height]);
    }}>
      ${view.corners.map(([x, y]) => html`<circle cx=${x} cy=${y} r=${size * 0.5} fill="#ffc177"/>`)}
      ${view.corners.length === 4 && html`<polygon points=${view.corners.map((c) => c.join(",")).join(" ")} fill="none" stroke="#ffc177" stroke-width="4"/>`}
      ${bands?.map(
        (b, i) =>
          b &&
          html`<g>
        <path d=${"M" + b.a.join(" ") + "L" + b.b.join(" ")} stroke="#68ffd5" stroke-width="2" opacity=".36"/>
        ${
          lastBands?.[i] &&
          [-1, 1].map(
            (s) => html`<circle cx=${(b.a[0] + b.b[0]) / 2 + (((s * (b.b[0] - b.a[0])) / 2) * lastBands[i]) / b.cm}
            cy=${b.a[1]} r="4" fill="#ffb356"/>`,
          )
        }
      </g>`,
      )}
      ${
        lines &&
        Object.entries(lines).map(([k, line]) => {
          if (!line) return null;
          const { a, b, cm } = line,
            old = !side && previous?.[k + "Width"];
          const left = k === "arm" || k === "thigh" ? Math.min(w - 4 * size, (a[0] + b[0]) / 2) : w / 2;
          const y = (a[1] + b[1]) / 2;
          return html`<g>
          ${
            old &&
            html`<path d=${"M" + a.join(" ") + "L" + b.join(" ")} stroke="#ffb356" stroke-width="7" stroke-dasharray="10 5"
            transform=${"translate(" + [(a[0] + b[0]) / 2, y] + ") scale(" + old / cm + ") translate(" + [-(a[0] + b[0]) / 2, -y] + ")"}/>`
          }
          <path d=${"M" + a.join(" ") + "L" + b.join(" ")} stroke="#4bffd3" stroke-width="5"/>
          ${[a, b].map(([x, y]) => html`<circle cx=${x} cy=${y} r="7" fill="#13243a" stroke="#4bffd3" stroke-width="4"/>`)}
          <text x=${left} y=${y - 9} text-anchor="middle" fill="white" font-size=${size} font-weight="700"
             style="paint-order:stroke;stroke:#0b2836;stroke-width:6">${fmt(cm, 1)}</text>
        </g>`;
        })
      }
    </svg>
  </div>`;
}
export function Body({ day, cfg, entries, busy, save, show }) {
  const [views, setViews] = useState([]),
    [scene, choose] = useState(1),
    [auto, found] = useState(null);
  const [results, set] = useState(null),
    [error, warn] = useState(""),
    [working, load] = useState(false);
  const [index, focus] = useState(0),
    worker = useRef();
  useEffect(
    () => () => {
      worker.current?.terminate();
    },
    [],
  );
  const add = async (i, file) => {
    load(true);
    warn("");
    set(null);
    try {
      const canvas = await picture(file, 1280);
      if (!worker.current) worker.current = new Worker(new URL("static/js/nutrition/pose-worker.js", document.baseURI));
      const pose = await detect(worker.current, canvas);
      const fp = fingerprint(canvas);
      if (!i) {
        const match = sceneOf(fp, entries);
        found(match);
        if (match) choose(match);
      }
      const next = views.slice(0, i);
      next[i] = { image: canvas.toDataURL("image/jpeg", 0.88), pose, fp, corners: [] };
      setViews(next);
      focus(i);
    } catch (e) {
      worker.current?.terminate();
      worker.current = null;
      warn(e.message);
    } finally {
      load(false);
    }
  };
  const width = cfg["mirror" + scene + "W"],
    height = cfg["mirror" + scene + "H"];
  const view = views[index];
  const mark = (point) => {
    set(null);
    setViews(views.map((v, i) => (i === index ? { ...v, corners: point ? [...v.corners.slice(0, 3), point] : [] } : v)));
  };
  const meta = {
    scene,
    paired: views.length === 2,
    stature: cfg.height,
    rectified: views.every((v) => v.corners.length === 4),
  };
  const previous = entries
    .filter((x) => comparable(meta, x) && x.day <= day)
    .sort((a, b) => a.day.localeCompare(b.day))
    .at(-1);
  function analyse() {
    try {
      if (views.some((v) => v.corners.length) && !meta.rectified)
        throw new Error("Marca las cuatro esquinas en cada vista o bórralas en ambas.");
      const scans = views.map((v, i) => scan(v.pose, cfg.height, i === 1, { width, height, corners: v.corners }));
      const values = { ...measure(...scans), ...meta, sections: scans[0].slices };
      if (scans.length === 2) {
        values.depths = scans[1].slices;
        values.length = (scans[0].length + scans[1].length) / 2;
      }
      const spreads = scans.flatMap((s) =>
        Object.entries(s.lines)
          .filter(([, v]) => v)
          .map(([k, v]) => ({ name: labels[k], value: v.spread })),
      );
      const unstable = spreads.sort((a, b) => b.value - a.value)[0];
      set({ scans, values, unstable });
      focus(0);
      warn("");
    } catch (e) {
      warn(e.message);
      set(null);
    }
  }
  if (!cfg.height)
    return html`<p>Falta tu altura para convertir los píxeles en centímetros.</p>
    <button class="nu-btn" onClick=${() => show("settings", "Mis objetivos", cfg)}>Indicar altura</button>`;
  return html`<small>Fotos solo en este dispositivo. Se guardan medidas y una firma de color del fondo para reconocer el lugar.</small>
    <details open=${!views.length}><summary>Cómo colocarte</summary>
      <p>Usa temporizador, cámara nivelada a la altura del ombligo y ropa ajustada. Deja margen sobre la cabeza y bajo los pies. Evita el gran angular.</p>
      <p>De frente, separa brazos y piernas. Para el perfil gira 90° sin cambiar de sitio y extiende los brazos al frente a la altura del hombro.</p></details>
    <div class="nu-fields">${[0, 1].map((i) =>
      i === 0 || views[0]
        ? html`<${Photo} busy=${working} title=${i ? "Perfil" : "Frontal"} image=${views[i]?.image}
        onPick=${(file) => add(i, file)}/>`
        : null,
    )}</div>
    ${working && html`<p role="status">Detectando postura y silueta…</p>`}
    ${error && html`<div role="alert" class="nu-error">${error}</div>`}
    ${
      views.length > 1 &&
      html`<button class="nu-link" disabled=${working} onClick=${() => {
        setViews(views.slice(0, 1));
        set(null);
        focus(0);
        warn("");
      }}>Quitar perfil</button>`
    }
    ${
      view &&
      html`<div class="nu-line nu-space">
       <select value=${scene} aria-label="Escenario" onChange=${(e) => {
         choose(Number(e.target.value));
         set(null);
         setViews(views.map((v) => ({ ...v, corners: [] })));
       }}>
         ${[1, 2].map((n) => html`<option value=${n}>Espejo ${n}${auto === n ? " · detectado" : ""}</option>`)}</select>
       ${views.length > 1 && html`<button class="nu-link" onClick=${() => focus(1 - index)}>Ver ${index ? "frontal" : "perfil"}</button>`}
    </div>
    ${
      width &&
      height &&
      html`<small>Opcional · toca las cuatro esquinas del espejo en cada vista desde arriba a la izquierda, en sentido horario.
       ${view.corners.length}/4 <button class="nu-link" onClick=${() => mark(null)}>Borrar</button></small>`
    }
    <${Overlay} view=${view} side=${!!index} calibrated=${!!(width && height)} lines=${results?.scans[index]?.lines} bands=${results?.scans[index]?.bands} previous=${previous} onCorner=${mark}/>
    ${
      !results
        ? html`<button class="nu-btn primary" disabled=${working} onClick=${analyse}>${ico("sparkles")} Calcular ${views.length === 1 ? "anchuras" : "perímetros y volumen"}</button>`
        : html`<small>Las líneas indican ${index ? "profundidad" : "anchura"} en cm. ${previous && (!index || previous.depths) ? "El ámbar marca el contorno anterior." : ""} Las cifras son estimaciones, sensibles a la postura y la ropa. Contrasta con cinta.</small>
       ${
         results.unstable &&
         html`<small>Al variar el umbral y la posición del corte, la mayor diferencia local fue de
         ${" " + fmt(results.unstable.value, 1) + " cm en " + results.unstable.name.toLowerCase() + ". "}
         ${results.unstable.value > 1.5 ? "Repite la toma si hay ropa suelta o bordes confusos. " : ""}
         Esta prueba no mide el error real.</small>`
       }
       ${Object.keys(labels).map((k) => {
         const v = results.values,
           field = v[k] ? k : k + "Width";
         return html`<div class="nu-line nu-space"><span>${labels[k]}${!v[k] && v[field] ? " · ancho" : ""}</span><b>${v[field] ? fmt(v[field], 1) + " cm" : "No visible"}</b>
         ${previous?.[field] && v[field] && html`<small>${delta(v[field] - previous[field], " cm")}</small>`}</div>`;
       })}
       ${results.values.volume && html`<strong>Tronco · ≈ ${fmt(results.values.volume, 1)} l</strong>`}
       <${Physique} row=${results.values} previous=${previous}/>
       <button class="nu-btn primary" disabled=${busy || working} onClick=${() =>
         save({ day, kind: "measure", fingerprint: views[0].fp, ...results.values })}>Guardar medidas sin fotos</button>`
    }`
    }`;
}
