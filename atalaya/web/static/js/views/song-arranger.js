// The editable part, channel strip and two alternative takes in Ensayo.
import { html, useEffect, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Portal, Sheet } from "../sheet.js";
import { KINDS, TRACKS, brief, cleanName, localChoices, parseBar, proposal, resizeBars } from "../songs-arrangement.js";
import { audible } from "../songs-band.js";
import { MIN_BPM, MAX_BPM, tapTempo } from "../songs-pulse.js";
import { DRUMS, PATTERNS, division, editHit } from "../songs-rhythm.js";
import { BASSES, samePattern, styleOf, stylesFor } from "../songs-styles.js";
import { toast } from "../store.js";
import { AuditionCue, useAudition } from "./song-audition.js";
import { useBases } from "./song-bases.js";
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
    ${editing === 0 && html`<label class="sr-check"><input type="checkbox" checked=${!!part.vary} onChange=${() => patch({ vary: !part.vary })} />Variar batería, bajo y guitarra en los compases pares</label>`}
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

function MixerTempo({ bpm, patch, locked, current }) {
  const taps = useRef([]), timeout = useRef();
  const [hint, show] = useState("");
  useEffect(() => () => clearTimeout(timeout.current), []);
  const tap = () => {
    const value = tapTempo(taps.current, performance.now() / 1000);
    if (value) patch({ bpm: value });
    show(value ? "Marcado" : taps.current.length < 3 ? `${taps.current.length} de 3` : "Sigue…");
    clearTimeout(timeout.current);
    timeout.current = setTimeout(() => show(""), 1600);
  };
  const step = (by) => {
    taps.current = [];
    show("");
    patch({ bpm: bpm + by });
  };
  return html`<div class="sa-tempo-pad" role="group" aria-label="Tempo de toda la canción">
    <button class="btn small" type="button" aria-label="Un BPM menos" disabled=${locked || bpm <= MIN_BPM} onClick=${() => step(-1)}>−</button>
    <output>${current && current !== bpm ? `${current} → ` : ""}${bpm} BPM</output>
    <button class="btn small" type="button" aria-label="Un BPM más" disabled=${locked || bpm >= MAX_BPM} onClick=${() => step(1)}>+</button>
    <button type="button" class="btn small" aria-label="Marcar tempo" title="Marca al menos tres pulsos" disabled=${locked} onClick=${tap}>
      <${Icon} name="pulse" />${hint || "Marcar"}</button>
  </div>`;
}

// A non-modal mixer leaves the transport and the sheet usable. Its position is
// clamped again when rotating the iPad or changing the size of the stage.
export function FloatingMixer({ plan, section, locked, mix, trigger, dismiss, reset, disableBacking, band }) {
  const box = useRef(null), grip = useRef(null), moved = useRef(false);
  // A fader belongs to the part under the finger when the gesture starts.
  // The transport can cross into the next part before the finger lifts.
  const [drag, setDrag] = useState(null);
  const { meter, bpm, parts } = plan;
  const held = drag ? parts.findIndex((one) => one.id === drag.part) : -1;
  const at = held < 0 ? section : held;
  const part = parts[at];
  const patch = (edits, stroke, everywhere) => mix(at, edits, stroke, everywhere);
  useLayoutEffect(() => {
    if (!drag) return;
    const release = (e) => {
      if (e.pointerId == null || e.pointerId === drag.pointer) setDrag(null);
    };
    const events = ["pointerup", "pointercancel", "blur", "pagehide"];
    for (const name of events) window.addEventListener(name, release);
    return () => { for (const name of events) window.removeEventListener(name, release); };
  }, [drag]);
  const hold = (e) => {
    if (!e.button && e.isPrimary && e.target.matches('.sa-strip input[type="range"]')) {
      setDrag({ part: part.id, pointer: e.pointerId });
    }
  };
  const [all, setAll] = useState(false);
  const bases = useBases().filter((base) => base.meter === meter);
  const [last, remember] = useState(null);
  const matches = (base) => samePattern(base.pattern, part);
  const base = bases.find((item) => item.name === last && matches(item)) ?? (!styleOf(part, meter) && bases.find(matches));
  const pick = (event) => {
    const value = event.target.value;
    const item = bases.find((one) => `base/${one.name}` === value);
    remember(item?.name);
    patch(item ? { base: item } : { style: value }, null, all);
  };
  const place = (x, y, protect = false) => {
    const el = box.current;
    const { width: w, height: h } = el.getBoundingClientRect();
    x = Math.max(8, Math.min(innerWidth - w - 8, x));
    y = Math.max(8, Math.min(innerHeight - h - 8, y));
    if (protect) {
      const play = trigger.current.closest(".sa-transport").querySelector(".sa-play").getBoundingClientRect();
      if (x + w > play.left && x < play.right && y + h > play.top && y < play.bottom) {
        if (play.bottom + h + 16 <= innerHeight) y = play.bottom + 8;
        else if (play.left >= w + 16) x = Math.max(8, trigger.current.getBoundingClientRect().left - w - 8);
        else if (play.top >= h + 16) y = play.top - h - 8;
      }
    }
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
  };
  useLayoutEffect(() => {
    const transport = trigger.current.closest(".sa-transport");
    // On a landscape tablet, scroll the mixer before covering Play or Stop.
    const fitHeight = () => {
      const top = transport.getBoundingClientRect().bottom + 8;
      let room = innerHeight - top - 8;
      if (room < 230) {
        const play = transport.querySelector(".sa-play").getBoundingClientRect();
        room = play.left >= box.current.offsetWidth + 16 ? innerHeight - 16 :
          Math.max(136, play.top - 16, innerHeight - play.bottom - 16);
      }
      box.current.style.setProperty("--room", `${Math.floor(room)}px`);
      return top;
    };
    // Rotation may move the existing desk into the scrolling phone page.
    // Measure after that move and avoid resizing a box in its own observer.
    let frame;
    const fit = () => {
      frame = null;
      if (!box.current?.isConnected || !transport.clientWidth) return;
      const top = fitHeight();
      if (moved.current) place(box.current.offsetLeft, box.current.offsetTop, true);
      else place(innerWidth - box.current.offsetWidth - 18, top, true);
    };
    const schedule = () => { frame ??= requestAnimationFrame(fit); };
    const scroll = (e) => { if (e.target.contains?.(transport)) schedule(); };
    fit();
    const watch = new ResizeObserver(schedule);
    watch.observe(box.current);
    watch.observe(transport);
    const close = (e) => {
      if (e.key !== "Escape" || document.querySelector('[role="dialog"]')) return;
      e.preventDefault();
      e.stopPropagation();
      dismiss();
      trigger.current.focus({ preventScroll: true });
    };
    addEventListener("keydown", close, true);
    addEventListener("resize", schedule);
    addEventListener("scroll", scroll, true);
    return () => {
      watch.disconnect();
      cancelAnimationFrame(frame);
      removeEventListener("keydown", close, true);
      removeEventListener("resize", schedule);
      removeEventListener("scroll", scroll, true);
    };
  }, []);
  const grab = (event) => {
    if (event.button || !event.isPrimary) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    grip.current = { x: event.clientX - box.current.offsetLeft, y: event.clientY - box.current.offsetTop };
  };
  const move = (event) => {
    if (grip.current && event.currentTarget.hasPointerCapture(event.pointerId)) {
      moved.current = true;
      place(event.clientX - grip.current.x, event.clientY - grip.current.y);
    }
  };
  const drop = () => {
    if (!grip.current) return;
    grip.current = null;
    if (box.current) place(box.current.offsetLeft, box.current.offsetTop, true);
  };
  const pending = band.cursor && !locked && at === section && (band.cursor.bpm !== bpm || !samePattern(band.cursor.pattern, part));
  return html`<aside class="sa-floating" ref=${box} aria-label="Mezclador de instrumentos" onPointerDown=${hold}>
    <div class="sa-grab">
      <button type="button" aria-label="Mover mezclador" onPointerDown=${grab} onPointerMove=${move}
        onPointerUp=${drop} onPointerCancel=${drop} onlostpointercapture=${drop}
        onKeyDown=${(e) => {
          const by = { ArrowRight: [24, 0], ArrowLeft: [-24, 0], ArrowDown: [0, 24], ArrowUp: [0, -24] }[e.key];
          if (!by) return;
          moved.current = true;
          e.preventDefault();
          e.stopPropagation();
          place(box.current.offsetLeft + by[0], box.current.offsetTop + by[1], true);
        }}><${Icon} name="grip" /><span>Mezcla · ${part.name}</span></button>
      <button type="button" class="round" aria-label="Cerrar mezclador" onClick=${dismiss}><${Icon} name="x" /></button>
    </div>
    <${MixerTempo} bpm=${bpm} current=${band.cursor?.bpm} locked=${locked} patch=${patch} />
    <label class="sr-check"><input type="checkbox" checked=${all} onChange=${(e) => setAll(e.target.checked)} />Aplicar cambios a toda la canción</label>
    <label class="sa-style-select">
      <span>Estilo${pending && html`<small class="sa-mix-pending" role="status" title="El cambio entra a compás">A compás</small>`}</span>
      <select aria-label=${reset ? "Estilo en directo" : "Estilo de ensayo"} onChange=${pick}
        value=${base ? `base/${base.name}` : styleOf(part, meter)?.id || ""}>
        <option value="" disabled>${reset ? "Del ensayo" : "Personalizado"}</option>
        ${bases.length > 0 && html`<optgroup label="Mis bases · solo patrón">
          ${bases.map((item) => html`<option value=${`base/${item.name}`}>${item.name}</option>`)}
        </optgroup>`}
        ${stylesFor(meter).map((one) => html`<option value=${one.id}>${one.name}</option>`)}
      </select>
    </label>
    <${Mixer} part=${part} meter=${meter} patch=${(edits, stroke) => patch(edits, stroke, all)} compact />
    ${reset ? html`<div class="sa-mix-foot">
      <label class="sr-check"><input type="checkbox" checked=${band.countIn} disabled=${band.playing} onChange=${(e) => band.config({countIn: e.target.checked})} />Entrada</label>
      <button class="btn small" type="button" onClick=${() => { remember(null); reset(); }}>Restaurar mezcla</button>
    </div><${Output} output=${band.output} disabled=${band.playing} />
    <p class="sg-note">El tempo afecta a toda la canción. Al salir del directo se recupera el ensayo.</p>
    <button type="button" class="btn" onClick=${disableBacking}><${Icon} name="mute" />Apagar acompañamiento</button>` :
    html`<p class="sg-note">El tempo se guarda en toda la canción. ${all ? "La mezcla se guarda en todas las partes." : "La mezcla se guarda en esta parte."}</p>`}
  </aside>`;
}

export function Generator({ id, plan, part, ai, initialStyle, canDuplicate, band, notation, accept, close }) {
  const [mode, setMode] = useState(ai && !initialStyle ? "ai" : "local");
  const [baseId, setBaseId] = useState(initialStyle || styleOf(part, plan.meter)?.id || "");
  const [style, setStyle] = useState("");
  const [energy, setEnergy] = useState(1);
  const harmonic = part.bars.some((bar) => bar.length);
  const [tracks, setTracks] = useState(() => !harmonic ? ["drums"] : initialStyle ? ["drums", "bass"] : ["guitar", "strings"]);
  const [choices, setChoices] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const audition = useAudition(band);
  const playing = audition.picked?.key;
  const warning = band.output.warning || audition.error;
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
  const clear = () => { audition.stop(); setChoices([]); setError(""); };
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
  const listen = (take, i) => playing === i ? audition.stop() : audition.listen(plan, take, i, i ? "Propuesta B" : "Propuesta A");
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
      ${comparing && html`<${MutedMonitor} volume=${band.volume} change=${audition.volume} /><${AuditionCue} audition=${audition} notation=${notation} />`}
      ${comparing && warning && html`<p class="sg-warn" role="alert">${warning}</p>`}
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
