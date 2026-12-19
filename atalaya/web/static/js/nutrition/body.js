import { visibleDefinition, DEFINITION_VERSION } from "./definition.js";
import { useAutosave } from "./autosave.js";
import { html, useState, useRef, useEffect } from "../../vendor/preact-htm.js";
import { Physique, comparable } from "./physique.js";
import { scan, measure, sceneOf, labels, torsoEstimate } from "./geometry.js";
import { LiveCamera } from "./live-camera.js";
import { detectMirror } from "./mirror.js";
import { FrameEditor } from "./frame-editor.js";
import { fmt, delta, ico } from "./common.js";
import { PhotoStatus } from "./album.js";
import { Pills } from "../pills.js";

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
function Overlay({ view, lines, bands, previous, side }) {
  const { width: w, height: h } = view.canvas;
  const lastBands = side ? previous?.depths : previous?.sections;
  const size = Math.round(Math.max(w, h) * 0.03);
  return html`<div class="nu-overlay">
    <img src=${view.image} alt=${side ? "Perfil" : "Frontal"}/>
    <svg viewBox=${"0 0 " + w + " " + h}>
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
            old = !side && previous?.[k === "shoulder" ? "shoulderSpan" : k + "Width"];
          const left = Math.min(w - 2 * size, (a[0] + b[0]) / 2);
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
// Exclude distractions outside the frame without changing the mask coordinates.
function masked({ canvas, corners }) {
  if (!corners.length) return canvas;
  const copy = document.createElement("canvas");
  copy.width = canvas.width;
  copy.height = canvas.height;
  const ctx = copy.getContext("2d");
  ctx.fillStyle = "#777";
  ctx.fillRect(0, 0, copy.width, copy.height);
  ctx.beginPath();
  for (const [x, y] of corners) ctx.lineTo(x, y);
  ctx.closePath();
  ctx.clip();
  ctx.drawImage(canvas, 0, 0);
  return copy;
}

// The private photos this measurement was read from, by their album keys.
const photoKeys = (views) => {
  const photos = views.map((v) => v.key).filter(Boolean);
  return photos.length ? { photos } : {};
};

export function Body({ data, album, day, cfg, entries, api, editor }) {
  const [views, setViews] = useState([]),
    [camera, open] = useState(0);
  const [scene, choose] = useState(cfg.mirror2W && !cfg.mirror1W ? 2 : 1),
    [auto, found] = useState(null);
  const [results, set] = useState(null),
    [error, warn] = useState(""),
    [working, load] = useState(false);
  const [index, focus] = useState(0),
    worker = useRef(),
    closed = useRef(false);
  const autoSave = useAutosave({ api, editor, draft: results
    ? { day, kind: "measure", fingerprint: views[0].fp, ...results.values, ...photoKeys(views.slice(0, results.scans.length)) } : null });
  const view = views[index],
    paired = views.length === 2;
  const width = cfg["mirror" + scene + "W"],
    height = cfg["mirror" + scene + "H"];
  const rectified = !!(width && height && views.every((v) => v.corners.length));
  const top = () => document.querySelector(".nu-panel .panel-body")?.scrollTo(0, 0);
  useEffect(
    () => () => {
      closed.current = true;
      worker.current?.terminate();
    },
    [],
  );
  useEffect(top, [camera, results, working]);
  function take(canvas) {
    const image = canvas.toDataURL("image/jpeg", 0.9);
    const key = data.album ? album.keep(image, camera ? "perfil" : "frente") : null;
    const fp = fingerprint(canvas);
    if (!camera) {
      const match = sceneOf(fp, entries);
      found(match);
      if (match) choose(match);
    }
    const detected = detectMirror(canvas);
    const next = views.slice();
    next[camera] = { canvas, image, fp, detected, corners: detected || [], key };
    setViews(next);
    focus(camera);
    open(null);
    set(null);
    warn("");
  }
  function change(corners) {
    set(null);
    setViews(views.map((v, i) => (i === index ? { ...v, corners } : v)));
    warn("");
  }
  async function analyse() {
    load(true);
    warn("");
    const scans = [];
    let torsoCm =
      cfg.torsoCm || entries.find((x) => x.scene === scene && x.day <= day && x.torsoCm && !x.manualScale)?.torsoCm;
    try {
      if (!worker.current) worker.current = new Worker(new URL("static/js/nutrition/pose-worker.js", document.baseURI));
      const readView = async (i) => {
        focus(i);
        const v = views[i];
        const pose = await detect(worker.current, masked(v));
        torsoCm ||= torsoEstimate(pose);
        return scan(pose, torsoCm, !!i, rectified ? { width, height, corners: v.corners } : {});
      };
      const front = await readView(0);
      if (closed.current) return;
      scans.push(front);
      let dimensions = measure(front);
      if (paired) {
        try {
          const side = await readView(1);
          if (closed.current) return;
          dimensions = measure(front, side);
          scans.push(side);
        } catch (e) {
          worker.current?.terminate();
          worker.current = null;
          warn("Solo se ha medido el frente. Perfil · " + e.message);
        }
      }
      const values = {
        ...dimensions,
        definition: visibleDefinition(views[0].canvas, scans[0]),
        definitionV: DEFINITION_VERSION,
        scene,
        paired: scans.length === 2,
        torsoCm,
        manualScale: !!cfg.torsoCm,
        rectified,
        sections: scans[0].slices,
      };
      if (values.paired) {
        values.depths = scans[1].slices;
        values.length = (scans[0].length + scans[1].length) / 2;
      }
      const spreads = scans.flatMap((s) =>
        Object.entries(s.lines)
          .filter(([, v]) => v?.spread != null)
          .map(([k, v]) => ({ name: labels[k], value: v.spread })),
      );
      const history = entries
        .filter((x) => comparable(values, x) && x.day <= day)
        .sort((a, b) => a.day.localeCompare(b.day));
      set({ scans, values, previous: history.at(-1), history, unstable: spreads.sort((a, b) => b.value - a.value)[0] });
      focus(0);
    } catch (e) {
      worker.current?.terminate();
      worker.current = null;
      warn(e.message);
    } finally {
      load(false);
    }
  }
  if (camera !== null)
    return html`<${LiveCamera} side=${!!camera} kept=${data.album} take=${take} cancel=${views.length ? () => open(null) : null}/>`;
  if (working)
    return html`<div class="nu-reading" role="status"><img src=${view.image} alt=""/><i/>
    <strong>${index ? "Perfil" : "Frente"} · Analizando el torso…</strong></div>`;
  const { values, previous, history, unstable } = results || {};
  const current = results?.scans[index];
  const frame = view.corners.length > 0;
  const { width: w, height: h } = view.canvas;
  const inset = [
    [0.08 * w, 0.06 * h],
    [0.92 * w, 0.06 * h],
    [0.92 * w, 0.94 * h],
    [0.08 * w, 0.94 * h],
  ];
  return html`<div class="nu-stack nu-scan-review">
    <div class="nu-line nu-space">
      <div class="nu-switch">${["Frente", "Perfil"].map(
        (label, i) => html`<button aria-pressed=${index === i}
        onClick=${() => (views[i] ? focus(i) : open(i))}>${!views[i] ? "+ " : ""}${label}</button>`,
      )}</div>
      <button class="nu-link" onClick=${() => open(index)}>${ico("camera")} Repetir</button>
    </div>
    ${data.album && html`<${PhotoStatus} album=${album} paired=${paired}/>`}
    ${error && html`<div role="alert" class="nu-error">${error}
      ${results && html`<button class="nu-link" onClick=${() => open(1)}>Repetir solo el perfil</button>`}</div>`}
    ${
      !current
        ? html`
      <${FrameEditor} key=${index} view=${view} change=${change}/>
      <div class="nu-line nu-space nu-mirror-controls">
        <${Pills} label="Espejo" value=${scene} onChange=${(n) => { choose(Number(n)); set(null); }}
          options=${[1, 2].map((n) => ({ value: n, label: "Espejo " + n, hint: auto === n ? "Auto" : null }))}/>
        ${frame && html`<button class="nu-link" onClick=${() => change(view.detected || inset)}>Restablecer</button>`}
        <button class="nu-link" onClick=${() => change(frame ? [] : view.detected || inset)}>${frame ? "Sin marco" : "Ajustar marco"}</button>
      </div>
      <small>${
        frame
          ? (view.detected === view.corners ? "Marco detectado. " : "") +
            "Arrastra los puntos o los lados. " +
            (rectified
              ? "Se corregirá la perspectiva."
              : width
                ? "Para corregir la perspectiva ajusta las dos vistas."
                : "El marco aísla el reflejo. Añade sus medidas en ajustes para corregir la perspectiva.")
          : "Si falta algún borde, continúa sin marco. El torso debe verse completo."
      }</small>
      <div class="nu-stack nu-scan-actions">
        ${!paired && html`<button class="nu-btn primary" onClick=${() => open(1)}>${ico("camera")} Añadir perfil para perímetros</button>`}
        <button class=${"nu-btn " + (paired ? "primary" : "")} onClick=${analyse}>${ico("sparkles")} ${paired ? "Medir torso y volumen" : "Medir solo anchuras"}</button>
        ${
          paired &&
          html`<button class="nu-link" onClick=${() => {
            setViews(views.slice(0, 1));
            focus(0);
            warn("");
          }}>Usar solo el frente</button>`
        }
      </div>
      <small>Al medir se guardan automáticamente los resultados y una firma de color para reconocer el espejo.</small>
    `
        : html`
      ${autoSave.status}
      <${Overlay} view=${view} side=${!!index} lines=${results.scans[index].lines} bands=${results.scans[index].bands} previous=${previous}/>
      <div class="nu-line nu-space"><small>${index ? "Profundidad" : "Ancho"} · cm ${previous ? " · Anterior en ámbar" : ""}</small>
        <button class="nu-link" onClick=${() => set(null)}>Ajustar marco</button></div>
      ${!index && html`<small>${values.shoulderSpan
        ? "La línea superior une los centros estimados de ambos hombros. El brazo que sujeta el móvil queda fuera."
        : "Hombros sin medir. Baja el codo del móvil, relaja los hombros y mira de frente sin girar el tronco."}</small>`}
      ${current.held && html`<small>Se ha excluido el brazo levantado. Solo se mide el ancho del brazo libre si se distingue del torso.</small>`}
      ${
        current.blocked.length > 0 &&
        html`<div class="nu-inset"><strong>Posible cruce con el brazo o el móvil</strong>
        <p>${current.blocked.map((k) => labels[k]).join(" · ")}. Estos cortes se han omitido. Puedes repetir esta vista con el móvil más alto.</p></div>`
      }
      ${values.paired && !values.volume && html`<small>Faltan cortes claros para estimar el volumen. Las medidas sin contorno muestran solo la anchura frontal.</small>`}
      <div class="nu-scan-results">
        ${Object.keys(labels)
          .filter((k) => k !== "thigh")
          .map((k) => {
            const field = k === "shoulder" ? "shoulderSpan" : values[k] ? k : k + "Width";
            return html`<div class="nu-inset"><small>${labels[k]}${k === "shoulder" ? " · entre centros" : values[k] ? " · contorno" : " · ancho"}</small>
            <strong>${values[field] ? fmt(values[field], 1) + " cm" : "No visible"}</strong>
            ${previous?.[field] && values[field] && html`<small>${delta(values[field] - previous[field], " cm")}</small>`}</div>`;
          })}
        ${values.volume && html`<div class="nu-inset"><small>Volumen del tronco</small><strong>≈ ${fmt(values.volume, 1)} l</strong></div>`}
      </div>
      <small>${values.manualScale ? "Escala por medida personal." : "Escala estimada por IA. Puedes indicar la distancia hombro–cadera en ajustes."} Contrasta las medidas con cinta.</small>
      ${unstable && html`<small>Al variar los cortes, ${unstable.name.toLowerCase()} cambió hasta ${fmt(unstable.value, 1)} cm. No indica el error real. ${unstable.value > 1.5 ? "Repite si hay ropa suelta o bordes confusos." : ""}</small>`}
      ${values.definition == null && html`<small>Definición sin estimar. Despeja el pecho y el abdomen, y usa luz uniforme de frente.</small>`}
      <${Physique} row=${values} previous=${previous} history=${history}/>
    `
    }
  </div>`;
}
