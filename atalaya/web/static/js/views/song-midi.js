// A keyboard is an optional input. The output chosen for the backing band
// is independent, and only the player can transfer a take to the arrangement.
import { html, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { copyText } from "../share.js";
import { Portal, Sheet } from "../sheet.js";
import { MidiTake, supportsMidi } from "../songs-midi.js";
import { division } from "../songs-rhythm.js";
import { countOf } from "./song-arranger.js";

// iPadOS often reports a desktop Mac. This hint only chooses the help screen.
// Always use the actual Web MIDI implementation when one is present.
const appleTouch = /iPad|iPhone|iPod/.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isRoland = (device) => /go[: ]?piano/i.test(device?.name);

function MidiWebGuide({ songId, editor, close }) {
  const body = useRef(null);
  useLayoutEffect(() => { body.current.focus({ preventScroll: true }); }, []);
  // Build just this route. Never pass along a sign-in URL, query, credentials or draft.
  const url = `${location.origin}/#/casa/tools/canciones/${encodeURIComponent(songId)}/ensayo`;
  const canSave = editor.unsaved && !editor.info && !editor.saving && !editor.offline && !editor.conflict && !editor.hold;
  const blocked = !globalThis.isSecureContext ? "Abre Atalaya por HTTPS para usar el piano."
    : window.midiweb ? "Activa el acceso MIDI en MIDIWeb y vuelve a abrir el ensayo."
    : editor.offline ? "Vuelve a conectarte para abrir esta canción en otra aplicación."
    : editor.conflict || editor.hold ? "Vuelve al ensayo y revisa el conflicto antes de abrirlo en otra aplicación."
    : editor.saving ? "Guardando el arreglo en Atalaya…"
    : canSave ? "Guarda primero los cambios de este navegador para recuperarlos en MIDIWeb." : "";
  return html`<${Portal}><${Sheet} label="Piano MIDI" title="Piano MIDI" expanded onClose=${close}>
    <div class="sa-generator sa-midi" ref=${body} tabindex="-1">
      <p>Para leer las teclas por Bluetooth o USB, abre el ensayo en <b>MIDIWeb Browser</b>. Safari y Chrome en este dispositivo permiten usar el micrófono para medir el pulso.</p>
      ${blocked ? html`
        <p class="sg-warn" role="status">${blocked}</p>
        ${canSave && html`<button type="button" class="btn primary" onClick=${() => editor.save()}>Guardar en Atalaya</button>`}
        ${canSave && editor.error && html`<p class="sg-warn" role="alert">${editor.error}</p>`}`
        : html`
        <a class="btn primary" rel="noreferrer" href=${`midiweb://open-url?url=${encodeURIComponent(url)}&fullscreen=1`}><${Icon} name="external" />Abrir ensayo en MIDIWeb</a>
        <div class="sg-row">
          <a class="btn small" href="https://apps.apple.com/app/id6757226617" target="_blank" rel="noopener noreferrer">Ver en App Store</a>
          <button type="button" class="btn small" onClick=${() => copyText(url)}><${Icon} name="copy" />Copiar enlace</button>
        </div>
        <p class="sg-note">MIDIWeb es una app independiente. Si Atalaya te pide acceso, autoriza ese navegador y vuelve a abrir el enlace. El bucle de práctica se queda aquí.</p>`}
      <p class="sg-note">En MIDIWeb, pulsa <b>Piano MIDI</b>, permite el acceso y pulsa <b>Conectar por Bluetooth</b>. Elige <b>GO:PIANO MIDI</b>.</p>
      <button type="button" class="btn quiet" onClick=${close}>Volver al ensayo</button>
    </div>
  <//><//>`;
}

// https://midiweb.app/developers/ — opening setup is a separate user gesture.
// Only the MIDI input list can tell us whether pairing actually succeeded.
function BluetoothSetup() {
  const [unavailable, warn] = useState(false);
  const api = window.midiweb;
  if (!api?.bluetoothMIDIAvailable || typeof api.openBluetoothMIDI !== "function") return null;
  const setup = () => {
    try { warn(!api.openBluetoothMIDI()); }
    catch { warn(true); }
  };
  return html`<button class="btn primary" type="button" onClick=${setup}>Conectar por Bluetooth</button>
    ${unavailable ? html`<p role="alert" class="sg-warn">Abre Bluetooth en la barra de MIDIWeb y elige GO:PIANO MIDI.</p>`
      : html`<p class="sg-note">Elige GO:PIANO MIDI. Si no aparece, desconéctalo de otros equipos y comprueba el Bluetooth del piano.</p>`}`;
}

function useKeyboard(request, receive, pause) {
  const [inputs, setInputs] = useState(null);
  const [id, choose] = useState("");
  const [error, fail] = useState("");
  const [listening, listen] = useState(false);
  const latest = useRef();
  latest.current = { receive, pause };
  useLayoutEffect(() => {
    let active = true, access;
    const scan = () => {
      const devices = [...access.inputs.values()].filter((item) => item.state === "connected");
      const roland = devices.filter(isRoland);
      // A virtual input may be present before the player pairs the physical keyboard.
      const only = devices.length === 1 && !/^MIDIWeb\b/i.test(devices[0].name) && devices[0];
      const first = roland.length === 1 ? roland[0] : only;
      setInputs(devices);
      if (first) choose((previous) => previous || first.id);
    };
    request.then((result) => {
      if (!active) return;
      if (!result) return fail("No se pudo acceder al piano. Revisa el permiso MIDI del navegador o usa Detectar con el micrófono.");
      access = result;
      access.addEventListener("statechange", scan);
      window.addEventListener("focus", scan);
      scan();
    });
    return () => {
      active = false;
      window.removeEventListener("focus", scan);
      access?.removeEventListener("statechange", scan);
    };
  }, [request]);

  const port = inputs?.find((input) => input.id === id);
  useLayoutEffect(() => {
    if (!port) return;
    let opening = null;
    const message = (event) => {
      if (!document.hidden && port.state === "connected") latest.current.receive(event);
    };
    const release = () => {
      if (!opening) return;
      opening = null;
      port.removeEventListener("midimessage", message);
      port.close().catch(() => {});
      latest.current.pause();
      listen(false);
    };
    const connect = () => {
      if (document.hidden) return release();
      if (opening || port.state !== "connected") return;
      fail("");
      const pending = port.open();
      opening = pending;
      pending.then(() => {
        if (opening !== pending || port.state !== "connected" || document.hidden) return;
        port.addEventListener("midimessage", message);
        listen(true);
      }, () => {
        if (opening !== pending) return;
        opening = null;
        fail("No se pudo abrir la entrada MIDI. Comprueba el piano y vuelve a intentarlo.");
      });
    };
    connect();
    document.addEventListener("visibilitychange", connect);
    addEventListener("pagehide", release);
    addEventListener("pageshow", connect);
    return () => {
      document.removeEventListener("visibilitychange", connect);
      removeEventListener("pagehide", release);
      removeEventListener("pageshow", connect);
      release();
    };
  }, [port]);
  return { inputs, id, choose, port, error, listening };
}

function Keys({ pressed }) {
  return html`<div class="sa-midi-keys" aria-hidden="true">
    ${[0, 2, 4, 5, 7, 9, 11].map((n) => html`<i data-on=${String(pressed.includes(n))}></i>`)}
    ${[1, 3, 6, 8, 10].map((n, i) => html`<b style=${{ "--pos": i + (i < 2 ? 1 : 2) }} data-on=${String(pressed.includes(n))}></b>`)}
  </div>`;
}

function Capture({ request, close, part, meter, notation, limit, extra, accept }) {
  const [mode, setMode] = useState("chords");
  const [accents, setAccents] = useState(false);
  const [take] = useState(() => new MidiTake());
  const [view, draw] = useState(() => take.view(meter));
  const { chords, current, pressed, held, unknown, attacks, bpm, groove } = view;
  const row = useRef(null), body = useRef(null);
  const refresh = () => draw(take.view(meter));
  const pause = () => { take.pause(); refresh(); };
  const { inputs, id, choose, port, error, listening } = useKeyboard(request, (event) => {
    if (take.play(event.data, event.timeStamp / 1000, mode, limit)) refresh();
  }, pause);
  useLayoutEffect(() => {
    body.current.focus({ preventScroll: true });
  }, []);
  useLayoutEffect(() => {
    if (row.current) row.current.scrollTop = row.current.scrollHeight;
  }, [chords.length, mode]);
  const full = chords.length >= limit;
  const name = (chord) => showChord(chord, notation);
  const transfer = (value) => { close(); accept(value); };
  const message = !inputs ? "Esperando permiso MIDI…" : !port
    ? id ? "Piano desconectado. Vuelve a conectarlo o elige otra entrada." : inputs.length
      ? "Elige la entrada que vas a tocar." : "Conecta el piano por USB o Bluetooth MIDI en el dispositivo. Aparecerá aquí."
    : listening ? "Escuchando las teclas" : "Abriendo la entrada…";
  return html`<${Portal}><${Sheet} label="Piano MIDI" title="Piano MIDI" expanded
    subtitle=${`${part.name} · ${countOf(part.bars.length)} · ${meter}`} onClose=${close}>
    <div class="sa-generator sa-midi" ref=${body} tabindex="-1">
      ${inputs?.length > 0 && html`<select aria-label="Entrada MIDI" value=${id} onChange=${(event) => choose(event.target.value)}>
        ${!port && html`<option value=${id} disabled>Elegir entrada</option>`}
        ${inputs.map((item, i) => html`<option key=${item.id} value=${item.id}>${item.name || `Piano ${i + 1}`}</option>`)}
      </select>`}
      ${error ? html`<p class="sg-warn" role="alert">${error}</p>` : html`<p class="sg-note" role="status" data-listening=${String(listening)}>${message}</p>`}
      ${inputs && !(listening && isRoland(port)) && html`<${BluetoothSetup} />`}
      ${(port || chords.length || attacks) ? html`
        <${Pills} label="Captura MIDI" value=${mode} options=${[{ value: "chords", label: "Acordes", icon: "note" }, { value: "pulse", label: "Pulso", icon: "pulse" }]}
          onChange=${(next) => { pause(); setMode(next); }} />
        ${mode === "chords" ? html`
          <div class="sa-midi-read">
            <div><strong>${current ? name(current) : held ? "…" : name(chords.at(-1) || "") || "—"}</strong>
              <small>${held ? "Tocando" : chords.length ? "Último acorde" : "Sin acordes"}</small></div>
            <${Keys} pressed=${pressed} />
          </div>
          <p role="status" class=${unknown ? "sg-warn" : "sg-note"}>${full ? "Has llegado al límite de compases de esta parte."
            : unknown ? "No se ha añadido el acorde. Prueba con tres o cuatro notas a la vez y suelta todas las teclas."
            : "Toca un acorde y suelta todas las teclas. Cada acorde reconocido añade un compás."}</p>
          ${!!chords.length && html`
            <div class="sa-heading"><strong>${countOf(chords.length)}</strong>
              <button type="button" class="btn small" disabled=${!!held} onClick=${() => { take.chords.pop(); refresh(); }}><${Icon} name="undo" />Quitar último</button>
            </div>
            <ol class="sa-midi-bars" aria-label="Compases capturados" ref=${row}>
              ${chords.map((item, i) => html`<li><small>${i + 1}</small>${name(item)}</li>`)}
            </ol>
            <button type="button" class="btn primary" disabled=${!!held || chords.length > extra} onClick=${() => transfer({ chords, variation: true })}>Añadir variación</button>
            ${chords.length > extra && html`<p class="sg-note">No queda espacio para otra variación de este tamaño.</p>`}
            <button type="button" class="btn" disabled=${!!held} onClick=${() => transfer({ chords })}>Sustituir los compases de la parte</button>`}`
        : html`
          <div class="sa-midi-read">
            <div><strong>${bpm || "—"} <small>BPM</small></strong><small>${attacks} ${attacks === 1 ? "pulso reciente" : "pulsos recientes"}</small></div>
            <div class="sa-take-row" aria-hidden="true">
              ${[...(groove || "0".repeat(part.rows[2].length))].map((hit, i) => html`<i data-hit=${hit} data-beat=${String(i % division({ meter }) === 0)}></i>`)}
            </div>
          </div>
          <p class="sg-note">Marca al menos cinco pulsos regulares desde el primer tiempo. ${meter === "6/8" ? "En 6/8 toca dos pulsos grandes por compás." : ""} El tempo afecta a toda la canción.</p>
          ${groove && html`<label class="sr-check"><input type="checkbox" checked=${accents} onChange=${(event) => setAccents(event.target.checked)} />Pasar los acentos al charles de esta parte</label>`}
          <button type="button" class="btn primary" disabled=${!bpm} onClick=${() => transfer({ bpm, groove: accents && groove })}>${bpm ? `Usar ${bpm} BPM` : "Esperando un pulso estable"}</button>
          ${!!attacks && html`<button type="button" class="btn small" onClick=${() => { take.hits.length = 0; pause(); }}>Volver a medir</button>`}`}
      ` : null}
      <p class="sg-note">Las teclas se leen aquí mientras tienes abierto este panel. Para oír el acompañamiento en el Roland, elige GO:PIANO Audio como salida.</p>
      <button type="button" class="btn quiet" onClick=${close}>Cerrar sin cambios</button>
    </div>
  <//><//>`;
}

/** `taking(on)` is told while the keys are for this panel, and not for following the song. */
export function MidiButton({ disabled, editor, songId, taking, ...props }) {
  const [request, setRequest] = useState(null);
  const trigger = useRef(null);
  const open = () => {
    if (!supportsMidi()) return setRequest("guide");
    // Keep permission behind this user gesture, including retries.
    const ask = async () => {
      try { return await navigator.requestMIDIAccess({ sysex: false }); }
      catch { return null; }
    };
    setRequest(ask());
  };
  useLayoutEffect(() => {
    if (!request) return;
    const app = trigger.current.closest(".sa-rehearsal");
    app.inert = true;
    taking?.(true);
    return () => {
      app.inert = false;
      taking?.(false);
      trigger.current?.focus({ preventScroll: true });
    };
  }, [request]);
  if (!supportsMidi() && !appleTouch) return null;
  return html`<button type="button" class="btn small sa-midi-open" ref=${trigger} disabled=${disabled} onClick=${open}><${Icon} name="piano" />Piano MIDI</button>
    ${request === "guide" ? html`<${MidiWebGuide} editor=${editor} songId=${songId} close=${() => setRequest(null)} />`
      : request && html`<${Capture} ...${props} request=${request} close=${() => setRequest(null)} />`}`;
}
