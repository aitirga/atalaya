import { html, useRef, useState } from "../../vendor/preact-htm.js";
import { moveFrame } from "./mirror.js";

const names = [
  "superior izquierda",
  "superior derecha",
  "inferior derecha",
  "inferior izquierda",
  "superior",
  "derecho",
  "inferior",
  "izquierdo",
];

export function FrameEditor({ view, change }) {
  const {
    corners,
    image,
    canvas: { width: w, height: h },
  } = view;
  const drag = useRef(null);
  const [active, highlight] = useState(null);
  const handles = corners.concat(
    corners.map(([x, y], i) => {
      const [a, b] = corners[(i + 1) % 4];
      return [(x + a) / 2, (y + b) / 2];
    }),
  );
  function start(e, i) {
    if (!e.isPrimary || e.button !== 0) return;
    const rect = e.currentTarget.parentElement.getBoundingClientRect();
    drag.current = { i, rect, corners, x: e.clientX, y: e.clientY, id: e.pointerId };
    e.currentTarget.setPointerCapture(e.pointerId);
    highlight(i);
  }
  function move(e) {
    const d = drag.current;
    if (d?.id !== e.pointerId) return;
    change(
      moveFrame(d.corners, d.i, ((e.clientX - d.x) * w) / d.rect.width, ((e.clientY - d.y) * h) / d.rect.height, w, h),
    );
  }
  function end(e) {
    if (drag.current?.id !== e.pointerId) return;
    drag.current = null;
    highlight(null);
  }
  const tip = handles[active];
  return html`<div class="nu-mirror">
    <img alt="Ajuste del espejo" src=${image} draggable="false"/>
    ${
      corners.length > 0 &&
      html`<svg viewBox=${"0 0 " + w + " " + h}>
      <path fill="#06162cb0" fill-rule="evenodd" d=${"M0 0H" + w + "V" + h + "H0Z M" + corners.map((p) => p.join(" ")).join("L") + "Z"}/>
      <polygon points=${corners.map((p) => p.join(",")).join(" ")} stroke="#7fffea" stroke-width="2" vector-effect="non-scaling-stroke" fill="#33ffde08"/>
    </svg>`
    }
    ${handles.map(
      ([x, y], i) => html`<button key=${i} class=${"nu-grip " + (i < 4 ? "corner" : i % 2 ? "vertical" : "horizontal")}
      aria-label=${(i < 4 ? "Esquina " : "Borde ") + names[i]} style=${{ left: (100 * x) / w + "%", top: (100 * y) / h + "%" }}
      onPointerDown=${(e) => start(e, i)} onPointerMove=${move} onLostPointerCapture=${end} onPointerCancel=${end} onPointerUp=${end}
      onKeyDown=${(e) => {
        const offset = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key];
        if (!offset) return;
        e.preventDefault();
        change(moveFrame(corners, i, ...offset.map((v) => v * (e.shiftKey ? 10 : 1)), w, h));
      }} />`,
    )}
    ${
      tip &&
      html`<svg class="nu-loupe" style=${tip[0] < w / 2 ? { right: "4%" } : { left: "4%" }} viewBox=${[tip[0] - w * 0.07, tip[1] - w * 0.07, w * 0.14, w * 0.14].join(" ")}>
      <image href=${image} width=${w} height=${h}/>
      <path d=${"M" + tip[0] + " 0V" + h + " M0 " + tip[1] + "H" + w} stroke="#66ffde" vector-effect="non-scaling-stroke"/>
    </svg>`
    }
  </div>`;
}
