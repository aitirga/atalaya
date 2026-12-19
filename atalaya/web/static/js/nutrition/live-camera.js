import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { ico, picture } from "./common.js";

import { LiveGuide } from "./live-guide.js";

function Guide({ side, food }) {
  if (food)
    return html`<svg class="nu-guide" viewBox="0 0 300 400" fill="none" stroke="currentColor">
    <ellipse cx="150" cy="200" rx="118" ry=${side ? 60 : 118} stroke-dasharray="6 6" stroke-width="1.8"/>
    <path d="M142 200H158 M150 192V208" stroke-width="2"/>
  </svg>`;
  return html`<svg class="nu-guide" viewBox="0 0 300 400" fill="none" stroke="currentColor" stroke-linecap="round">
    <path d="M18 48V20H46 M254 20H282V48 M18 352V380H46 M254 380H282V352" stroke-width="3"/>
    <path d="M42 110H258 M42 317H258 M150 70V355" stroke-dasharray="3 7" opacity=".55"/>
    <path stroke-width="2" opacity=".8" stroke-dasharray="8 6" d=${
      side
        ? "M160 71Q162 95 192 108Q212 120 195 184Q180 236 197 296L197 347 M120 348Q130 307 115 236L118 145H26 M26 113L129 105Q144 95 140 71"
        : "M127 72Q127 94 96 101Q72 105 63 139L36 304 M248 195L237 139Q228 105 204 101Q173 94 173 72 M81 146Q109 210 86 305L84 354 M219 146Q191 210 214 305L216 354"
    }/>
    ${
      !side &&
      html`<g stroke-width="2">
      <path d="M248 195L201 96" stroke-dasharray="6 5"/>
      <rect x="181" y="46" width="31" height="56" rx="6" fill="#0c253999"/>
      <circle cx="189" cy="55" r="3"/>
    </g>`
    }
    <g fill="currentColor" stroke="none">${[110, 317].map((y) => html`<circle cx="150" cy=${y} r="3"/>`)}</g>
  </svg>`;
}

export function LiveCamera({ side, take, cancel, food = false, kept = false }) {
  const video = useRef(),
    [facing, flip] = useState("environment");
  const [ready, setReady] = useState(false),
    [error, fail] = useState("");
  const [seconds, timer] = useState(food ? 0 : 3),
    [count, tick] = useState(0),
    [attempt, retry] = useState(0);
  useEffect(() => {
    let closed = false,
      stream;
    const player = video.current;
    function stop() {
      stream?.getTracks().forEach((track) => track.stop());
      player.srcObject = null;
    }
    function hide() {
      if (!document.hidden) return;
      closed = true;
      stop();
      tick(0);
      setReady(false);
      fail("La cámara se ha detenido por privacidad.");
    }
    async function open() {
      setReady(false);
      fail("");
      try {
        const media = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: facing }, width: { ideal: 1920 }, height: { ideal: 1440 } },
        });
        if (closed) return media.getTracks().forEach((t) => t.stop());
        stream = media;
        player.srcObject = stream;
        stream.getVideoTracks()[0].onended = () => {
          if (closed) return;
          setReady(false);
          tick(0);
          fail("La cámara se ha desconectado.");
        };
        await player.play();
        if (!closed) setReady(true);
      } catch (e) {
        if (closed) return;
        stop();
        fail(
          e.name === "NotAllowedError"
            ? "Autoriza la cámara en los ajustes del sitio y vuelve a intentar."
            : "No se pudo abrir la cámara en directo. Usa HTTPS o abre la cámara del móvil.",
        );
      }
    }
    open();
    document.addEventListener("visibilitychange", hide);
    return () => {
      closed = true;
      document.removeEventListener("visibilitychange", hide);
      stop();
    };
  }, [facing, attempt]);
  function shoot() {
    const player = video.current;
    if (!player?.videoWidth || player.readyState < 2) {
      player?.srcObject?.getTracks().forEach((track) => track.stop());
      setReady(false);
      tick(0);
      fail("La cámara aún no tiene imagen. Vuelve a intentar.");
      return;
    }
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, (food ? 1152 : 1280) / Math.max(player.videoWidth, player.videoHeight));
    canvas.width = Math.round((player.videoWidth * scale) / 16) * 16;
    canvas.height = Math.round((player.videoHeight * scale) / 16) * 16;
    canvas.getContext("2d").drawImage(player, 0, 0, canvas.width, canvas.height);
    take(canvas);
  }
  useEffect(() => {
    if (!count) return;
    const id = setTimeout(() => (count === 1 ? shoot() : tick(count - 1)), 1000);
    return () => clearTimeout(id);
  }, [count]);
  return html`<div class="nu-scan-live">
    <div class="nu-viewfinder">
      <video ref=${video} muted playsinline autoplay></video>
      ${!error && html`<${Guide} side=${side} food=${food}/>`}
      ${ready && !error && html`<${LiveGuide} key=${facing + attempt} video=${video} food=${food} side=${side}/>`}
      <div class="nu-live-badge"><i/>${food ? (side ? "02 · De lado" : "01 · Desde arriba") : side ? "02 · Perfil" : "01 · Frente"}</div>
      ${!ready && !error && html`<span role="status">Abriendo cámara…</span>`}
      ${count > 0 && html`<strong role="status" key=${count}>${count}</strong>`}
      ${
        error &&
        html`<div class="nu-stack" role="alert"><p>${error}</p>
        <button class="nu-btn" onClick=${() => retry(attempt + 1)}>Reintentar</button>
        <label class="nu-file">${ico("camera")} Abrir cámara
          <input type="file" accept="image/*" capture=${facing} onChange=${async (e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file)
              try {
                take(await picture(file, food ? 1152 : 1280));
              } catch (err) {
                fail(err.message);
              }
          }}/>
        </label></div>`
      }
    </div>
    <div class="nu-shoot">
      <button aria-label=${"Temporizador " + seconds + " segundos"} disabled=${!!count} onClick=${() => timer(seconds === 3 ? 10 : seconds === 10 ? 0 : 3)}>${ico("clock")}${seconds ? seconds + " s" : "0 s"}</button>
      <button class="nu-trigger" disabled=${!ready || !!error} aria-label=${count ? "Cancelar cuenta atrás" : "Capturar " + (food ? (side ? "lateral" : "plato") : side ? "perfil" : "frente")}
        onClick=${() => (count ? tick(0) : seconds ? tick(seconds) : shoot())}><i class=${count ? "stop" : ""}/></button>
      <button aria-label="Cambiar cámara" disabled=${!!count} onClick=${() => flip(facing === "user" ? "environment" : "user")}>${ico("refresh")}</button>
    </div>
  </div>
  ${
    food
      ? html`<div class="nu-scan-hint"><small>Guía local orientativa · El vídeo no se envía</small>
    ${cancel && html`<button class="nu-link" onClick=${cancel}>Volver sin capturar</button>`}</div>`
      : html`<div class="nu-scan-hint"><strong>${side ? "Gira 90° sin cambiar de sitio" : "Encuadra de hombros a cadera"}</strong>
    <p>${side ? "Alinea hombros y caderas de lado. Adelanta los brazos y mantén el móvil a la altura de la cara." : "Mira de frente, relaja los hombros y mantenlos a la misma altura. Móvil junto a la cara y brazo libre algo separado."}</p>
    <small>${kept ? "Cada toma se guarda en privado en Atalaya, incluso si la repites." : "Solo en este dispositivo · La foto no se guarda."}</small>
    ${cancel && html`<button class="nu-link" onClick=${cancel}>Volver sin cambiar la toma</button>`}
  </div>`
  }`;
}
