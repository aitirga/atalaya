// The chords others have written for a song: looked for by its title in the chord sites, by the agent all over the web
// or in a text one pastes, and put over its own words before taking them (ChordSearch). And what they say of the chords it already has, one line at a time
// (Tips): nothing changes until it is said yes to.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { chordLabel, keyOf, shiftSong, showChord } from "../../songbook/model.js";
import { Line, SongSheet } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";
import { editedLine, splitTips, stands, takeTip, tipName } from "../song-tips.js";
import { toast } from "../store.js";
import { songsApi } from "./songs.js";
import { Tone } from "./song-tone.js";

const percent = (share) => `${Math.round(share * 100)} %`;
const by = ({ source, artist }) => [artist, source].filter(Boolean).join(" · ");

/** «Kitarraz Kantuak», with its link. */
export const Credit = ({ source }) => html`<p class="sg-note sf-credit">Fuente · ${source.url ? html`<a href=${source.url} target="_blank" rel="noopener noreferrer">${source.name}</a>` : source.name}${[source.title, source.artist].filter(Boolean).map((text) => ` · ${text}`)}</p>`;

export function ChordSearch({ id, song, notation, ai, onTake, onClose }) {
  const [asked, setAsked] = useState(song.title);
  const [pasting, setPasting] = useState(null); // the text or the address being pasted
  const [links, setLinks] = useState([]);
  const [complete, setComplete] = useState(true);
  const [url, setUrl] = useState("");
  const [visited, setVisited] = useState(null); // the source that was opened to copy from it
  const [busy, setBusy] = useState(""); // "search" | "web" | "paste"
  const [found, setFound] = useState(null);
  const [problem, setProblem] = useState("");
  const [said, setSaid] = useState(""); // what the agent says of its search
  const [seen, setSeen] = useState(null); // the one being looked at
  const [steps, setSteps] = useState(0);
  const turn = useRef(0);
  const look = async (what, body) => {
    const mine = ++turn.current;
    setBusy(what);
    setProblem("");
    try {
      const answer = await songsApi(`/${id}/chords`, "POST", { song, ...body });
      if (mine !== turn.current) return;
      if (what !== "paste") {
        setFound(answer.found);
        setLinks(answer.links || []);
        setComplete(answer.complete !== false);
        setSaid(what === "web" ? answer.note || "" : "");
      }
      if (what === "paste" && answer.found.length) open(answer.found[0]);
      if (what === "paste" && !answer.found.length) setProblem("Ahí no hay acordes que casen con tu letra.");
    } catch (error) {
      if (mine === turn.current) setProblem(error.message);
    }
    if (mine === turn.current) setBusy("");
  };
  const open = (one) => {
    setSteps(0);
    setSeen(one);
  };
  // The page of a source is opened to copy from it: coming back, what was copied is one tap away.
  const visit = (item) => {
    setPasting(pasting ?? "");
    setUrl(item.url);
    setVisited(item);
  };
  const paste = async () => {
    let text = "";
    try { text = await navigator.clipboard.readText(); } catch { /* said below: it can still be pasted by hand */ }
    if (!text.trim()) return setProblem("No hay texto copiado, o el navegador no deja leerlo. Pégalo en el recuadro.");
    setPasting(text);
    return look("paste", { text, url: url.trim() });
  };
  const search = (web = false, refresh = false) => look(web ? "web" : "search", { refresh, ...(asked.trim() && asked.trim() !== song.title && { words: asked.trim() }), ...(web && { web }) });
  useEffect(() => {
    search();
    return () => { turn.current++; };
  }, []);
  if (seen) {
    const shown = { ...song, key: seen.key, capo: 0, sections: seen.sections };
    const take = () => {
      const source = { name: seen.source, url: seen.url, title: seen.title, artist: seen.artist };
      const { key, sections } = steps ? shiftSong(shown, steps) : shown;
      onTake({ key, sections, source });
      onClose();
      toast("Acordes puestos. Puedes deshacerlo arriba.");
    };
    return html`<${Sheet} expanded title=${seen.title || song.title} subtitle=${by(seen)} label="Acordes encontrados" onClose=${onClose} className="sf-sheet">
      <div class="sf-tools"><button type="button" class="btn small" onClick=${() => setSeen(null)}><${Icon} name="back" />Todos</button>
        <${Tone} song=${shown} steps=${steps} notation=${notation} onShift=${(by) => setSteps((now) => (now + by + 12) % 12)} /></div>
      <${Credit} source=${{ ...seen, name: seen.source }} />
      <p class="sg-note">${seen.count} acordes · Coincide el ${percent(seen.fit)} de la letra. Las partes sin coincidencia quedan en blanco.</p>
      <div class="card sf-paper"><${SongSheet} song=${shown} notation=${notation} steps=${steps} /></div>
      <div class="sf-foot"><button type="button" class="sg-primary" onClick=${take}><${Icon} name="check" />Usar estos acordes</button></div>
    <//>`;
  }
  return html`<${Sheet} expanded title="Buscar acordes" subtitle="Compara las versiones sobre tu letra" label="Buscar acordes" onClose=${onClose} className="sf-sheet">
    <form class="sf-search" onSubmit=${(event) => { event.preventDefault(); search(false, true); }}>
      <input type="search" value=${asked} maxlength="120" aria-label="Título o nombre alternativo" placeholder="Título o nombre alternativo" enterkeyhint="search" onInput=${(event) => setAsked(event.target.value)} />
      <button class="round" aria-label="Buscar" disabled=${!!busy || !asked.trim()}><${Icon} name="search" /></button>
    </form>
    ${busy && html`<p class="card empty" role="status">${busy === "web" ? "El agente busca por toda la web y comprueba cada página con tu letra. Suele tardar un minuto." : busy === "paste" ? "Leyendo los acordes…" : "Buscando en los cancioneros y las webs de acordes…"}</p>`}
    ${problem && html`<p class="card empty" role="alert">${problem}</p>`}
    ${!busy && !complete && html`<p class="sg-note" role="status">Alguna fuente no respondió. Puedes repetir la búsqueda.</p>`}
    ${!busy && !problem && found && !found.length && !links.length && html`<p class="card empty">Sin coincidencias. Prueba con otro título o pega tu hoja con acordes.</p>`}
    ${!busy && said && html`<p class="sg-note" role="status">${said}</p>`}
    ${!busy && found?.length > 0 && html`<ul class="sf-list">${found.map((one, i) => html`<li key=${i}><button type="button" class="card sf-one" onClick=${() => open(one)}>
      <span class="grow"><b>${one.title || "Sin título"}</b><small>${by(one)}</small>
        <span class="sf-chords">${one.chords.slice(0, 7).map((name) => html`<i key=${name}>${showChord(name, notation)}</i>`)}</span></span>
      <span class="sf-fit"><b>${percent(one.fit)}</b><small>de tu letra</small>${one.full >= one.fit + 0.1 && html`<small>${percent(one.full)} con las iguales</small>`}${one.same !== null && html`<small>${percent(one.same)} como los tuyos</small>`}</span>
      <${Icon} name="chevron" />
    </button></li>`)}</ul>`}
    ${!busy && links.length > 0 && html`<section class="sf-references">
      <h3>Fuentes para revisar</h3>
      <p class="sg-note">Estas no se han podido leer desde aquí. Abre una, copia la letra con sus acordes y vuelve para pegarla.</p>
      <ul class="sf-list">${links.map((item) => html`<li key=${item.url}>
        <a class="card sf-one" href=${item.url} target="_blank" rel="noopener noreferrer" aria-current=${visited?.url === item.url ? "true" : null} onClick=${() => visit(item)}>
          <span class="grow"><b>${item.title}</b><small>${[item.name, item.artist || item.via].filter(Boolean).join(" · ")}</small></span>
          <${Icon} name="globe" />
        </a>
      </li>`)}</ul>
    </section>`}
    ${pasting === null
      ? html`<div class="sf-more"><button type="button" class="btn small" onClick=${() => setPasting("")}><${Icon} name="copy" />Pegar mi hoja</button>
          ${ai && html`<button type="button" class="btn small" disabled=${!!busy} title="Busca otros títulos, cancioneros en PDF y blogs. Usa tu cuenta de ChatGPT o Claude si está conectada." onClick=${() => search(true)}><${Icon} name="sparkles" />Que lo busque el agente</button>`}</div>`
      : html`<form class="sf-paste" onSubmit=${(event) => { event.preventDefault(); if (pasting.trim()) look("paste", { text: pasting, url: url.trim() }); }}>
          ${navigator.clipboard?.readText && html`<button type="button" class="sg-primary" disabled=${!!busy} onClick=${paste}><${Icon} name="copy" />${visited ? `Pegar lo copiado de ${visited.name}` : "Pegar lo copiado"}</button>`}
          <label>Enlace de la fuente (opcional)<input type="url" maxlength="300" placeholder="https://…" value=${url} onInput=${(event) => setUrl(event.target.value)} /></label>
          <label>Tu letra con los acordes encima o entre corchetes<textarea rows="6" spellcheck="false" value=${pasting} onInput=${(event) => setPasting(event.target.value)}></textarea></label>
          <span class="sg-row"><button class="btn small primary" disabled=${!!busy || !pasting.trim()}>Vista previa</button><button type="button" class="btn small" onClick=${() => { setPasting(null); setUrl(""); setProblem(""); }}>Cancelar</button></span>
        </form>`}
  <//>`;
}

// ---- what they say of the chords there are ----------------------------------------------------------

const Fresh = ({ notation }) => ({ chord, label, push }) => html`<b class=${`sb-chord${chord.fresh ? " sf-fresh" : ""}`} style=${push ? `left:${(push / 0.82).toFixed(3)}em` : null}>${label || chordLabel(chord, { notation })}</b>`;

export function Tips({ id, song, told, notation, update, onRefused, onClose }) {
  const [queue] = useState(() => splitTips(told.tips.filter((tip) => stands(song, tip))));
  const [also, setAlso] = useState(!queue[0].length); // the ones that look done on purpose, too
  const [settled, setSettled] = useState([]); // marks said yes or no to
  const tips = (also ? queue.flat() : queue[0]).filter((tip) => !settled.includes(tip.mark) && stands(song, tip));
  const total = (also ? queue.flat() : queue[0]).length;
  const tip = tips[0];
  const Chord = useRef(null);
  Chord.current ??= Fresh({ notation });
  const refuse = (some) => {
    setSettled([...settled, ...some.map((one) => one.mark)]);
    songsApi(`/${id}/tips`, "POST", { song, no: some.map((one) => one.mark) }).then((answer) => onRefused(answer.told), (error) => toast(error.message));
  };
  const accept = () => {
    update((now) => {
      const next = takeTip(now, tip);
      if (!told.source || next.source || next === now) return next;
      return { ...next, source: { name: told.source, url: told.url, title: told.title, artist: told.artist } };
    });
    setSettled([...settled, tip.mark]);
  };
  const left = queue[1].filter((one) => !settled.includes(one.mark) && stands(song, one)).length;
  const from = told.source ? `Comparado con ${[told.source, told.artist].filter(Boolean).join(", ")}` : "";
  if (!tip) {
    return html`<${Sheet} title="Repasado" label="Propuestas para los acordes" onClose=${onClose} className="sf-sheet"><div class="sf-done">
      <p>No queda nada por mirar${!also && left ? ". Hay además acordes distintos que parecen cosa tuya." : "."}</p>
      <span class="sg-row sg-center">${!also && left > 0 && html`<button type="button" class="btn" onClick=${() => setAlso(true)}>Ver ${left === 1 ? "el otro" : `los otros ${left}`}</button>`}<button type="button" class="btn primary" onClick=${onClose}>Listo</button></span></div><//>`;
  }
  const first = tip.lines[0];
  const lines = tip.kind === "fill" ? tip.lines.filter((one) => one.s === first.s) : [first];
  const same = tip.kind === "fill" ? 0 : tip.lines.length - 1;
  const draw = (line) => html`<${Line} line=${line} notation=${notation} mine Chord=${Chord.current} />`;
  return html`<${Sheet} expanded title=${tipName(tip, song)} subtitle=${from} label="Propuestas para los acordes" onClose=${onClose} className="sf-sheet">
    ${told.url && html`<${Credit} source=${{ ...told, name: told.source }} />`}
    <div class="sf-count"><span>${total - tips.length + 1} de ${total}</span>${tip.yours && html`<span class="sg-tag quiet">Parece cosa tuya</span>`}${told.steps > 0 && tip.kind !== "fill" && html`<span class="sg-tag quiet">Pasado a tu tono${keyOf(song) ? `, ${showChord(keyOf(song), notation)}` : ""}</span>`}</div>
    ${tip.kind !== "fill" && html`<div class="card sf-line"><small>Ahora</small><div class="sb-sheet">${draw(song.sections[first.s].lines[first.l])}</div></div>`}
    <div class="card sf-line new"><small>Quedaría</small><div class="sb-sheet">${lines.map((one) => html`<div key=${one.l}>${draw(editedLine(song.sections[one.s].lines[one.l], one.edits))}</div>`)}</div></div>
    ${same > 0 && html`<p class="sg-note">También en ${same === 1 ? "la otra parte igual" : `las otras ${same} partes iguales`}.</p>`}
    <div class="sf-foot"><button type="button" class="btn" onClick=${() => refuse([tip])}>${tip.kind === "swap" ? "Dejar el mío" : "Dejarlo así"}</button><button type="button" class="btn primary" onClick=${accept}><${Icon} name="check" />${tip.kind === "swap" ? "Cambiarlo" : "Ponerlo"}</button></div>
    ${tips.length > 1 && html`<button type="button" class="btn small quiet sf-all" onClick=${() => refuse(tips)}>Dejar los ${tips.length} como están</button>`}
  <//>`;
}
