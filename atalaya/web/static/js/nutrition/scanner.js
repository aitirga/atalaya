// A barcode scanner over the page: the live rear camera where the browser allows it (HTTPS), or a
// photo from the camera app otherwise. Chrome reads with BarcodeDetector; Safari with barcode.js.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Portal } from "../sheet.js";
import { ico } from "./common.js";
import { decodeImage } from "./barcode.js";

const FORMATS = ["ean_13", "ean_8", "upc_a", "upc_e"];
export const liveCamera = () => !!(window.isSecureContext && navigator.mediaDevices?.getUserMedia);

let native;
async function detector() {
  if (native !== undefined) return native;
  native = null;
  try {
    if ("BarcodeDetector" in window) {
      const supported = await window.BarcodeDetector.getSupportedFormats();
      const formats = FORMATS.filter((f) => supported.includes(f));
      if (formats.length) native = new window.BarcodeDetector({ formats });
    }
  } catch {
    native = null;
  }
  return native;
}

/** Pixels of the middle band of `source`, `width` wide, where the guide asks for the code. */
function band(source, sw, sh, canvas, width = 720) {
  const top = Math.round(sh * 0.22),
    height = Math.round(sh * 0.56);
  const scale = Math.min(1, width / sw);
  canvas.width = Math.round(sw * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(source, 0, top, sw, height, 0, 0, canvas.width, canvas.height);
  return ctx.getImageData(0, 0, canvas.width, canvas.height);
}

async function read(source, sw, sh, canvas) {
  const found = await detector();
  if (found) {
    try {
      const codes = await found.detect(source);
      const hit = codes.find((c) => /^\d{8,14}$/.test(c.rawValue));
      if (hit) return hit.rawValue;
    } catch {
      /* some frames are not ready yet */
    }
  }
  return decodeImage(band(source, sw, sh, canvas));
}

/** A code from a still photo: several sizes, since the code may be small in the frame. */
async function readPhoto(file) {
  const image = await createImageBitmap(file, { imageOrientation: "from-image" }).catch(() => null);
  if (!image) throw new Error("No se pudo abrir la foto");
  const canvas = document.createElement("canvas");
  try {
    const found = await detector();
    if (found) {
      const codes = await found.detect(image).catch(() => []);
      const hit = codes.find((c) => /^\d{8,14}$/.test(c.rawValue));
      if (hit) return hit.rawValue;
    }
    for (const width of [900, 1400, 600]) {
      const code = decodeImage(band(image, image.width, image.height, canvas, width), 2);
      if (code) return code;
    }
    // The whole picture, for a code far from the middle.
    canvas.width = Math.min(1200, image.width);
    canvas.height = Math.round((image.height * canvas.width) / image.width);
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    return decodeImage(ctx.getImageData(0, 0, canvas.width, canvas.height), 2);
  } finally {
    image.close?.();
  }
}

/** The button beside the search field: opens the live scanner, or the camera app over HTTP. */
export function ScanButton({ onCode, onError, onClose }) {
  const [open, setOpen] = useState(false);
  if (liveCamera())
    return html`<button type="button" class="nu-scan" aria-label="Escanear código de barras" onClick=${() => setOpen(true)}>${ico("barcode")}</button>
      ${
        open &&
        html`<${Scanner} onClose=${() => (setOpen(false), onClose?.())} onCode=${(c) => (setOpen(false), onCode(c))}/>`
      }`;
  return html`<label class="nu-scan" aria-label="Fotografiar código de barras">${ico("barcode")}
    <input type="file" accept="image/*" capture="environment" onChange=${async (e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (!file) return;
      try {
        const code = await readPhoto(file);
        if (code) onCode(code);
        else onError("No se ha leído el código. Acércate, evita reflejos o escribe los números.");
      } catch (err) {
        onError(err.message);
      }
    }}/></label>`;
}

function Scanner({ onCode, onClose }) {
  const video = useRef(),
    [error, fail] = useState(""),
    [torch, setTorch] = useState(null);
  const track = useRef(null);
  useEffect(() => {
    let closed = false,
      stream,
      timer;
    const canvas = document.createElement("canvas");
    const stop = () => {
      clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
      if (video.current) video.current.srcObject = null;
    };
    const hide = () => document.hidden && onClose();
    async function loop() {
      const v = video.current;
      if (closed || !v) return;
      if (v.readyState >= 2 && v.videoWidth) {
        const code = await read(v, v.videoWidth, v.videoHeight, canvas);
        if (closed) return;
        if (code) {
          navigator.vibrate?.(40);
          stop();
          onCode(code);
          return;
        }
      }
      timer = setTimeout(loop, 120);
    }
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
        });
        if (closed) return stop();
        video.current.srcObject = stream;
        await video.current.play();
        const t = stream.getVideoTracks()[0];
        track.current = t;
        // Focus close up where the camera allows it, and offer the torch where there is one.
        const caps = t.getCapabilities?.() || {};
        if (caps.focusMode?.includes("continuous"))
          t.applyConstraints({ advanced: [{ focusMode: "continuous" }] }).catch(() => {});
        if (caps.torch) setTorch(false);
        loop();
      } catch (e) {
        if (closed) return;
        stop();
        fail(
          e.name === "NotAllowedError"
            ? "Autoriza la cámara en los ajustes del sitio para escanear."
            : "No se pudo abrir la cámara. Escribe los números del código.",
        );
      }
    })();
    document.addEventListener("visibilitychange", hide);
    return () => {
      closed = true;
      document.removeEventListener("visibilitychange", hide);
      stop();
    };
  }, []);
  const flash = () => {
    const on = !torch;
    track.current?.applyConstraints({ advanced: [{ torch: on }] }).then(
      () => setTorch(on),
      () => setTorch(null),
    );
  };
  return html`<${Portal}><div class="nu nu-scanner" role="dialog" aria-label="Escanear código de barras">
    <video ref=${video} playsinline muted autoplay></video>
    <div class="nu-scan-frame" aria-hidden="true"><i></i></div>
    <p>${error || "Apunta al código de barras del envase"}</p>
    <div class="nu-scan-actions">
      ${torch !== null && html`<button type="button" class="nu-icon" aria-pressed=${torch} aria-label="Linterna" onClick=${flash}>${ico("bulb")}</button>`}
      <button type="button" class="nu-btn" onClick=${onClose}>${ico("keyboard")} Escribir número</button>
      <button type="button" class="nu-icon" aria-label="Cerrar escáner" onClick=${onClose}>${ico("x")}</button>
    </div>
  </div></${Portal}>`;
}
