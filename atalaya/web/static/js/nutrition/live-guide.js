import { html, useLayoutEffect, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { profileSign } from "./best-view.js";
import { detail, snapshot } from "./sweep.js";
import { tracker } from "./tracking.js";
import { ico } from "./common.js";

const MINT = "#63ffd3",
  AMBER = "#ffcf80";
const STEADY_MS = 650; // the outline closes over this long of a steady phone, then the photo is ready

/** A closed curve through the hull's points (quadratics through the midpoints): smooth, never spiky. */
function curve(ctx, v) {
  const n = v.length / 2;
  const mid = (i) => [(v[2 * (i % n)] + v[2 * ((i + 1) % n)]) / 2, (v[2 * (i % n) + 1] + v[2 * ((i + 1) % n) + 1]) / 2];
  const [sx, sy] = mid(n - 1);
  ctx.moveTo(sx, sy);
  for (let i = 0; i < n; i++) {
    const [mx, my] = mid(i);
    ctx.quadraticCurveTo(v[2 * i], v[2 * i + 1], mx, my);
  }
  ctx.closePath();
}

function perimeter(v) {
  let length = 0;
  for (let i = 0; i < v.length; i += 2) length += Math.hypot(v[(i + 2) % v.length] - v[i], v[(i + 3) % v.length] - v[i + 1]);
  return length;
}

function corners(ctx, [x, y, a, b]) {
  const n = Math.min(18, a / 4, b / 4);
  for (const i of [0, 1])
    for (const j of [0, 1]) {
      const u = x + i * a,
        z = y + j * b;
      ctx.moveTo(u + n * (1 - 2 * i), z);
      ctx.lineTo(u, z);
      ctx.lineTo(u, z + n * (1 - 2 * j));
    }
}

/** An arrow from the food towards the middle of the frame: where to move the phone's view. */
function arrow(ctx, from, to, now, alpha) {
  const dx = to[0] - from[0],
    dy = to[1] - from[1],
    d = Math.hypot(dx, dy);
  if (d < 14) return;
  const ux = dx / d,
    uy = dy / d,
    bob = 4 * Math.sin(now / 180);
  const len = Math.min(54, d * 0.6);
  const sx = from[0] + ux * (10 + bob),
    sy = from[1] + uy * (10 + bob);
  const ex = sx + ux * len,
    ey = sy + uy * len;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 3;
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.moveTo(sx, sy);
  ctx.lineTo(ex, ey);
  ctx.moveTo(ex - ux * 11 - uy * 8, ey - uy * 11 + ux * 8);
  ctx.lineTo(ex, ey);
  ctx.lineTo(ex - ux * 11 + uy * 8, ey - uy * 11 - ux * 8);
  ctx.stroke();
  ctx.restore();
}

/**
 * The frame's overlay: outside the food the picture dims, as under a spotlight; the food's envelope
 * glows, its dashes running while the guide is still looking and closing into a solid line as the
 * phone holds steady; a short flash says the photo is ready. The rim of the plate stays a thin line.
 */
function render(ctx, w, h, scene, look, now) {
  ctx.clearRect(0, 0, w, h);
  const hull = scene.hull,
    rim = scene.rim,
    box = scene.box;
  const steady = look.stable ? Math.min(1, (now - look.since) / STEADY_MS) : 0;
  const color = look.stable ? MINT : AMBER;
  ctx.shadowBlur = 0;
  if (hull) {
    ctx.save();
    ctx.globalAlpha = 0.42 * hull.opacity;
    ctx.fillStyle = "#020d18";
    ctx.fillRect(0, 0, w, h);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "destination-out";
    ctx.shadowColor = "#000";
    ctx.shadowBlur = 14;
    ctx.beginPath();
    curve(ctx, hull.v);
    ctx.fill();
    ctx.restore();
  }
  if (rim) {
    const [x, y, a, b, c] = rim.v,
      e = Math.hypot(b, c);
    ctx.save();
    ctx.globalAlpha = rim.opacity * (hull ? 0.5 : 0.9);
    ctx.strokeStyle = hull ? "#ffffff" : color;
    ctx.lineWidth = hull ? 1.2 : 2.1;
    ctx.setLineDash(hull ? [3, 6] : []);
    ctx.shadowColor = "#00172bce";
    ctx.shadowBlur = 5;
    ctx.beginPath();
    ctx.ellipse(x, y, a + e, a - e, Math.atan2(c, b) / 2, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }
  if (hull) {
    const v = hull.v,
      n = v.length / 2;
    let cx = 0,
      cy = 0;
    for (let i = 0; i < n; i++) {
      cx += v[2 * i];
      cy += v[2 * i + 1];
    }
    cx /= n;
    cy /= n;
    let radius = 0;
    for (let i = 0; i < n; i++) radius = Math.max(radius, Math.hypot(v[2 * i] - cx, v[2 * i + 1] - cy));
    ctx.save();
    ctx.globalAlpha = hull.opacity;
    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(8, radius));
    glow.addColorStop(0, color + "10");
    glow.addColorStop(0.75, color + "1c");
    glow.addColorStop(1, color + "44");
    ctx.fillStyle = glow;
    ctx.beginPath();
    curve(ctx, v);
    ctx.fill();
    const length = perimeter(v);
    ctx.lineJoin = ctx.lineCap = "round";
    ctx.shadowColor = color;
    ctx.shadowBlur = 10;
    if (look.stable) {
      // A faint whole line, and the bright one closing around it while the phone holds still.
      ctx.globalAlpha = hull.opacity * 0.35;
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.globalAlpha = hull.opacity;
      ctx.lineWidth = 3;
      ctx.setLineDash([length * steady, length]);
      ctx.lineDashOffset = 0;
      ctx.stroke();
    } else {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.4;
      ctx.setLineDash([9, 7]);
      ctx.lineDashOffset = -now / 28;
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.shadowBlur = 0;
    // A few beads riding the outline while it looks: the guide is reading the shape.
    if (!look.stable)
      for (let k = 0; k < 4; k++) {
        const i = Math.floor((now / 40 + (k * n) / 4) % n);
        ctx.globalAlpha = hull.opacity * 0.9;
        ctx.fillStyle = "#fff";
        ctx.beginPath();
        ctx.arc(v[2 * i], v[2 * i + 1], 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
    // Ready: one ring opening out of the outline and fading.
    const flash = look.flash ? (now - look.flash) / 520 : 1;
    if (flash < 1) {
      ctx.globalAlpha = (1 - flash) * 0.9;
      ctx.strokeStyle = MINT;
      ctx.lineWidth = 3 * (1 - flash) + 0.5;
      ctx.save();
      ctx.translate(cx, cy);
      ctx.scale(1 + 0.12 * flash, 1 + 0.12 * flash);
      ctx.translate(-cx, -cy);
      ctx.beginPath();
      curve(ctx, v);
      ctx.stroke();
      ctx.restore();
    }
    if (look.toward) arrow(ctx, [cx, cy], [w / 2, h / 2], now, hull.opacity);
    ctx.restore();
  } else if (box) {
    ctx.save();
    ctx.globalAlpha = box.opacity;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.1;
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.shadowColor = "#00172bce";
    ctx.shadowBlur = 5;
    ctx.beginPath();
    corners(ctx, box.v);
    ctx.stroke();
    if (look.toward) arrow(ctx, [box.v[0] + box.v[2] / 2, box.v[1] + box.v[3] / 2], [w / 2, h / 2], now, box.opacity);
    ctx.restore();
  }
}

function bones(ctx, key, v, opacity) {
  const [x, y, a, b] = v,
    bone = key.startsWith("bone");
  ctx.strokeStyle = bone ? "#f6fffe" : "#ffcf80";
  ctx.lineWidth = bone ? 1.35 : 2.1;
  ctx.globalAlpha = opacity * (bone ? 0.72 : 1);
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(a, b);
  ctx.stroke();
  ctx.beginPath();
  for (const [u, z] of [
    [x, y],
    [a, b],
  ]) {
    ctx.moveTo(u + 3, z);
    ctx.arc(u, z, 3, 0, Math.PI * 2);
  }
  ctx.fillStyle = "#092433";
  ctx.fill();
  ctx.stroke();
}

/** The posture's cut lines keep their own colours (steady: mint). */
function paintPosture(ctx, key, v, opacity, stable) {
  if (key === "profile") return;
  if (key.startsWith("mirror")) {
    ctx.save();
    ctx.globalAlpha = opacity * .85;
    ctx.strokeStyle = "#93daff";
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(v[0],v[1]);
    ctx.lineTo(v[2],v[3]);
    ctx.stroke();
    ctx.restore();
    return;
  }
  if (key.startsWith("bone")) return bones(ctx, key, v, opacity);
  const [x, y, a, b] = v;
  ctx.strokeStyle = stable ? MINT : AMBER;
  ctx.lineWidth = 2.1;
  ctx.globalAlpha = opacity;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(a, b);
  ctx.stroke();
  ctx.beginPath();
  for (const [u, z] of [
    [x, y],
    [a, b],
  ]) {
    ctx.moveTo(u + 3, z);
    ctx.arc(u, z, 3, 0, Math.PI * 2);
  }
  ctx.fillStyle = "#092433";
  ctx.fill();
  ctx.stroke();
}

// Paint a separate preview so the green confirmation and lines never enter the photo.
export function AcceptedView({ chosen, label }) {
  const preview = useRef();
  useLayoutEffect(() => {
    const { frame, data: { shapes, w, h } } = chosen;
    const canvas = preview.current;
    canvas.width = frame.width;
    canvas.height = frame.height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(frame, 0, 0);
    ctx.scale(frame.width / w, frame.height / h);
    for (const [key, coords] of Object.entries(shapes)) paintPosture(ctx, key, coords, 1, true);
  }, [chosen]);
  return html`<div class="nu-accepted" role="status">
    <canvas ref=${preview} aria-hidden="true"/>
    <b>${ico("check")} OK · ${label}</b>
  </div>`;
}

const HINT_ICON = [
  [/^Listo|^Perfil/, "check"],
  [/quieto/, "clock"],
  [/^Centra/, "pin"],
  [/^Acerca/, "expand"],
  [/^Aléjate|Deja margen|margen/, "shrink"],
  [/Coloca el móvil sobre|Sube/, "up"],
  [/Baja/, "down"],
  [/Buscando|Preparando/, "search"],
];
const iconOf = (label) => HINT_ICON.find(([re]) => re.test(label))?.[1] || "info";

// Never queue frames. Only a small downsample reaches the worker, separately
// from the native video and the full-size photograph taken by the shutter.
export function LiveGuide({ video, food, side, step = 0, picker, onPick, unavailable }) {
  const selection = useRef();
  selection.current = { picker, onPick, unavailable };
  const phase = useRef(0);
  phase.current = step;
  const lateral = useRef(side);
  lateral.current = side;
  const canvas = useRef();
  const [status, set] = useState({ label: "Preparando guía local…" });
  useEffect(() => {
    const player = video.current,
      layer = canvas.current;
    const source = document.createElement("canvas");
    const ctx = layer.getContext("2d");
    let sampled, frame, worker,
      raf,
      stopped = false,
      pending = false,
      started = false,
      timeout;
    let last = 0,
      mediaTime = -1,
      tracking = tracker(!food),
      lastReply = 0,
      hasOverlay = false;
    // What the overlay needs between replies: steady since when, the ready flash, which way to move.
    const look = { stable: false, since: 0, flash: 0, toward: false, buzzed: false };
    const coverage = new Set();
    let lastSide = lateral.current, turning = false, lastClear = 0;
    function close() {
      stopped = true;
      clearTimeout(timeout);
      cancelAnimationFrame(raf);
      worker?.terminate();
      layer.width = 1;
    }
    function fail() {
      if (stopped) return;
      close();
      selection.current.unavailable?.();
      set({ label: "Guía no disponible · Puedes disparar" });
    }
    function update(value) {
      set((old) =>
        old.label === value.label && old.stable === value.stable && old.name === value.name && old.cover === value.cover && old.outlined === value.outlined && old.edges === value.edges
          ? old
          : value,
      );
    }
    async function sample(now) {
      pending = true;
      last = now;
      mediaTime = player.currentTime;
      try {
        const scale = (food ? 352 : 416) / Math.max(player.videoWidth, player.videoHeight);
        const w = Math.round((player.videoWidth * scale) / 16) * 16,
          h = Math.round((w * player.videoHeight) / player.videoWidth);
        if (source.width !== w || source.height !== h) {
          source.width = w;
          source.height = h;
          layer.width = 2 * w;
          layer.height = 2 * h;
          ctx.scale(2, 2);
          ctx.lineCap = ctx.lineJoin = "round";
          ctx.shadowColor = "#00172bce";
          ctx.shadowBlur = 5;
          tracking = tracker(!food);
        }
        sampled = selection.current.picker;
        frame = sampled ? snapshot(player, 1280, sampled.buffer) : null;
        source.getContext("2d").drawImage(frame || player, 0, 0, w, h);
        timeout = setTimeout(fail, 4000);
        const step = phase.current, side = lateral.current;
        const bitmap = await createImageBitmap(source);
        if (stopped) {
          bitmap.close();
          return;
        }
        worker.postMessage({ bitmap, time: now, step, side }, [bitmap]);
      } catch {
        fail();
      }
    }
    function loop(now) {
      if (stopped) return;
      raf = requestAnimationFrame(loop);
      if (document.hidden || !started) return;
      if (
        !pending &&
        now - last >= (food ? 110 : 74) &&
        player.readyState >= 2 &&
        player.videoWidth &&
        player.currentTime !== mediaTime
      )
        sample(now);
      if (hasOverlay) {
        if (food) {
          const scene = {};
          hasOverlay = !!tracking.draw(now, (key, v, opacity) => (scene[key] = { v, opacity }));
          if (look.stable && !look.flash && now - look.since >= STEADY_MS) {
            look.flash = now;
            if (!look.buzzed) navigator.vibrate?.(14);
            look.buzzed = true;
          }
          render(ctx, source.width, source.height, scene, look, now);
        } else {
          ctx.clearRect(0, 0, source.width, source.height);
          hasOverlay = !!tracking.draw(now, (...args) => paintPosture(ctx, ...args));
        }
      }
      if (lastReply && now - lastReply > (food ? 750 : 1100)) {
        update({ label: "Buscando de nuevo…" });
        lastReply = 0;
        tracking = tracker(!food);
      }
    }
    try {
      worker = new Worker(new URL("./live-worker.js", import.meta.url));
      worker.onerror = fail;
      worker.onmessage = ({ data }) => {
        if (stopped) return;
        if (data.failed) return fail();
        clearTimeout(timeout);
        if (data.started) {
          started = true;
          update({ label: food ? "Buscando el plato…" : "Buscando el torso…" });
        } else {
          pending = false;
          const currentPicker = sampled, currentFrame = frame;
          sampled = frame = null;
          if (data.side !== lateral.current) return;
          const turn = !food && phase.current >= 3;
          if (!food && (data.step >= 3) !== turn) return;
          if (lastSide !== data.side || turning !== turn) {
            turning = turn;
            lastClear = 0;
            lastSide = data.side;
            tracking = tracker(!food);
            coverage.clear();
            Object.assign(look, { stable: false, flash: 0, buzzed: false });
          }
          const now = performance.now();
          if (now - data.time > (food ? 600 : 950)) {
            update({ label: "Guía lenta · Puedes disparar" });
            return;
          }
          lastReply = now;
          hasOverlay = true;
          if (currentPicker && data.ready) {
            const sign = profileSign(data.yaw);
            if (data.side && currentPicker.target && sign && sign !== currentPicker.target) {
              data.ready = false;
              data.hint = "Vuelve al frente y gira al otro lado";
            } else if (data.side && !sign) {
              data.ready = false;
              data.hint = "Gira un poco más de perfil";
            } else if (!data.side && Math.abs(data.yaw) > 0.48) {
              data.ready = false;
              data.hint = "Mira de frente al espejo";
            }
          }
          const state = tracking.sample(data, now);

          if (currentPicker && currentPicker === selection.current.picker && !document.hidden) {
            const w = source.width, h = source.height;
            const sharpness = tracking.settled || (data.side && Math.abs(data.yaw) >= 0.67)
              ? detail(source.getContext("2d").getImageData(w / 4, h / 5, w / 2, h * 0.6))
              : 0;
            const chosen = currentPicker.consider(currentFrame, data, tracking.settled, sharpness);
            if (chosen) selection.current.onPick(chosen);
          }
          if (!food && phase.current) {
            for (const zone of ["chest", "waist", "belly", "hip"]) {
              if (data.shapes?.["cut" + zone]) coverage.add(zone);
            }
            if (data.shapes?.cutwaist || data.shapes?.cutbelly) lastClear = now;
            state.label = phase.current < 3 ? "Relaja los hombros" :
              !lastClear || now - lastClear > 650 ? "Despeja el costado" :
              "Gira despacio · " + coverage.size + " de 4 zonas visibles";
          }
          if (state.stable && !look.stable) Object.assign(look, { since: now, flash: 0 });
          if (!state.stable) Object.assign(look, { flash: 0, buzzed: false });
          look.stable = state.stable;
          look.toward = /^Centra/.test(state.label);
          const info = data.info;
          update({
            ...state,
            name: info?.name || null,
            cover: info?.cover != null ? Math.round(info.cover / 5) * 5 : null,
            outlined: !!data.shapes?.hull,
          });
        }
      };
      timeout = setTimeout(fail, 25000);
      worker.postMessage({ food });
      raf = requestAnimationFrame(loop);
    } catch {
      fail();
    }
    return close;
  }, [food]);
  const label = picker && status.stable ? "Eligiendo la mejor toma…" : status.label;
  return html`<canvas class="nu-tracking" ref=${canvas} aria-hidden="true"/>
    ${
      food && !step &&
      status.name &&
      html`<div class=${"nu-food-tag" + (status.outlined ? " outlined" : "")}>
      <i/><b>${status.name}</b>${status.cover != null && html`<small>${status.cover} % del plato</small>`}</div>`
    }
    ${!food && !step && !!status.edges && html`<div class="nu-food-tag"><b>${status.edges < 0
      ? "Nivela el móvil con el borde" : status.edges === 1 ? "Un borde · Puedes medir" : status.edges + "/4 bordes posibles"}</b></div>`}
    ${!step && html`<div class=${"nu-guidance" + (status.stable ? " steady" : "")} role="status" key=${food ? status.label : "posture"}>
      <span class="nu-guidance-icon">${ico(!food && status.stable ? "check" : iconOf(status.label))}</span>${label}</div>`}
    ${!!step && html`<div class="nu-guidance" role="status">${food ? "Conserva el borde a la vista" : status.label}</div>`}`;
}
