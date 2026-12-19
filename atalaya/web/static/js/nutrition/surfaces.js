import { bands, drawTorso, palette } from "./torso.js";
import { labels } from "./geometry.js";
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";

// No 3D meshes, body photos or depth fields are required for the saved measurement history.
function plotPlate(ctx, grid, angle) {
  const values = atob(grid);
  const c = Math.cos(angle),
    s = Math.sin(angle);
  for (let i = 0; i < values.length; i++) {
    const x = ((i % 144) - 71.5) / 72,
      y = (((i / 144) | 0) - 71.5) / 72;
    if (x * x + y * y > 1) continue;
    const z = values.charCodeAt(i) / 500;
    const t = Math.min(1, z / 0.15);
    ctx.fillStyle = z < 0.004 ? "#73dcd742" : "hsl(" + (182 - t * 141) + " 86% " + (51 + 16 * t) + "%)";
    ctx.fillRect(320 + (x * c + y * s) * 247, 264 + (y * c - x * s) * 134 - z * 435, 3.2, 3.2);
  }
}

function plotTorso(ctx, widths, depths, angle) {
  const c = Math.cos(angle),
    s = Math.sin(angle);
  const scale = 414 / Math.max(...widths.filter(Boolean), ...depths.filter(Boolean), 1);
  // A missing band must leave a gap even when both its neighbours can be drawn.
  for (let i = 0; i < widths.length; i++) {
    if (!depths[i] || !widths[i]) continue;
    const y = 38 + i * 14;
    for (let a = 0; a < 360; a += 2) {
      const u = (widths[i] * Math.cos((a * Math.PI) / 180) * scale) / 2;
      const v = (depths[i] * Math.sin((a * Math.PI) / 180) * scale) / 2;
      const z = v * c - u * s;
      ctx.fillStyle = z < 0 ? "#70e7dc42" : "hsl(" + (174 - i * 2.4) + " 78% 69%)";
      ctx.fillRect(320 + u * c + v * s, y + z * 0.15, 4, 4);
    }
  }
}

export function Surface({ grid, widths, depths, torso, values, depthModel }) {
  const canvas = useRef(),
    origin = useRef(null);
  const [degrees, turn] = useState(-24),
    [sections, show] = useState(false),
    [active, select] = useState(-1);
  const plate = grid?.length === 27648;
  const count = widths?.filter((w, i) => w && depths?.[i]).length || 0;
  const model = torso && !sections;
  useEffect(() => {
    if (!canvas.current) return;
    const id = requestAnimationFrame(() => {
      const ctx = canvas.current?.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, 640, 420);
      const angle = (degrees * Math.PI) / 180;
      if (plate) plotPlate(ctx, grid, angle);
      else if (model) drawTorso(ctx, torso, angle, active);
      else plotTorso(ctx, widths, depths, angle);
    });
    return () => cancelAnimationFrame(id);
  }, [degrees, grid, widths, depths, torso, model, active]);
  if (!plate && !torso && count < 2) return null;
  const drag = (e) => {
    if (origin.current?.id !== e.pointerId) return;
    const dx = (e.clientX - origin.current.start) / canvas.current.clientWidth;
    turn(Math.round(((origin.current.angle + 540 - dx * 280) % 360) - 180));
  };
  return html`<section class="nu-surface">
    <div class="nu-line nu-space">
      <b>${plate ? "Relieve del plato" : "Torso en 3D"}</b>
      <small
        >${plate ? depthModel || "DA3" : model ? "SAM 3D Body" : count + " de " + widths.length + " cortes"}</small
      >
    </div>
    ${
      torso &&
      count > 1 &&
      html`<div class="nu-switch">
        <button type="button" aria-pressed=${!sections} onClick=${() => show(false)}>Malla</button>
        <button type="button" aria-pressed=${sections} onClick=${() => show(true)}>Secciones</button>
      </div>`
    }
    <canvas
      width="640"
      height="420"
      ref=${canvas}
      aria-label=${plate ? "Altura estimada de las porciones" : "Vista tridimensional del torso"}
      onPointerDown=${(e) => {
        origin.current = { id: e.pointerId, start: e.clientX, angle: degrees };
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove=${drag}
      onLostPointerCapture=${() => {
        origin.current = null;
      }}
    />
    <label class="nu-line"
      ><b>Girar</b
      ><input
        type="range"
        min="-180"
        max="180"
        value=${degrees}
        onInput=${(e) => turn(Number(e.target.value))}
      /><span>${degrees}°</span></label
    >
    ${
      model &&
      html`<div class="nu-levels">
        ${bands.map(
          ([key], i) =>
            html` <button type="button" aria-pressed=${active === i} onClick=${() => select(active === i ? -1 : i)}>
              <i style=${{ background: palette[i] }} />${labels[key]}
              <b>${values[key] ? values[key].toLocaleString("es-ES") + " cm" : "—"}</b>
            </button>`,
        )}
      </div>`
    }
    <small
      >${
        plate
          ? "Del azul al amarillo aumenta la altura sobre el plato."
          : model
            ? "Malla orientativa. Los perímetros proceden de las siluetas. El guion indica un corte sin confirmar."
            : "Cortes del pecho a la cadera. Los huecos indican secciones sin profundidad fiable."
      }</small
    >
  </section>`;
}
