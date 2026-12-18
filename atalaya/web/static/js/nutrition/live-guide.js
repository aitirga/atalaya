import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { tracker } from "./tracking.js";

function paint(ctx, key, v, opacity, stable) {
  const [x, y, a, b, c] = v,
    bone = key.startsWith("bone");
  ctx.strokeStyle = bone ? "#f6fffe" : stable ? "#63ffd3" : "#ffcf80";
  ctx.lineWidth = bone ? 1.35 : 2.1;
  ctx.globalAlpha = opacity * (bone ? 0.72 : 1);
  ctx.beginPath();
  if (key === "rim") {
    const e = Math.hypot(b, c);
    ctx.ellipse(x, y, a + e, a - e, Math.atan2(c, b) / 2, 0, Math.PI * 2);
  } else if (key === "box") {
    const n = Math.min(16, a / 4, b / 4);
    for (const i of [0, 1])
      for (const j of [0, 1]) {
        const u = x + i * a,
          z = y + j * b;
        ctx.moveTo(u + n * (1 - 2 * i), z);
        ctx.lineTo(u, z);
        ctx.lineTo(u, z + n * (1 - 2 * j));
      }
  } else {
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
  }
  ctx.stroke();
}

// Never queue frames. Only a small downsample reaches the worker, separately
// from the native video and the full-size photograph taken by the shutter.
export function LiveGuide({ video, food, side }) {
  const canvas = useRef();
  const [status, set] = useState({ label: "Preparando guía local…" });
  useEffect(() => {
    const player = video.current,
      layer = canvas.current;
    const source = document.createElement("canvas");
    const ctx = layer.getContext("2d");
    let worker,
      raf,
      stopped = false,
      pending = false,
      started = false,
      timeout;
    let last = 0,
      mediaTime = -1,
      tracking = tracker(),
      lastReply = 0,
      hasOverlay = false;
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
      set({ label: "Guía no disponible · Puedes disparar" });
    }
    function update(value) {
      set((old) => (old.label === value.label && old.stable === value.stable ? old : value));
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
          tracking = tracker();
        }
        source.getContext("2d").drawImage(player, 0, 0, w, h);
        timeout = setTimeout(fail, 4000);
        const bitmap = await createImageBitmap(source);
        if (stopped) {
          bitmap.close();
          return;
        }
        worker.postMessage({ bitmap, time: now }, [bitmap]);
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
        ctx.clearRect(0, 0, source.width, source.height);
        hasOverlay = !!tracking.draw(now, (...args) => paint(ctx, ...args));
      }
      if (lastReply && now - lastReply > 750) {
        update({ label: "Buscando de nuevo…" });
        lastReply = 0;
        tracking = tracker();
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
          const now = performance.now();
          if (now - data.time > 600) {
            update({ label: "Guía lenta · Puedes disparar" });
            return;
          }
          lastReply = now;
          hasOverlay = true;
          update(tracking.sample(data, now));
        }
      };
      timeout = setTimeout(fail, 25000);
      worker.postMessage({ food, side });
      raf = requestAnimationFrame(loop);
    } catch {
      fail();
    }
    return close;
  }, [food, side]);
  return html`<canvas class="nu-tracking" ref=${canvas} aria-hidden="true"/>
    <div class=${"nu-guidance" + (status.stable ? " steady" : "")} role="status"><i/>${status.label}</div>`;
}
