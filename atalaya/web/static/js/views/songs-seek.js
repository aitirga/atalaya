// A song that is not here: looked for by its title, who sings it or some of its words, and chosen among those found
// (the server's side is songs/finder.py). Several can be added one after another without leaving. While singing
// (`live`) the one chosen goes in the queue, and nothing leads away from the stage.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { find } from "../../songbook/find.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { Search, SongWords } from "./songs-cards.js";

const HERE = 3; // of the house's, shown while writing

// What was found last, if the sheet is closed to look at one of them.
let kept = { asked: "", found: null, deep: false };

/** One of those found: how it begins, and all its words when it is tapped. */
function Offer({ one, open, busy, home, live, onOpen, onTake }) {
  const lines = one.verses.flat().filter(Boolean);
  return html`<li class="card sk-offer" data-open=${open ? "" : null}>
    <button type="button" class="sk-look" aria-expanded=${String(open)} onClick=${onOpen}>
      <b>${one.title}</b>
      <small>${[one.author, one.source && `Con acordes de ${one.source}`].filter(Boolean).join(" · ") || "Popular"}</small>
      ${!open && html`<span>${lines.slice(0, 2).join(" / ")}</span>`}
    </button>
    ${live ? html`<button type="button" class=${`btn small${one.taken ? "" : " primary"}`} disabled=${busy || one.taken} aria-label=${`A la cola: ${one.title}${one.author && `, de ${one.author}`}`} onClick=${onTake}><${Icon} name=${one.taken ? "check" : "plus"} />${one.taken ? "En la cola" : "A la cola"}</button>`
      : one.here ? html`<a class="btn small" href=${`${home}/${one.here}`}><${Icon} name="check" />Abrir</a>`
      : html`<button type="button" class="btn small primary" disabled=${busy} aria-label=${`Añadir ${one.title}${one.author && `, de ${one.author}`}`} onClick=${onTake}><${Icon} name="plus" />Añadir</button>`}
    ${open && html`<div class="sk-words">${one.verses.map((verse) => html`<p>${verse.map((line) => html`${line}<br />`)}</p>`)}</div>`}
  </li>`;
}

export function SeekSheet({ songs, ai, asked: from = "", home, live = false, seek, onAdded, onWrite, onClose }) {
  const [words, setWords] = useState(from || kept.asked);
  const [state, setState] = useState(from && from !== kept.asked ? { asked: "", found: null, deep: false } : kept);
  const [busy, setBusy] = useState(""); // "seek" | "deep" | the key of the one being added
  const [problem, setProblem] = useState("");
  const [open, setOpen] = useState(null);
  const turn = useRef(0);
  useEffect(() => { kept = state; }, [state]);
  const asked = words.trim();
  const look = async (deep = false) => {
    if (asked.length < 3) return;
    const mine = ++turn.current;
    document.activeElement?.blur(); // the keyboard leaves room for what is found
    setBusy(deep ? "deep" : "seek");
    setProblem("");
    setOpen(null);
    try {
      let { found } = await seek({ words: asked, deep });
      if (mine !== turn.current) return;
      let deeper = deep;
      if (!found.length && !deep && ai) { // not a title that anybody knows: whose words are they?
        setBusy("deep");
        ({ found } = await seek({ words: asked, deep: true }));
        deeper = true;
      }
      if (mine === turn.current) setState({ asked, found, deep: deeper });
    } catch (error) {
      if (mine === turn.current) setProblem(error.message);
    }
    if (mine === turn.current) setBusy("");
  };
  const first = useRef(true);
  useEffect(() => {
    if (first.current && from && from !== kept.asked) look();
    first.current = false;
  }, []);
  const take = async (one) => {
    setBusy(one.key);
    setProblem("");
    try {
      const answer = await seek({ take: one.key, live });
      onAdded(answer);
      setState((now) => ({ ...now, found: now.found.map((other) => (other.key === one.key ? { ...other, here: answer.id, taken: true } : other)) }));
      toast(live ? `En la cola: ${one.title}` : answer.here ? `Ya la tenías: ${one.title}` : `Añadida: ${one.title}`);
    } catch (error) {
      setProblem(error.message);
    }
    setBusy("");
  };
  const { found } = state;
  const current = found && state.asked === asked;
  const mine = asked.length > 1 && !current ? find(songs, asked).slice(0, HERE) : [];
  return html`<${Sheet} expanded title="Buscar una canción" label="Buscar una canción nueva" onClose=${onClose} className="sk-sheet">
    <form class="sk-top" onSubmit=${(event) => { event.preventDefault(); look(); }}>
      <${Search} value=${words} onChange=${setWords} label="Título, quién la canta o un trozo de la letra" focus=${!from} />
      <button class="sg-primary" disabled=${asked.length < 3 || busy === "seek" || busy === "deep"}>Buscar</button>
    </form>
    ${mine.length > 0 && !busy && html`<section><h4>Ya las tienes</h4><ul class="sk-mine">${mine.map(({ song, line }) => html`<li key=${song.id}><a href=${`${home}/${song.id}`}><${SongWords} song=${song} line=${line} query=${asked} /><${Icon} name="chevron" /></a></li>`)}</ul></section>`}
    <div aria-live="polite">
      ${busy === "seek" && html`<p class="sk-busy">Buscando «${asked}»…</p>`}
      ${busy === "deep" && html`<p class="sk-busy">El agente averigua qué canción es… Puede tardar un minuto.</p>`}
      ${problem && html`<p class="sg-warn" role="alert">${problem}</p>`}
      ${current && !["seek", "deep"].includes(busy) && html`
        ${found.length > 0 ? html`<ul class="sk-found">${found.map((one) => html`<${Offer} key=${one.key} one=${one} open=${open === one.key} busy=${!!busy} home=${home} live=${live}
            onOpen=${() => setOpen(open === one.key ? null : one.key)} onTake=${() => take(one)} />`)}</ul>`
          : html`<p class="card empty">No encuentro «${asked}». Prueba con el título exacto o con quien la canta.</p>`}
        <div class="sg-row sk-more">
          ${ai && !state.deep && html`<button type="button" class="btn small" onClick=${() => look(true)}><${Icon} name="sparkles" />No es ninguna de estas</button>`}
          ${onWrite && html`<button type="button" class="btn small" onClick=${() => onWrite(asked)}><${Icon} name="pen" />Escribirla o pegarla</button>`}
        </div>
        ${found.some((one) => !one.source) && html`<p class="sg-note">Llegan con la letra. Los acordes se buscan solos al añadirla.</p>`}`}
    </div>
  <//>`;
}
