import { readPhotoInfo } from "./photo-info.js";
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { ico, picture } from "./common.js";

import { snapshot, burstSample } from "./sweep.js";
import { bestView } from "./best-view.js";
import { LiveGuide, AcceptedView } from "./live-guide.js";

function Guide({ side, food, other }) {
  if (food)
    return html`<svg class="nu-guide" viewBox="0 0 300 400" fill="none" stroke="currentColor">
      <ellipse cx="150" cy="200" rx="118" ry=${side ? 60 : 118} stroke-dasharray="6 6" stroke-width="1.8" />
      <path d="M142 200H158 M150 192V208" stroke-width="2" />
    </svg>`;
  return html`<svg class="nu-guide" viewBox="0 0 300 400" fill="none" stroke="currentColor" stroke-linecap="round">
    <path d="M18 48V20H46 M254 20H282V48 M18 352V380H46 M254 380H282V352" stroke-width="3" />
    <path d="M42 110H258 M42 317H258 M150 70V355" stroke-dasharray="3 7" opacity=".55" />
    <path
      stroke-width="2"
      opacity=".8"
      stroke-dasharray="8 6"
      d=${
        side
          ? "M160 71Q162 95 192 108Q212 120 195 184Q180 236 197 296L197 347 M120 348Q130 307 115 236L118 145H26 M26 113L129 105Q144 95 140 71"
          : "M127 72Q127 94 96 101Q72 105 63 139L36 304 M248 195L237 139Q228 105 204 101Q173 94 173 72 M81 146Q109 210 86 305L84 354 M219 146Q191 210 214 305L216 354"
      }
    />
    ${
      !side &&
      html`<g stroke-width="2">
        <path d="M248 195L201 96" stroke-dasharray="6 5" />
        <rect x="181" y="46" width="31" height="56" rx="6" fill="#0c253999" />
        <circle cx="189" cy="55" r="3" />
      </g>`
    }
    <g fill="currentColor" stroke="none">${[110, 317].map((y) => html`<circle cx="150" cy=${y} r="3" />`)}</g>
  </svg>`;
}

// The ultra-wide lens (0.5×) fits a whole mirror from closer. Browsers reach it two ways: a camera with a
// zoom range below 1 (Chrome on many Android phones, recent iPhones) or a separate «ultra wide» camera
// (Safari on iPhone lists it as its own device once the camera is allowed). Neither is guaranteed.
const LENS = "nu-lens";
const ULTRA = /ultra/i;
const FRONT = /front|frontal|delantera|user/i;

async function ultraWide(track) {
  const zoom = track.getCapabilities?.().zoom;
  if (zoom && zoom.min < 1) return { zoom: Math.max(zoom.min, 0.5) };
  const current = track.getSettings?.().deviceId;
  const devices = await navigator.mediaDevices.enumerateDevices();
  const ultra = devices.find((d) => d.kind === "videoinput" && ULTRA.test(d.label) && !FRONT.test(d.label));
  return ultra && ultra.deviceId !== current ? { device: ultra.deviceId } : ultra ? { same: true } : null;
}

export function LiveCamera({ side: lateral, take, cancel, sweep, food = false, kept = false, sequence }) {
  // Keep the stream and the local model alive between shots. Nothing leaves
  // the browser until the user finishes capture and starts the analysis.
  const total = food ? 5 : 8;
  const [chosen, confirmView] = useState(null);
  const [picker, select] = useState(null);
  const [guideFailed, setGuideFailed] = useState(false);
  const [shots, keep] = useState([]);
  const [reading, read] = useState(false),
    [notice, explain] = useState("");
  const side = !!lateral || shots.length > 0;
  const limit = food ? 1152 : 1280;
  const firstLabel = food ? "Desde arriba" : "Frente";
  const secondLabel = food ? "De lado" : "Perfil";
  const bilateral = !food && sequence && picker;
  const canStart = shots.length < 2 || (shots.length === 2 && shots[1].sign);
  const goal = bilateral ? 3 : total;
  const remaining = sequence ? goal - shots.length : 1;
  const other = !!picker?.target;
  const poseTitle = !side ? "Frente" : other ? "Segundo perfil" : "Perfil";
  const autoStep = !sequence ? poseTitle : other ? "3/3 · Perfil contrario" : side ? "2/3 · Ponte de perfil" : "1/3 · De frente";
  const instruction = other ? "Vuelve al frente y muestra el otro costado. Mantén los brazos adelantados." : side
    ? "Gira hombros y cadera juntos. Adelanta los brazos y deja libre la cintura."
    : "Hombros nivelados, móvil junto a la cara y brazo libre separado del cuerpo.";
  const strip = useRef();
  useEffect(() => {
    if (strip.current) strip.current.scrollLeft = strip.current.scrollWidth;
  }, [shots.length]);
  function capture(canvases, selection) {
    tick(0);
    explain("");
    if (canvases.some((c) => Math.min(c.width, c.height) < 180)) return explain("La foto es demasiado pequeña.");
    if (!sequence) return take(canvases[0]);
    const added = canvases.map((canvas) => {
      const thumb = document.createElement("canvas");
      const scale = 136 / Math.max(canvas.width, canvas.height);
      thumb.width = Math.max(1, Math.round(canvas.width * scale));
      thumb.height = Math.max(1, Math.round(canvas.height * scale));
      thumb.getContext("2d").drawImage(canvas, 0, 0, thumb.width, thumb.height);
      return { canvas, sign: selection?.sign, extra: selection?.extra, src: thumb.toDataURL("image/jpeg", 0.76) };
    });
    keep([...shots, ...added]);
  }
  useEffect(() => {
    if (!chosen) return;
    const timer = setTimeout(() => {
      if (document.hidden) return;
      confirmView(null);
      try {
        if (ready && !error) pick(chosen);
      } catch (e) {
        explain(e.message || "No se pudieron preparar las vistas.");
      }
    }, 1100);
    return () => clearTimeout(timer);
  }, [chosen]);
  function pick(selection) {
    const canvas = selection.frame;
    select(null);
    if (Math.min(canvas.width, canvas.height) < 180) return explain("La foto es demasiado pequeña.");
    if (!sequence) return take(canvas);
    if (shots.length === 2) {
      return sequence([shots[0].canvas, shots[1].canvas, canvas], [...shots[1].extra, ...selection.extra]);
    }
    capture([canvas], selection);
    select(bestView(-selection.sign));
  }
  function finish() {
    try {
      if (shots.length === 1) return take(shots[0].canvas);
      sequence(shots.map((s) => s.canvas));
    } catch (e) {
      explain(e.message || "No se pudieron preparar las vistas.");
    }
  }
  async function importViews(e) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    if (files.length > remaining)
      return explain(
        remaining === 1 ? "Puedes añadir una foto más." : "Puedes añadir hasta " + remaining + " fotos más.",
      );
    read(true);
    try {
      const canvases = [];
      for (const file of files) {
        const canvas = await picture(file, limit);
        if (food) await readPhotoInfo(canvas, file);
        canvases.push(canvas);
      }
      capture(canvases);
    } catch (e) {
      explain(e.message || "No se pudo leer la foto.");
    } finally {
      read(false);
    }
  }
  const [step, advance] = useState(0);
  const frames = useRef([]);
  const video = useRef(),
    [facing, flip] = useState("environment");
  const [lens, setLens] = useState(() => (food ? 1 : Number(localStorage.getItem(LENS)) || 0.5)),
    [wide, canWiden] = useState(false);
  const [ready, setReady] = useState(false),
    [error, fail] = useState("");
  const [seconds, timer] = useState(0),
    [count, tick] = useState(0),
    [attempt, retry] = useState(0);
  useEffect(() => {
    let closed = false,
      stream;
    const player = video.current;
    setGuideFailed(false);
    function stop() {
      stream?.getTracks().forEach((track) => track.stop());
      player.srcObject = null;
    }
    function hide() {
      if (!document.hidden) return;
      closed = true;
      confirmView(null);
      select(null);
      stop();
      advance(0);
      frames.current = [];
      tick(0);
      setReady(false);
      fail("La cámara se ha detenido por privacidad.");
    }
    async function open() {
      setReady(false);
      fail("");
      try {
        const size = { width: { ideal: 1920 }, height: { ideal: 1440 } };
        let media = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: facing }, ...size },
        });
        if (closed) return media.getTracks().forEach((t) => t.stop());
        const back = !food && facing === "environment";
        const option = back ? await ultraWide(media.getVideoTracks()[0]).catch(() => null) : null;
        if (closed) return media.getTracks().forEach((t) => t.stop());
        canWiden(!!option && !option.same);
        if (option && lens < 1) {
          try {
            if (option.zoom)
              await media.getVideoTracks()[0].applyConstraints({ advanced: [{ zoom: option.zoom }] });
            else if (option.device) {
              media.getTracks().forEach((t) => t.stop());
              media = await navigator.mediaDevices.getUserMedia({
                audio: false,
                video: { deviceId: { exact: option.device }, ...size },
              });
            }
          } catch {
            // Keep the normal lens when the wide one does not open.
            if (!media.active)
              media = await navigator.mediaDevices.getUserMedia({
                audio: false,
                video: { facingMode: { ideal: facing }, ...size },
              });
            canWiden(false);
          }
          if (closed) return media.getTracks().forEach((t) => t.stop());
        } else if (option?.zoom && lens >= 1) {
          await media
            .getVideoTracks()[0]
            .applyConstraints({ advanced: [{ zoom: 1 }] })
            .catch(() => {});
        }
        stream = media;
        player.srcObject = stream;
        stream.getVideoTracks()[0].onended = () => {
          if (closed) return;
          confirmView(null);
          select(null);
          setReady(false);
          advance(0);
          frames.current = [];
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
  }, [facing, attempt, lens]);
  function shoot() {
    select(null);
    const player = video.current;
    if (!player?.videoWidth || player.readyState < 2) {
      player?.srcObject?.getTracks().forEach((track) => track.stop());
      setReady(false);
      advance(0);
      frames.current = [];
      tick(0);
      fail("La cámara aún no tiene imagen. Vuelve a intentar.");
      return;
    }
    capture([snapshot(player, limit)]);
  }
  useEffect(() => {
    if (!step || !ready || error) return;
    const delay = step === 1 ? (food ? 400 : 1700) : food ? 570 : 650;
    let best;
    const timers = [120, 60, 0].map((lead) =>
      setTimeout(() => {
        const player = video.current;
        if (!player?.videoWidth || player.readyState < 2 || document.hidden) {
          if (lead) return;
          frames.current = [];
          advance(0);
          return;
        }
        best = burstSample(player, food ? 960 : 1024, best);
        if (lead) return;
        frames.current.push(best.frame);
        if (step < total) return advance(step + 1);
        const captured = frames.current;
        frames.current = [];
        advance(0);
        sweep(captured);
      }, delay - lead),
    );
    return () => timers.forEach(clearTimeout);
  }, [step, ready, error]);
  useEffect(() => {
    if (!count) return;
    const id = setTimeout(() => (count === 1 ? shoot() : tick(count - 1)), 1000);
    return () => clearTimeout(id);
  }, [count]);
  return html`<div class="nu-scan-live">
      <div class="nu-viewfinder">
        <video ref=${video} muted playsinline autoplay></video>
        ${!error && !step && html`<${Guide} side=${side} food=${food} other=${other} />`}
        ${ready && !error && html`<${LiveGuide} key=${facing + attempt + lens} video=${video} food=${food} side=${side} step=${step}
          picker=${chosen ? null : picker} onPick=${confirmView}
          unavailable=${() => { confirmView(null); select(null); setGuideFailed(true); }} />`}
        ${chosen && html`<${AcceptedView} chosen=${chosen} label=${poseTitle} />`}
        ${
          wide && !picker &&
          !count &&
          !step &&
          html`<button
            type="button"
            class="nu-lens"
            aria-label=${lens < 1 ? "Cambiar a 1×" : "Cambiar a 0,5× gran angular"}
            onClick=${() => {
              const next = lens < 1 ? 1 : 0.5;
              localStorage.setItem(LENS, String(next));
              setLens(next);
            }}
          >
            <span aria-pressed=${lens < 1}>0,5×</span><span aria-pressed=${lens >= 1}>1×</span>
          </button>`
        }
        <div class="nu-live-badge" aria-live="polite">
          <i />${
            picker
              ? autoStep
              : step
              ? food
                ? "Baja el móvil en arco"
                : step < 3
                  ? "Quédate de frente"
                  : "Gira hacia un costado"
              : remaining === 0
                ? "Serie completa"
                : shots.length > 1
                  ? food
                    ? "Otro ángulo del plato"
                    : "Otro ángulo del torso"
                  : side
                    ? "02 · " + secondLabel
                    : "01 · " + firstLabel
          }
        </div>
        ${!ready && !error && html`<span role="status">Abriendo cámara…</span>`}
        ${count > 0 && html`<strong role="status" key=${count}>${count}</strong>`}
        ${
          error &&
          html`<div class="nu-stack" role="alert">
            <p>${error}</p>
            <button class="nu-btn" onClick=${() => retry(attempt + 1)}>Reintentar</button>
            <label class="nu-file"
              >${ico("camera")} Abrir cámara
              <input
                type="file"
                accept="image/*"
                capture=${facing}
                disabled=${reading || !remaining}
                onChange=${importViews}
              />
            </label>
          </div>`
        }
      </div>
      ${
        sequence &&
        !step &&
        html`<div class="nu-takes">
          <div class="nu-roll" ref=${strip}>
            ${shots.map(
              ({ src }, i) =>
                html`<button
                  type="button"
                  aria-label=${"Quitar toma " + (i + 1)}
                  disabled=${!!picker || !!count || reading}
                  onClick=${() => {
                    keep(shots.filter((_, j) => i !== j));
                    explain("");
                  }}
                >
                  <img alt="" src=${src} /><i>×</i>
                </button>`,
            )}
            ${remaining > 0 && html`<span>${shots.length + 1}</span>`}
          </div>
          <div aria-live="polite">
            <b>${shots.length} / ${goal}</b>
            <small
              >${
                !shots.length
                  ? firstLabel + " y después " + secondLabel.toLowerCase()
                  : remaining
                    ? other ? "Otro perfil" : shots.length === 1
                      ? secondLabel
                      : "Ángulo distinto"
                    : "Listo"
              }</small
            >
          </div>
        </div>`
      }
      ${!food && !step && html`<div class="nu-pose-tip" role="status">
        <b>${poseTitle}</b><span>${instruction}</span>
      </div>`}
      <div class="nu-shoot">
        ${!food && html`<button type="button" class="nu-auto" aria-pressed=${!!picker}
          disabled=${!!chosen || !ready || !!step || reading || guideFailed || (!picker && !canStart)}
          onClick=${() => select(picker ? null : bestView(shots.length === 2 ? -shots[1].sign : 0))}>${picker ? "Parar" : "Auto"}</button>`}
        ${food && html`<button
          aria-label=${"Temporizador " + seconds + " segundos"}
          disabled=${!!count || !!step || reading}
          onClick=${() => timer(seconds === 3 ? 10 : seconds === 10 ? 0 : 3)}
        >
          ${ico("clock")}${seconds ? seconds + " s" : "0 s"}
        </button>`}
        <button
          class="nu-trigger"
          disabled=${!!chosen || !ready || !!error || !!step || reading || !remaining}
          aria-label=${count ? "Cancelar cuenta atrás" : "Capturar " + (food ? (side ? "lateral" : "plato") : side ? "perfil" : "frente")}
          onClick=${food ? () => (count ? tick(0) : seconds ? tick(seconds) : shoot()) : shoot}
        >
          <i class=${count ? "stop" : ""} />
        </button>
        <button
          aria-label="Cambiar cámara"
          disabled=${!!picker || !!count || !!step || reading}
          onClick=${() => flip(facing === "user" ? "environment" : "user")}
        >
          ${ico("refresh")}
        </button>
      </div>
    </div>
    ${
      shots.length > 0 && !picker &&
      html`<div class="nu-pair-next">
        <button type="button" class="nu-btn primary" disabled=${!!count || reading} onClick=${finish}>
          ${shots.length === 1 ? (food ? "Usar solo la primera foto" : "Seguir solo con el frente") : "Usar " + shots.length + " fotos"}
        </button>
        <small
          >${
            !remaining
              ? "Serie completa."
              : shots.length === 1
                ? food
                  ? "Baja el móvil y dispara de lado."
                  : "Gira de perfil y vuelve a disparar."
                : food
                  ? "Puedes seguir rodeando el plato."
                  : "Añade vistas entre el frente y el perfil."
          }
          Toca una miniatura para quitarla.</small
        >
      </div>`
    }
    ${!food && sequence && !picker && !shots.length && !step && html`<small>Auto elige el frente y los dos perfiles. Gira despacio tras cada OK verde. El vídeo se queda en el móvil.</small>`}
    ${
      sweep && !picker &&
      !shots.length &&
      ready &&
      !error &&
      !count &&
      !reading &&
      html`<div class="nu-sweep">
        ${step > 0 && html`<progress value=${step - 1} max=${total} />`}
        <button
          type="button"
          class="nu-btn"
          onClick=${() => {
            frames.current = [];
            advance(step ? 0 : 1);
          }}
        >
          ${step ? "Cancelar barrido · " + (step - 1) + "/" + total : food ? "Escanear en arco · 3 s" : "Medir con giro · 6 s"}
        </button>
        <small
          >${food ? "Empieza desde arriba y baja de lado sin perder el borde." : "Empieza de frente. Cuando aparezca «Gira», gira despacio hasta quedar de lado."}</small
        >
      </div>`
    }
    ${
      remaining > 0 && !picker &&
      !step &&
      html`<label class="nu-btn nu-file nu-gallery">
        ${ico("gallery")}${reading ? "Preparando…" : remaining > 1 ? "Elegir fotos · hasta " + remaining : "Elegir de Fotos"}
        <input
          type="file"
          accept="image/*"
          multiple=${remaining > 1}
          aria-label="Elegir de Fotos"
          disabled=${!!count || reading}
          onChange=${importViews}
        />
      </label>`
    }

    ${notice && html`<small role="alert">${notice}</small>`}
    ${
      food
        ? html`<div class="nu-scan-hint">
            <small>Guía local orientativa · El vídeo no se envía</small>
            ${cancel && html`<button class="nu-link" onClick=${cancel}>Volver sin capturar</button>`}
          </div>`
        : html`<div class="nu-scan-hint">
            <strong>${sequence ? "Auto · Frente y ambos perfiles" : "Auto · Elige la toma más clara"}</strong>
            <p>
              Encuadra de hombros a cadera. Espera al OK verde antes de girar. Puedes medir aunque solo se vea un borde del espejo.
            </p>
            <small
              >${kept ? "Solo se guardan en privado las fotos usadas en la medición." : "Solo en este dispositivo · La foto no se guarda."}</small
            >
            ${cancel && html`<button class="nu-link" onClick=${cancel}>Volver sin cambiar la toma</button>`}
          </div>`
    }`;
}
