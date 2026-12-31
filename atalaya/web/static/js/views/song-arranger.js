// The editable part, channel strip and two alternative takes in Ensayo.
import { html, useEffect, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Portal, Sheet } from "../sheet.js";
import { KINDS, TRACKS, brief, cleanName, localChoices, parseBar, proposal, resizeBars } from "../songs-arrangement.js";
import { audible, playBand } from "../songs-band.js";
import { DRUMS, PATTERNS, division, editHit } from "../songs-rhythm.js";
import { BASSES, styleOf, stylesFor } from "../songs-styles.js";
import { toast } from "../store.js";
import { MutedMonitor, Output } from "./song-output.js";
import { BassPicker } from "./song-styles.js";
import { songsApi } from "./songs.js";

export const countOf = (n) => `${n} ${n === 1 ? "compás" : "compases"}`;

/** One bar is as wide in every part, so the strips show the shape of the song. */
export function Parts({ plan, total, selected, cursor, select, add, canAdd }) {
  const longest = Math.max(...plan.parts.map((part) => part.bars.length));
  return html`<section class="sa-parts card" aria-label="Estructura de la canción">
    <div class="sa-heading"><div class="sa-title"><h3>Partes</h3><small>${total}</small></div>
      <button type="button" class="btn small" disabled=${!canAdd} onClick=${add}><${Icon} name="plus" />Añadir parte</button></div>
    <div class="sa-sequence">
      ${plan.parts.map((part, i) => html`<button type="button" key=${part.id} data-kind=${part.kind}
        style=${{ "--bars": part.bars.length, "--share": part.bars.length / longest, "--at": cursor?.section === i && !cursor.count ? cursor.bar + 1 : 0 }}
        aria-pressed=${String(selected === part.id)} aria-current=${cursor?.section === i ? "step" : null} onClick=${() => select(part.id)}>
        <span class="sa-part-name"><span>${String(i + 1).padStart(2, "0")}</span><b title=${part.name}>${part.name}</b></span>
        <span class="sa-part-info"><small>${countOf(part.bars.length)}</small>
          <span class="sa-mini" aria-hidden="true">${part.on.map((on, n) => html`<i data-track=${n} data-on=${String(on)}></i>`)}</span></span>
        <span class="sa-length" aria-hidden="true"></span>
      </button>`)}
    </div>
  </section>`;
}

function Field({ value, label, commit, max, numeric = false, disabled = false, placeholder = "" }) {
  const [draft, setDraft] = useState(null);
  const cancel = useRef(false);
  return html`<input aria-label=${label} value=${draft ?? value} maxlength=${max} disabled=${disabled}
    placeholder=${placeholder} inputmode=${numeric ? "numeric" : "text"} autocomplete="off" autocorrect="off" spellcheck=${false}
    onInput=${(e) => setDraft(e.target.value)}
    onKeyDown=${(e) => {
      if (e.key === "Escape") cancel.current = true;
      if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); e.target.blur(); }
    }}
    onBlur=${(e) => {
      if (!cancel.current && draft !== null && e.target.value !== String(value)) commit(e.target.value);
      cancel.current = false;
      setDraft(null);
    }} />`;
}

export function BarEditor({ part, index, length, maxBars, notation, loop, cursor, patch, move, remove, duplicate, canDuplicate, groove, applyGroove }) {
  const [sure, setSure] = useState(false);
  const resize = (count) => {
    if (!Number.isInteger(count) || count < 1 || count > maxBars) return toast(`Elige entre 1 y ${maxBars} compases.`);
    if (count !== part.bars.length) patch({ bars: resizeBars(part.bars, count) }, null, true);
  };
  const write = (value, at) => {
    const chords = parseBar(value);
    if (!chords) return toast(`Compás ${at + 1} sin cambios. Escribe hasta cuatro acordes separados por espacios.`);
    patch({ bars: part.bars.map((bar, i) => i === at ? chords : bar) });
  };
  return html`<section class="sa-bar-editor card">
    <div class="sa-heading">
      <h3>${KINDS[part.kind]} · ${index + 1} de ${length}</h3>
      <div class="sg-row sa-order">
        <button type="button" class="round" disabled=${index === 0} title="Mover antes" aria-label="Mover antes" onClick=${() => move(-1)}><${Icon} name="up" /></button>
        <button type="button" class="round" disabled=${index === length - 1} title="Mover después" aria-label="Mover después" onClick=${() => move(1)}><${Icon} name="down" /></button>
        <button type="button" class="btn small" disabled=${!canDuplicate} onClick=${duplicate}><${Icon} name="copy" />Variación</button>
        ${length > 1 && html`<button type="button" class=${sure ? "btn small" : "round"} aria-label=${sure ? "Confirmar quitar parte" : "Quitar parte"} data-sure=${sure || null}
          onClick=${() => sure ? remove() : setSure(true)} onBlur=${() => setSure(false)}><${Icon} name="trash" />${sure && "Quitar"}</button>`}
      </div>
    </div>
    <div class="sa-fields">
      <label>Nombre<${Field} value=${part.name} max=${48} label="Nombre de la parte" commit=${(value) => patch({ name: cleanName(value) || KINDS[part.kind] })} /></label>
      <label>Tipo<select aria-label="Tipo de parte" value=${part.kind} onChange=${(e) => {
        const kind = e.target.value;
        patch({ kind, name: part.name === KINDS[part.kind] ? KINDS[kind] : part.name });
      }}>${Object.entries(KINDS).map(([value, name]) => html`<option value=${value}>${name}</option>`)}</select></label>
      <label>Compases<span class="sa-count">
        <button type="button" aria-label="Quitar compás" disabled=${part.bars.length === 1} onClick=${() => resize(part.bars.length - 1)}>−</button>
        <${Field} label="Compases de la parte" max=${2} value=${part.bars.length} numeric commit=${(value) => resize(Number(value))} />
        <button type="button" aria-label="Añadir compás" disabled=${part.bars.length >= maxBars} onClick=${() => resize(part.bars.length + 1)}>+</button>
      </span></label>
    </div>
    <div class="sa-bars">
      ${part.bars.map((bar, i) => {
        const names = bar.map((name) => showChord(name, notation));
        const text = names.join(" ");
        const playing = cursor?.bar === i && cursor.chords === bar;
        return html`<label key=${i} data-loop=${loop?.partial && i >= loop.first && i <= loop.last ? "true" : null}
          data-playing=${String(playing)} data-size=${text.length > 17 ? "full" : text.length > 6 ? "wide" : "short"}>
          <span>${i + 1}</span>
          <${Field} max=${116} label=${`Acordes del compás ${i + 1}`} placeholder="—" value=${text} commit=${(value) => write(value, i)} />
          <span class="sa-voicing" aria-hidden="true">${names.length ? names.map((name, j) =>
            html`<b data-current=${String(playing && cursor.chord === j)}>${name}</b>`) : "—"}</span>
        </label>`;
      })}
    </div>
    <p class="sg-note">Hasta cuatro acordes por compás, separados con espacios. En blanco suena solo la batería. Al añadir compases se repite la secuencia.</p>
    ${groove && html`<button type="button" class="btn small" onClick=${applyGroove}><${Icon} name="pulse" />Pasar los acentos del micro al charles</button>`}
  </section>`;
}

const labels = [...DRUMS, ...TRACKS.slice(1).map((item) => item.label)];
export function Mixer({ part, meter, patch, generate, measuring, compact = false }) {
  const [editing, edit] = useState(null);
  const replace = (list, at, value) => list.map((one, i) => i === at ? value : one);
  const track = TRACKS[editing];
  const steps = division({ meter });
  const harmonic = part.bars.some((bar) => bar.length);
  const pattern = track && html`<div class="sa-steps">
    <div class="sa-heading"><b>${track.label}</b>
      ${editing === 2 && html`<${Pills} label="Técnica de guitarra" value=${part.guitar} options=${[{ value: "strum", label: "Rasgueo" }, { value: "pick", label: "Arpegio" }]} onChange=${(guitar) => patch({ guitar })} />`}
      ${editing === 0 && html`<select aria-label="Ritmo de batería"
        value=${PATTERNS.find((one) => one.meter === meter && one.rows.every((row, i) => row === part.rows[i]))?.name || ""}
        onChange=${(e) => {
          const chosen = PATTERNS.find((one) => one.name === e.target.value);
          if (chosen) patch({ rows: [...chosen.rows, ...part.rows.slice(3)] });
        }}>
        <option value="" disabled>Personalizado</option>
        ${PATTERNS.filter((one) => one.meter === meter).map((one) => html`<option value=${one.name}>${one.name}</option>`)}
      </select>`}
    </div>
    ${editing === 0 && html`<label class="sr-check"><input type="checkbox" checked=${!!part.fills} onChange=${() => patch({ fills: !part.fills })} />Remates de batería</label>`}
    ${editing === 1 && html`<${BassPicker} value=${part.bass} change=${(bass) => patch({ bass })} />`}
    <div class="sr-grid" style=${{ "--steps": part.rows[0].length }}>
      <span></span>${[...part.rows[0]].map((_, i) => html`<b>${i % steps ? "·" : 1 + i / steps}</b>`)}
      ${track.rows.map((n) => html`<span>${labels[n]}</span>${[...part.rows[n]].map((cell, j) => html`<button type="button" data-hit=${cell}
        aria-label=${`${labels[n]}, paso ${j + 1}, ${["sin ataque", "suave", "acento"][cell]}`}
        onClick=${() => patch({ rows: editHit(part, n, j).rows })}>${["", "•", "›"][cell]}</button>`)}`)}
    </div>
    <p class="sg-note">Toca para alternar entre ningún ataque, suave y acento.${part.on[editing] ? "" : ` Activa ${track.label.toLowerCase()} para oír el cambio.`}</p>
  </div>`;
  return html`<section class="sa-mix card">
    ${!compact && html`<div class="sa-heading">
      <div class="sa-title"><h3>Instrumentos</h3><small>${part.on.filter(Boolean).length} de ${TRACKS.length} pistas · ${part.name}</small></div>
      <button type="button" class="btn small sa-generate" disabled=${measuring} onClick=${generate}><${Icon} name="sparkles" />Generar</button>
    </div>`}
    ${TRACKS.map(({ key, label, rows }, i) => html`<div key=${key} class="sa-strip" data-track=${i} data-on=${String(part.on[i])}>
      <button type="button" class="sa-toggle" aria-pressed=${String(part.on[i])} aria-label=${label} onClick=${() => patch({ on: replace(part.on, i, !part.on[i]) })}>
        <${Icon} name=${part.on[i] ? "volume" : "plus"} />${label}
      </button>
      <input type="range" min="0" max="100" value=${part.levels[i]} aria-label=${`Volumen de ${label.toLowerCase()}`} style=${{ "--fill": part.levels[i] / 100 }}
        onInput=${(e) => patch({ levels: replace(part.levels, i, +e.target.value) }, `level-${i}`)} />
      <output>${part.levels[i]}</output>
      ${!compact && html`<button type="button" class="sa-grid-toggle" aria-label=${`Patrón de ${label.toLowerCase()}`} aria-expanded=${String(editing === i)} onClick=${() => edit(editing === i ? null : i)}>
        <span>${[...part.rows[rows[0]]].map((_, j) => html`<i data-hit=${Math.max(...rows.map((n) => +part.rows[n][j]))} data-beat=${String(j % steps === 0)}></i>`)}</span><${Icon} name="down" />
      </button>`}
    </div>${editing === i && pattern}`)}
    ${!harmonic && html`<p class="sg-warn">Esta parte no tiene acordes. Añade alguno para oír bajo, guitarra, cuerdas o fondo.</p>`}
    ${!compact && html`<p class="sg-note">Toca el nombre para añadir o silenciar una pista y el patrón para editarla.</p>`}
  </section>`;
}

// A non-modal mixer leaves the transport and the sheet usable. Its position is
// clamped again when rotating the iPad or changing the size of the stage.
export function FloatingMixer({ part, meter, patch, trigger, dismiss, reset, disableBacking, band }) {
  const box = useRef(null), grip = useRef(null);
  const [all, setAll] = useState(false);
  const place = (x, y) => {
    const el = box.current;
    el.style.left = `${Math.max(8, Math.min(innerWidth - el.offsetWidth - 8, x))}px`;
    el.style.top = `${Math.max(8, Math.min(innerHeight - el.offsetHeight - 8, y))}px`;
  };
  useLayoutEffect(() => {
    const transport = trigger.current.closest(".sa-transport");
    // On a landscape tablet, scroll the mixer before covering Play or Stop.
    const fitHeight = () => {
      const top = transport.getBoundingClientRect().bottom + 8;
      box.current.style.setProperty("--room", `${Math.max(230, innerHeight - top - 8)}px`);
      return top;
    };
    const top = fitHeight();
    place(innerWidth - box.current.offsetWidth - 18, top);
    const fit = () => place(box.current.offsetLeft, box.current.offsetTop);
    const resize = () => { fitHeight(); fit(); };
    const watch = new ResizeObserver(fit);
    watch.observe(box.current);
    const close = (e) => {
      if (e.key !== "Escape" || document.querySelector('[role="dialog"]')) return;
      e.preventDefault();
      e.stopPropagation();
      dismiss();
      trigger.current.focus({ preventScroll: true });
    };
    addEventListener("keydown", close, true);
    addEventListener("resize", resize);
    return () => {
      watch.disconnect();
      removeEventListener("keydown", close, true);
      removeEventListener("resize", resize);
    };
  }, []);
  const grab = (event) => {
    if (event.button || !event.isPrimary) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    grip.current = { x: event.clientX - box.current.offsetLeft, y: event.clientY - box.current.offsetTop };
  };
  const move = (event) => {
    if (grip.current && event.currentTarget.hasPointerCapture(event.pointerId)) place(event.clientX - grip.current.x, event.clientY - grip.current.y);
  };
  return html`<aside class="sa-floating" ref=${box} aria-label="Mezclador de instrumentos">
    <div class="sa-grab">
      <button type="button" aria-label="Mover mezclador" onPointerDown=${grab} onPointerMove=${move}
        onLostPointerCapture=${() => { grip.current = null; }}
        onKeyDown=${(e) => {
          const by = { ArrowRight: [24, 0], ArrowLeft: [-24, 0], ArrowDown: [0, 24], ArrowUp: [0, -24] }[e.key];
          if (!by) return;
          e.preventDefault();
          e.stopPropagation();
          place(box.current.offsetLeft + by[0], box.current.offsetTop + by[1]);
        }}><${Icon} name="grip" /><span>Mezcla · ${part.name}</span></button>
      <button type="button" class="round" aria-label="Cerrar mezclador" onClick=${dismiss}><${Icon} name="x" /></button>
    </div>
    ${reset && html`<label class="sr-check"><input type="checkbox" checked=${all} onChange=${(e) => setAll(e.target.checked)} />Aplicar cambios a toda la canción</label>`}
    ${reset && html`<label class="sa-style-select">Estilo
      <select aria-label="Estilo en directo" value=${styleOf(part, meter)?.id || ""}
        onChange=${(e) => patch({ style: e.target.value }, null, all)}>
        <option value="" disabled>Del ensayo</option>
        ${stylesFor(meter).map((one) => html`<option value=${one.id}>${one.name}</option>`)}
      </select>
    </label>`}
    <${Mixer} part=${part} meter=${meter} patch=${(edits, stroke) => patch(edits, stroke, all)} compact />
    ${reset ? html`<div class="sa-mix-foot">
      <label class="sr-check"><input type="checkbox" checked=${band.countIn} disabled=${band.playing} onChange=${(e) => band.config({countIn: e.target.checked})} />Entrada</label>
      <button class="btn small" type="button" onClick=${reset}>Restaurar mezcla</button>
    </div><${Output} output=${band.output} disabled=${band.playing} />
    <p class="sg-note">Al cambiar de canción vuelve la mezcla del ensayo.</p>
    <button type="button" class="btn" onClick=${disableBacking}><${Icon} name="mute" />Apagar acompañamiento</button>` :
    html`<p class="sg-note">Estos niveles se guardan en la parte que está sonando.</p>`}
  </aside>`;
}

export function Generator({ id, plan, part, ai, initialStyle, canDuplicate, volume, changeVolume, sink, warning, accept, close }) {
  const [mode, setMode] = useState(ai && !initialStyle ? "ai" : "local");
  const [baseId, setBaseId] = useState(initialStyle || styleOf(part, plan.meter)?.id || "");
  const [style, setStyle] = useState("");
  const [energy, setEnergy] = useState(1);
  const harmonic = part.bars.some((bar) => bar.length);
  const [tracks, setTracks] = useState(() => !harmonic ? ["drums"] : initialStyle ? ["drums", "bass"] : ["guitar", "strings"]);
  const [choices, setChoices] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [playing, setPlaying] = useState(-1);
  const body = useRef(null);
  const comparing = choices.length > 0;
  // If the connection drops with the form open, preserve the text for later.
  // Returning online must never turn a local request into a remote one.
  useEffect(() => { if (!ai) setMode("local"); }, [ai]);
  const remote = ai && mode === "ai";
  useLayoutEffect(() => {
    // The form can be taller than a phone. Show both takes immediately and keep
    // the user's settings when going back to adjust them.
    const sheet = body.current?.closest(".panel-body");
    if (!sheet) return;
    sheet.scrollTop = 0;
    body.current.focus({ preventScroll: true });
  }, [comparing]);
  const steps = division(plan);
  const player = useRef(null);
  const [audioError, setAudioError] = useState("");
  const stop = () => {
    player.current?.close();
    player.current = null;
    setPlaying(-1);
  };
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); stop(); };
  }, []);
  useEffect(() => { if (warning) { stop(); setAudioError(""); } }, [warning]);
  const clear = () => { stop(); setChoices([]); setError(""); setAudioError(""); };
  const generate = async () => {
    clear();
    setBusy(true);
    try {
      const pair = !remote ? localChoices(plan, part, tracks, energy, Math.random, baseId, choices)
        : (await songsApi(`/${id}/arrangement/generate`, "POST", brief(plan, part, tracks, style))).choices;
      setChoices(pair.map((choice) => proposal(part, choice, tracks)));
    } catch (problem) {
      setError(problem.status ? problem.message : "No se pudo generar. Comprueba la red o prueba el generador local.");
    } finally { setBusy(false); }
  };
  const listen = (take, i) => {
    stop();
    if (playing === i) return;
    setAudioError("");
    const failed = () => { stop(); setAudioError("No se pudo iniciar el audio. Comprueba la salida elegida."); };
    try {
      const preview = { ...plan, parts: [take] };
      player.current = playBand({ read: () => preview, startId: take.id, countIn: false, loop: true, volume, sink, position: () => {}, done: stop, failed });
      setPlaying(i);
    } catch { failed(); }
  };
  return html`<${Portal}><${Sheet} label="Generar acompañamiento" title="Generar acompañamiento" expanded
    subtitle=${`${part.name} · ${countOf(part.bars.length)} · ${plan.meter} · ${plan.bpm} BPM`} onClose=${close}>
    <div class="sa-generator" ref=${body} tabindex="-1">
      ${!comparing && html`
      ${ai ? html`<${Pills} label="Generador" disabled=${busy} value=${mode} options=${[{ value: "ai", label: "IA de Atalaya", icon: "sparkles" }, { value: "local", label: "Local" }]} onChange=${(next) => { clear(); setMode(next); }} />`
        : html`<p class="sg-note">Generador local activo. Para generar por texto necesitas conexión y la IA de Atalaya.</p>`}
      <strong>Elige las pistas que quieres crear</strong>
      <div class="sg-row">${TRACKS.map(({ key, label }) => html`<button type="button" class="btn small" disabled=${busy || (!harmonic && key !== "drums")}
        aria-pressed=${String(tracks.includes(key))} onClick=${() => { clear(); setTracks(tracks.includes(key) ? tracks.filter((t) => t !== key) : [...tracks, key]); }}>${label}</button>`)}
      </div>
      ${!harmonic && html`<p class="sg-note">Para acompañamientos con armonía, añade acordes en los compases de esta parte.</p>`}
      ${remote ? html`<label>¿Cómo quieres que suene?
        <textarea disabled=${busy} rows="3" maxLength="240" value=${style} onInput=${(e) => { clear(); setStyle(e.target.value); }} placeholder="Guitarra arpegiada y cuerdas largas, con espacio para el piano"></textarea>
        </label>
        <p class="sg-note">Se enviarán tu descripción, compás, tempo, tipo y longitud de la parte, patrones y pistas elegidas. La letra, los acordes y el audio quedan fuera.</p>`
        : html`<label class="sa-style-select">Estilo de partida
          <select value=${baseId} onChange=${(e) => setBaseId(e.target.value)}>
            <option value="">Automático</option>
            ${stylesFor(plan.meter).map((one) => html`<option value=${one.id}>${one.name}</option>`)}
          </select></label>
        <strong>Intensidad</strong>
        <${Pills} label="Intensidad" options=${["Suave", "Media", "Alta"].map((label, value) => ({ label, value }))} value=${energy} onChange=${(n) => { clear(); setEnergy(n); }} />
        <p class="sg-note">El generador local combina acentos de tus patrones con ritmos de práctica. Funciona sin enviar datos.</p>`}
      <button type="button" class="sg-primary" disabled=${busy || !tracks.length} aria-busy=${String(busy)} onClick=${generate}><${Icon} name="sparkles" />${busy ? "Creando dos propuestas…" : remote ? "Generar con IA" : "Generar dos propuestas"}</button>
      `}
      ${comparing && html`<div class="sa-heading">
        <button type="button" class="btn small" onClick=${clear}><${Icon} name="back" />Ajustar</button>
        <strong role="status">Compara A y B</strong>
        ${!remote && html`<button type="button" class="btn small" onClick=${generate}>Otra pareja</button>`}
      </div>
      <p class="sg-note">En color, los cambios entre las dos mezclas. Aplicar solo modifica las pistas elegidas.</p>`}
      ${error && html`<p class="sg-warn" role="alert">${error}</p>`}
      ${comparing && html`<${MutedMonitor} volume=${volume} change=${(level) => { changeVolume(level); player.current?.volume(level); }} />`}
      ${comparing && (warning || audioError) && html`<p class="sg-warn" role="alert">${warning || audioError}</p>`}
      ${choices.map((take, i) => {
        const name = i ? "B" : "A", other = choices[1 - i];
        return html`<div class="sa-take" data-take=${name} data-playing=${String(playing === i)}>
          <div class="sa-heading"><strong>Propuesta ${name}</strong>
            <button type="button" class="btn small" disabled=${!audible(take)} onClick=${() => listen(take, i)}><${Icon} name=${playing === i ? "stop" : "play"} />${playing === i ? "Parar" : "Escuchar"} ${name}</button>
          </div>
          ${TRACKS.filter((track) => tracks.includes(track.key)).map((track) => track.rows.map((n) => html`<div class="sa-take-row">
            <span>${labels[n]}${track.key === "guitar" && html`<small data-differs=${String(take.guitar !== other?.guitar)}>${take.guitar === "pick" ? "Arpegio" : "Rasgueo"}</small>`}
              ${track.key === "bass" && html`<small data-differs=${String(take.bass !== other?.bass)}>${BASSES.find((one) => one.value === take.bass)?.label}</small>`}</span>
            ${[...take.rows[n]].map((hit, j) => html`<i data-hit=${hit} data-beat=${String(j % steps === 0)} data-differs=${String(!!other && hit !== other.rows[n][j])}></i>`)}
          </div>`))}
          <div class="sg-row sa-take-actions"><button type="button" class="btn small primary" onClick=${() => accept(take, "")}>Aplicar ${name}</button>
            <button type="button" class="btn small" disabled=${!canDuplicate} onClick=${() => accept(take, name)}>Añadir variación ${name}</button>
          </div>
        </div>`;
      })}
      <button type="button" class="btn quiet" onClick=${close}>Cerrar sin cambios</button>
    </div>
  <//><//>`;
}
