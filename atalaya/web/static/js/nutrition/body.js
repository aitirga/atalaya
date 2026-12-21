import { PlacePicker } from "./references.js";
import { names, profile, samePlace } from "./places.js";
import { parseTorso } from "./torso.js";
import { Surface } from "./surfaces.js";
import { matchMesh, measureTurn, reference } from "./turn.js";
import { WorkerChoice, precise, refineMask } from "./precision.js";
import { visibleDefinition, DEFINITION_VERSION } from "./definition.js";
import { useAutosave, captureKey } from "./autosave.js";
import { html, useState, useRef, useEffect } from "../../vendor/preact-htm.js";
import { Physique, comparable } from "./physique.js";
import { sceneOf, labels } from "./geometry.js";
import { LiveCamera } from "./live-camera.js";
import { detectMirror, plausibleFrame } from "./mirror.js";
import { FrameEditor } from "./frame-editor.js";
import { fmt, delta, ico, Field } from "./common.js";
import { MeasuredPhoto, scanPhotos, photoLines } from "./album.js";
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
function Overlay({ view, scan, previous, side, values }) {
  const { w, h, bands, lines } = scan;
  const lastBands = side ? previous?.depths : previous?.sections;
  return html`<${MeasuredPhoto} src=${view.image} row=${values} lines=${photoLines(scan)} side=${side}>
    <svg viewBox=${"0 0 " + w + " " + h} aria-hidden="true">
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
      ${!side && previous && Object.entries(lines).map(([k, line]) => {
        const old = previous[k === "shoulder" ? "shoulderSpan" : k + "Width"];
        if (!line || !old) return null;
        const { a, b, cm } = line, x = (a[0] + b[0]) / 2, y = (a[1] + b[1]) / 2;
        return html`<path d=${"M" + a.join(" ") + "L" + b.join(" ")} stroke="#ffb356" stroke-width="7" stroke-dasharray="10 5"
          transform=${`translate(${x} ${y}) scale(${old / cm}) translate(${-x} ${-y})`}/>`;
      })}
    </svg>
  </${MeasuredPhoto}>`;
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

export function Body({ data, day, cfg, entries, api, editor }) {
  const [views, setViews] = useState([]),
    [camera, open] = useState(0);
  const [place, locate] = useState(data.place || "away");
  const refs = profile(cfg,place);
  const localScans = place === "away" ? [] : entries.filter((row) => samePlace(row,place));
  const [scene, choose] = useState(refs.mirror2W && !refs.mirror1W ? 2 : 1),
    [auto, found] = useState(null);
  const [gpu, enable] = useState(false), [stage, notify] = useState(""), [extra, retain] = useState([]);
  const pending = useRef();
  const [personal, calibrate] = useState(cfg.torsoCm || null);
  const [results, set] = useState(null),
    [error, warn] = useState(""),
    [working, load] = useState(false);
  const [index, focus] = useState(0),
    worker = useRef(),
    closed = useRef(false);
  const autoSave = useAutosave({ api, editor, draft: results
    ? { day, kind: "measure", fingerprint: results.used[0].fp, ...results.values, ...scanPhotos(results.used, results.scans) } : null });
  const view = results?.used[index] || views[index],
    paired = views.length >= 2;
  const width = refs["mirror" + scene + "W"],
    height = refs["mirror" + scene + "H"];
  const rectified = views.every((v) => plausibleFrame(v.corners, width, height));
  const top = () => document.querySelector(".nu-panel .panel-body")?.scrollTo(0, 0);
  useEffect(
    () => () => {
      closed.current = true;
      pending.current?.abort();
      worker.current?.terminate();
    },
    [],
  );
  useEffect(top, [camera, results, working]);
  function prepare(canvas) {
    const image = canvas.toDataURL("image/jpeg", .88);
    const key = data.album ? captureKey() : null;
    const fp = fingerprint(canvas);
    const detected = detectMirror(canvas);
    return { canvas, image, fp, detected, corners: detected || [], key };
  }
  function take(canvas, series, angles) {
    const next = views.slice();
    next[camera] = prepare(canvas);
    if (!camera) {
      const match = sceneOf(next[0].fp, localScans);
      found(match);
      if (match) choose(match);
    }
    if (angles) next.splice(1, next.length, ...series.slice(1).map(prepare));
    else if (series) next.splice(1, next.length, prepare(series.at(-1)));
    retain(angles ?? (series ? series.slice(1, -1) : []));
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
    notify("Buscando los contornos…");
    pending.current = new AbortController();
    try {
      if (!worker.current) worker.current = new Worker(new URL("static/js/nutrition/pose-worker.js", document.baseURI));
      const all = [views[0], ...extra.map(prepare), ...views.slice(1)];
      const correct = rectified && all.every((v) => plausibleFrame(v.corners, width, height));
      if (personal != null && !(personal >= 25 && personal <= 85)) throw new Error("Indica de 25 a 85 cm o deja la referencia vacía.");
      const frames = [];
      for (const [i, v] of all.entries()) {
        if (closed.current) return;
        notify("Analizando vista " + (i + 1) + " de " + all.length + "…");
        // An automatic frame that fails calibration must never crop away the torso.
        const useFrame = v.detected !== v.corners || correct;
        const canvas = useFrame ? masked(v) : v.canvas;
        try {
          const pose = await detect(worker.current, canvas);
          frames.push({ index: i, pose, canvas, calibration: correct ? { width, height, corners: v.corners } : {} });
        } catch (e) {
          if ((!extra.length || views.length === 3) && !i) throw e;
          if (e.message.includes("agotó")) throw e;
        }
      }
      if (closed.current || !frames.length) throw new Error("No se pudo aislar el torso. Repite con más luz.");
      const prior = localScans
        .filter((x) => x.scene === scene && x.day <= day && x.torsoCm && !x.manualScale)
        .sort((a, b) => a.day.localeCompare(b.day)).at(-1)?.torsoCm;
      const torsoCm = reference(frames.map((f) => f.pose), personal, prior);
      const basis = personal ? "Medida personal" : prior && torsoCm === prior ? "Estimación anterior" : "Estimación de pose";
      let refined = 0, matched = 0;
      if (gpu && data.worker && data.album) {
        const points = frames.map(({ pose: { points: p } }) => [.3, .6, .85].map((t) =>
          ["x", "y"].map((k) => Math.max(.001, Math.min(.999,
            ((1-t)*(p[11][k]+p[12][k]) + t*(p[23][k]+p[24][k])) / 2)))));
        try {
          const input = { preview: true, frames: frames.map((f) => f.canvas.toDataURL("image/jpeg", .80).split(",")[1]), points };
          const result = await precise(api, "body", input, notify, pending.current.signal);
          if (closed.current) return;
          for (const [i, f] of frames.entries()) {
            if (refineMask(f.pose, result.masks?.[i])) refined++;
            f.pose.mesh = matchMesh(f.pose, result.mesh?.[i]);
            if (f.pose.mesh) {
              matched++;
              if (f.index <= 1) f.torso = parseTorso(result.mesh[i].torso);
            }
          }
        } catch (e) {
          if (closed.current || [401,403,409].includes(e.status)) throw e;
        }
      }
      const fit = measureTurn(frames, torsoCm, all.length, views.length === 3);
      const torso = frames.find((f) => f.index === fit.used[0]).torso;
      const { scans, dimensions } = fit;
      const used = fit.used.map((i) => all[i]);
      if (paired && scans.length < 2) warn("Frente medido. Gira un poco más y despeja el costado para medir perímetros.");
      if (views.length === 3 && scans.length === 2) warn("Solo un perfil fue fiable. Se ha usado junto al frente.");
      // A rejected profile must not remain selectable as an analysed view.
      setViews(used);
      retain([]);
      const values = {
        ...dimensions,
        definition: visibleDefinition(used[0].canvas, scans[0]),
        scanV: 2,
        samples: fit.views || 1,
        definitionV: DEFINITION_VERSION,
        scene,
        place,
        paired: scans.length >= 2,
        torsoCm,
        manualScale: !!personal,
        rectified: correct,
        sections: scans[0].slices,
      };
      if (values.paired) {
        values.depths = fit.depths;
        values.length = fit.length;
      }
      const spreads = scans.flatMap((s) =>
        Object.entries(s.lines)
          .filter(([, v]) => v?.spread != null)
          .map(([k, v]) => ({ name: labels[k], value: v.spread })),
      );
      const history = entries
        .filter((x) => (!autoSave.id || x.id !== autoSave.id) && comparable(values, x) && x.day <= day)
        .sort((a, b) => a.day.localeCompare(b.day));
      set({ scans, values, used, fit, refined, matched, torso, basis, previous: history.at(-1), history, unstable: spreads.sort((a, b) => b.value - a.value)[0] });
      focus(0);
    } catch (e) {
      worker.current?.terminate();
      worker.current = null;
      warn(e.message);
    } finally {
      load(false);
    }
  }
  if (camera !== null) {
    const collect = (frames, angles) => take(frames[0], frames, angles);
    return html`<${LiveCamera} sequence=${!views.length && collect} side=${!!camera}
      sweep=${!camera && collect} kept=${data.album} take=${take} cancel=${views.length ? () => open(null) : null}/>`;
  }
  if (working)
    return html`<div class="nu-reading" role="status"><img src=${view.image} alt=""/><i/>
    <strong>${stage}</strong></div>`;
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
      <div class="nu-switch">${(views.length === 3 ? ["Frente", "Perfil 1", "Perfil 2"] : ["Frente", "Perfil"]).map(
        (label, i) => html`<button aria-pressed=${index === i}
        onClick=${() => (views[i] ? focus(i) : open(i))}>${!views[i] ? "+ " : ""}${label}</button>`,
      )}</div>
      <button class="nu-link" onClick=${() => open(index)}>${ico("camera")} Repetir</button>
    </div>
    ${data.album && !results && html`<small>Solo se guardarán las fotos que se usen al medir.</small>`}
    ${error && html`<div role="alert" class="nu-error">${error}
      ${results && html`<button class="nu-link" onClick=${() => open(views.length)}>Repetir solo el perfil</button>`}</div>`}
    ${
      !current
        ? html`
      <${PlacePicker} place=${place} detected=${data.place} change=${(next)=>{
        const local=profile(cfg,next);
        const match=next==="away" ? null : sceneOf(views[0].fp,entries.filter((r)=>samePlace(r,next)));
        locate(next);
        found(match);
        choose(match || (local.mirror2W && !local.mirror1W ? 2 : 1));
        set(null);
      }}/>
      <${FrameEditor} key=${index} view=${view} change=${change}/>
      <div class="nu-line nu-space nu-mirror-controls">
        ${place!=="away" && html`<${Pills} label="Espejo" value=${scene} onChange=${(n) => { choose(Number(n)); set(null); }}
          options=${[1, 2].map((n) => ({ value: n, label: "Espejo " + n, hint: auto === n ? "Auto" : null }))}/>`}
        ${frame && html`<button class="nu-link" onClick=${() => change(view.detected || inset)}>Restablecer</button>`}
        <button class="nu-link" onClick=${() => change(frame ? [] : view.detected || inset)}>${frame ? "Sin marco" : "Ajustar marco"}</button>
      </div>
      ${width && height && html`<small>${names[place]} · Espejo ${scene} · ${width} × ${height} cm</small>`}
      <small>${
        frame
          ? (view.detected === view.corners ? "Marco detectado. " : "") +
            "Arrastra los puntos o los lados. " +
            (rectified
              ? "Se corregirá la perspectiva si el marco coincide en las vistas."
              : width
                ? "Comprueba que el marco coincide con tu espejo en ambas vistas."
                : "Sin medidas del espejo, solo se recorta si ajustas el marco a mano.")
          : "Con un solo borde puedes medir. La escala se obtiene del torso. Solo se corrige la perspectiva con las cuatro esquinas."
      }</small>
      ${extra.length > 0 && html`<small>Giro · ${extra.length + views.length} vistas. Los ángulos intermedios ayudan a calcular la profundidad y se descartan tras medir.</small>`}
      <div class="nu-inset nu-stack">
        <${Field} label="Hombro a cadera · cm" value=${personal} onChange=${calibrate} min=25 max=85 placeholder="Estimar con la pose"/>
        <small>Mide en línea recta del centro del hombro a la articulación de la cadera del mismo lado. Esta referencia se aplica a la captura. Puedes guardarla en Ajustes.</small>
        <small>${rectified ? "Marco compatible con el espejo de " + width + " × " + height + " cm." :
          "Puedes seguir sin marco."} El espejo ayuda con la perspectiva. La escala depende de tu torso.</small>
      </div>
      ${data.worker && data.album && html`<${WorkerChoice} body enabled=${gpu} change=${enable}/>`}
      <div class="nu-stack nu-scan-actions">
        ${!paired && html`<button class="nu-btn primary" onClick=${() => open(1)}>${ico("camera")} Añadir perfil para perímetros</button>`}
        <button class=${"nu-btn " + (paired ? "primary" : "")} onClick=${analyse}>${ico("sparkles")} ${paired ? "Medir torso y volumen" : "Medir solo anchuras"}</button>
        ${
          paired &&
          html`<button class="nu-link" onClick=${() => {
            retain([]);
            setViews(views.slice(0, 1));
            set(null);
            focus(0);
            warn("");
          }}>Usar solo el frente</button>`
        }
      </div>
      <small>Al medir se guardan automáticamente los resultados y una firma de color para reconocer el espejo.</small>
    `
        : html`
      ${autoSave.status}
      <div class="nu-vision-meta"><b>${names[place]} · ${results.basis} · ${fmt(values.torsoCm,1)} cm</b>
      <small>${values.rectified ? "Perspectiva corregida con el espejo" : "Sin corrección del espejo"} · ${values.manualScale ? "Referencia de cinta" : "Escala aproximada"}</small></div>
      ${(results.torso || values.paired) && html`<${Surface} torso=${results.torso} values=${values} widths=${values.sections} depths=${values.depths}/>`}
      ${gpu && html`<small>${results.refined ? "SAM 2.1 · Silueta contrastada en " + results.refined + " vistas." : "Sin máscara fiable del PC. Se utilizó el modelo del dispositivo."}</small>`}
      ${results.matched > 0 && html`<small>SAM 3D Body · Hombros y cadera coinciden en ${results.matched} vistas.</small>`}
      ${values.paired && html`<small>Giro compensado · ${values.samples} vistas.${" "}
        ${results.fit.repeated ? "Dispersión máxima de la profundidad entre vistas aceptadas · " + fmt(results.fit.spread, 1) + " cm." : "Sin repeticiones suficientes para medir la dispersión."}</small>`}
      ${results.fit.single?.length > 0 && html`<small>Un solo ángulo útil para estimar la profundidad de ${results.fit.single.map((key) => labels[key].toLowerCase()).join(", ")}. Repite el giro para contrastarla.</small>`}
      ${data.album && autoSave.id && !autoSave.error && !autoSave.saving &&
        html`<small>${views.length === 3 ? "Frente y dos perfiles guardados" : values.paired ? "Frente y perfil guardados" : "Solo el frente guardado"} en el historial privado.</small>`}
      <${Overlay} view=${view} side=${!!index} scan=${current} values=${values} previous=${previous}/>
      <div class="nu-line nu-space"><small>${previous ? "Anterior en ámbar" : ""}</small>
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
