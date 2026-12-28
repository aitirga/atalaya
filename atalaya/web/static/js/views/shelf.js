// The physical games Aitor owns (game_shelf.py): photos in, a ranking of what is worth selling out.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { canSeeExpenses, photo } from "./expenses.js";
import { dearer, fooled, Inocente, victim } from "./inocente.js";
import { ago, drawn, followed, headline, matches, movement, moving, lately, newest, ranking, together, totals, worths } from "../shelf-model.js";

/** The owner's alone, as his work expenses. */
export const canSeeShelf = canSeeExpenses;

const api = "api/shelf";
const money = (n) => n.toLocaleString("es-ES", { style: "currency", currency: "EUR", maximumFractionDigits: n < 20 && n % 1 ? 2 : 0 });
const icon = (name) => html`<${Icon} name=${name}/>`;
const about = (game) => [game.platform, game.region, game.edition].filter(Boolean).join(" · ");
const STATES = { sealed: "Precintado", complete: "Completo", box: "Falta algo", loose: "Suelto" };
const KINDS = { sold: "Vendido", asking: "Pide", shop_sells: "En tienda", shop_pays: "Te paga" };

async function request(path = "", method = "GET", data) {
  const file = data instanceof Blob;
  const response = await fetch(api + path, { method, cache: "no-store", body: file ? data : data && JSON.stringify(data),
    headers: file || !data ? {} : { "Content-Type": "application/json" } });
  if (!response.ok) throw new Error(response.status === 413 ? "La foto pesa demasiado" : (await response.text()).slice(0, 150));
  return response.json();
}

function Cover({ game }) {
  return game.cover ? html`<img class="sh-cover" loading="lazy" alt="" src=${`${api}/photos/${game.cover}`}/>`
    : html`<i class="sh-cover">${icon("gamepad")}</i>`;
}

function Moving({ game }) {
  const { text, tone } = movement(game);
  return html`<small class=${"sh-move " + tone}>${tone === "up" || tone === "down" ? icon(tone) : null}${text}</small>`;
}

function Row({ game, place, open }) {
  const price = game.sold ? money(game.sold.price) : game.worth == null ? "—" : money(game.worth);
  return html`<button class="sh-row" onClick=${() => open(game.id)}>
    ${place && html`<b class=${"sh-place" + (place < 4 ? " top" : "")}>${place}</b>`}
    <${Cover} game=${game}/>
    <span><strong>${game.title}</strong><small>${about(game)}</small>
      ${game.sold ? html`<small>Vendido ${ago(game.sold.at)}</small>` : html`<${Moving} game=${game}/>`}</span>
    <b class="sh-price">${price}</b>
  </button>`;
}

const day = (at, how = { day: "numeric", month: "short" }) => new Date(at * 1000).toLocaleDateString("es-ES", how);
const signed = (n) => (Math.abs(n) < 1 ? "Sin cambios" : `${n > 0 ? "+" : "−"}${money(Math.abs(n))}`);
const path = (places) => places.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
const RANGES = [{ value: 90, label: "3 meses" }, { value: 365, label: "1 año" }, { value: 9999, label: "Todo" }];

/** The whole shelf as one line; a finger or the mouse on it reads any day. */
function Evolution({ games }) {
  const [range, choose] = useState(365);
  const [at, read] = useState(null);
  const now = Date.now() / 1000;
  const start = Math.min(now, ...followed(games).flatMap((g) => newest(g.history).map((p) => p.at)));
  const tracked = (now - start) / 86400;
  const ranges = RANGES.filter((one, i) => tracked > (i ? RANGES[i - 1].value : 0));
  const points = together(games, now - range * 86400, now);
  if (!points.length) return html`<div class="card sh-evolution"><h3>Evolución</h3>
    <p class="sh-hint">Aquí irá la línea de lo que vale tu estantería. Empieza con las próximas consultas de precio.</p></div>`;
  const places = drawn(points, 320, 120, 10), shown = at == null ? points.length - 1 : Math.min(at, points.length - 1);
  const move = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    read(Math.round(Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) * (points.length - 1)));
  };
  const [x, y] = places[shown];
  return html`<div class="card sh-evolution">
    <h3>Evolución</h3>
    <p><strong>${at == null ? signed(points.at(-1).value - points[0].value) : money(points[shown].value)}</strong>
      <small>${at == null ? `desde el ${day(points[0].at, { day: "numeric", month: "long" })}` : day(points[shown].at, { day: "numeric", month: "long", year: "numeric" })}</small></p>
    <div class="sh-plot" onPointerDown=${move} onPointerMove=${move} onPointerLeave=${() => read(null)} onPointerUp=${(e) => e.pointerType !== "mouse" && read(null)} onPointerCancel=${() => read(null)}>
      <svg viewBox="0 0 320 120" preserveAspectRatio="none" role="img" aria-label=${`De ${money(points[0].value)} a ${money(points.at(-1).value)}`}>
        <defs><linearGradient id="sh-fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0"/><stop offset="1"/></linearGradient></defs>
        <polygon points=${`0,120 ${path(places)} 320,120`}/><polyline points=${path(places)}/>
        ${at != null && html`<line x1=${x} x2=${x} y1="0" y2="120"/>`}
      </svg>
      <i style=${{ left: `${x / 3.2}%`, top: `${y / 1.2}%` }}></i>
    </div>
    <footer><small>${day(points[0].at)} · ${money(points[0].value)}</small><small>hoy · ${money(points.at(-1).value)}</small></footer>
    ${ranges.length > 1 && html`<${Pills} label="Periodo" value=${ranges.some((r) => r.value === range) ? range : ranges.at(-1).value} onChange=${choose} options=${ranges}/>`}
    <small class="sh-fine">Suma de los juegos que tienes ahora. Los que llegaron después cuentan con su primer precio.</small>
  </div>`;
}

function Card({ game, open }) {
  const points = lately(game.history, Date.now() / 1000);  // the same months as its «Sube 12 %»
  const places = points.length > 1 ? drawn(points, 100, 34) : [[0, 17], [100, 17]];
  return html`<button class=${"sh-card " + moving(game)} onClick=${() => open(game.id)}>
    <span><${Cover} game=${game}/><span><strong>${game.title}</strong><small>${game.platform}</small></span></span>
    <svg class=${points.length > 1 ? "" : "still"} viewBox="0 0 100 34" preserveAspectRatio="none" aria-hidden="true">
      ${points.length > 1 && html`<polygon points=${`0,34 ${path(places)} 100,34`}/>`}<polyline points=${path(places)}/></svg>
    <b class="sh-price">${game.worth == null ? "—" : money(game.worth)}</b><${Moving} game=${game}/>
  </button>`;
}

const FIRST = 24;

/** Every game with its own line, and the ones that moved a tap away. */
function Following({ games, open, children }) {
  const [only, filter] = useState("");
  const [words, search] = useState("");
  const [whole, unfold] = useState(false);
  const own = games.filter((g) => g.status === "ok" && !g.sold);
  const of = (way) => own.filter((g) => moving(g) === way).length;
  const list = own.filter((g) => (!only || moving(g) === only) && matches(g, words))
    .sort((a, b) => (only ? Math.abs(b.change) - Math.abs(a.change) : (b.worth ?? -1) - (a.worth ?? -1)) || a.title.localeCompare(b.title, "es"));
  return html`<div class="sh-following">
    <${Evolution} games=${games}/>
    ${children}
    <h3>Juego a juego <small>· últimos 3 meses</small></h3>
    <${Pills} label="Qué juegos" value=${only} onChange=${filter} options=${[{ value: "", label: "Todos", hint: String(own.length) },
      { value: "up", label: "Suben", icon: "up", hint: String(of("up")) }, { value: "down", label: "Bajan", icon: "down", hint: String(of("down")) }]}/>
    ${own.length > 8 && html`<input class="sh-search" type="search" placeholder="Buscar juego o consola" aria-label="Buscar" value=${words} onInput=${(e) => search(e.target.value)}/>`}
    <div class="sh-cards">${(whole ? list : list.slice(0, FIRST)).map((g) => html`<${Card} key=${g.id} game=${g} open=${open}/>`)}</div>
    ${!list.length && html`<p class="sh-hint">${words ? "No hay ninguno." : only === "up" ? "Ninguno ha subido en los últimos meses." : "Ninguno ha bajado en los últimos meses."}</p>`}
    ${list.length > FIRST && !whole && html`<button class="sh-btn" onClick=${() => unfold(true)}>Ver los ${list.length}</button>`}
  </div>`;
}

/** The year in a sheet: what the shelf is worth, what moved and what to sell. The server makes it (game_prices.briefing). */
function Briefing({ year, open, close }) {
  const done = year.year < new Date().getFullYear();
  const rows = (title, list, last) => list.length > 0 && html`<div class="sh-list"><h3>${title}</h3>${list.map((row) => html`<button class="sh-row" key=${row.id} onClick=${() => open(row.id)}>
    <${Cover} game=${row}/><span><strong>${row.title}</strong><small>${row.platform}</small></span>${last(row)}</button>`)}</div>`;
  const change = (row) => html`<span class="sh-from"><b class="sh-price">${signed(row.worth - row.before)}</b><small>${money(row.before)} → ${money(row.worth)}</small></span>`;
  const figures = [[String(year.games), year.games === 1 ? "juego" : "juegos"], [String(year.added), year.added === 1 ? "nuevo" : "nuevos"],
    [year.sold.games ? money(year.sold.euros) : "0", year.sold.games === 1 ? "de 1 venta" : year.sold.games ? `de ${year.sold.games} ventas` : "ventas"]];
  return html`<${Sheet} expanded label="Briefing" title=${done ? `Tu ${year.year} en juegos` : `${year.year}, hasta hoy`}
    subtitle=${`Del ${day(year.from, { day: "numeric", month: "long" })} al ${day(year.to - 1, { day: "numeric", month: "long" })}`} onClose=${close} className="sh-panel">
    <div class="sh-game sh-year">
      <div class="sh-worth"><small>Tu estantería vale</small><strong>≈ ${money(year.worth)}</strong><small>${Math.abs(year.moved) < 1 ? "Igual que al empezar." : `${signed(year.moved)} en ese tiempo.`}</small></div>
      <div class="sh-figures">${figures.map(([n, what]) => html`<span key=${what}><b>${n}</b><small>${what}</small></span>`)}</div>
      ${rows("Para vender ahora", year.best, (row) => html`<b class="sh-price">${money(row.worth)}</b>`)}
      ${rows("Los que más suben", year.up, change)}
      ${rows("Los que más bajan", year.down, change)}
      ${!year.up.length && !year.down.length && html`<p class="sh-hint">Ningún precio se ha movido más de un 5 %.</p>`}
    </div><//>`;
}

/** The readings of one kind, sales or asking prices, as a line from the first day. */
function Trend({ game }) {
  const points = newest(game.history);
  if (points.length < 2) return html`<p class="sh-hint">Aquí verás cómo cambia el precio con las próximas consultas.</p>`;
  const values = points.map((p) => p.value), low = Math.min(...values), high = Math.max(...values);
  const first = points[0].at, last = points.at(-1).at;
  const x = (at) => 6 + ((at - first) / Math.max(1, last - first)) * 308;
  const y = (value) => (high === low ? 40 : 70 - ((value - low) / (high - low)) * 58);
  const line = points.map((p) => `${x(p.at).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  return html`<figure class="sh-trend">
    <svg viewBox="0 0 320 80" role="img" aria-label=${`De ${money(values[0])} a ${money(values.at(-1))}`}>
      <polyline points=${line}/>${points.map((p) => html`<circle key=${p.at} cx=${x(p.at)} cy=${y(p.value)} r="3.5"/>`)}
    </svg>
    <figcaption><small>${day(first)} · ${money(values[0])}</small><small>${day(last)} · ${money(values.at(-1))}</small></figcaption>
  </figure>`;
}

function Offers({ game }) {
  if (!game.offers.length) return null;
  return html`<div class="sh-offers"><h3>Precios encontrados</h3>
    ${game.offers.map((o, i) => html`<a key=${i} href=${o.url} target="_blank" rel="noopener noreferrer">
      <span><strong>${o.site}</strong><small>${o.title}</small></span>
      <span><b>${money(o.price)}</b><small>${KINDS[o.kind]}${o.date ? " · " + o.date.split("-").reverse().slice(0, 2).join("/") : ""}</small></span>
    </a>`)}</div>`;
}

function Game({ game, run, close }) {
  const [draft, set] = useState(null);
  const [selling, sell] = useState(null);
  const review = game.status === "review";
  const form = draft || (review ? game : null);
  const busy = game.looking || (game.status === "ok" && !game.next);
  const last = newest(game.history).at(-1);
  const field = (key, label, required) => html`<label>${label}<input value=${form[key]} maxLength="120" required=${required}
    onInput=${(e) => set({ ...form, [key]: e.target.value })}/></label>`;
  const put = (body) => run(`/${game.id}`, "PUT", body);
  const keepForm = async (event) => {
    event.preventDefault();
    const { title, platform, region, edition, state } = form;
    if (await put({ title, platform, region, edition, state })) { set(null); if (review) close(); }
  };
  return html`<${Sheet} expanded label=${game.title || "Juego"} title=${game.title || "¿Qué juego es?"} subtitle=${about(game)} onClose=${close} className="sh-panel">
    <div class="sh-game">
      ${game.photo && html`<a class="sh-photo" href=${`${api}/photos/${game.photo}`} target="_blank"><img alt="Foto del juego" src=${`${api}/photos/${game.cover}`}/></a>`}
      ${game.doubt && html`<p class="sh-doubt">${game.doubt}</p>`}
      ${game.twin && html`<p class="sh-doubt">Ya tienes uno igual en la estantería.</p>`}
      ${!review && !draft && html`
        <div class="sh-worth"><strong>${game.worth == null ? (busy ? "Buscando precio…" : "Sin precio") : money(game.worth)}</strong>
          ${last && html`<small>Entre ${money(last.low)} y ${money(last.high)} · ${last.n} ${last.basis === "sold" ? (last.n === 1 ? "venta" : "ventas") : last.n === 1 ? "anuncio" : "anuncios"} · ${ago(last.at)}</small>`}
          <${Moving} game=${game}/></div>
        ${game.history.length > 0 && html`<${Trend} game=${game}/>`}
        ${last && Math.round(last.value) !== Math.round(game.worth) && html`<p class="sh-hint">La última consulta da ${money(last.value)}. El precio es el intermedio de las tres últimas, para que una venta rara no lo mueva.</p>`}
        ${game.note && html`<p class="sh-hint">${game.note}</p>`}
        ${selling != null ? html`<form class="sh-sell" onSubmit=${async (e) => { e.preventDefault(); if (await put({ sold: { price: selling } })) sell(null); }}>
            <label>¿Por cuánto lo has vendido? · €<input type="number" inputmode="decimal" min="0" step="0.01" required autofocus value=${selling} onInput=${(e) => sell(e.target.value)}/></label>
            <div><button class="sh-btn main">Guardar venta</button><button type="button" class="sh-btn" onClick=${() => sell(null)}>Cancelar</button></div></form>`
          : html`<div class="sh-acts">
            ${game.sold ? html`<button class="sh-btn" onClick=${() => put({ sold: null })}>${icon("undo")} Vendido por ${money(game.sold.price)} · Deshacer</button>`
              : html`<button class="sh-btn main" onClick=${() => sell(game.worth ? String(Math.round(game.worth)) : "")}>${icon("check")} Lo he vendido</button>
                <button class="sh-btn" disabled=${busy} onClick=${() => run(`/${game.id}/price`, "POST")}>${icon("refresh")} ${busy ? "Mirando…" : "Mirar precio"}</button>
                <button class="sh-btn" aria-pressed=${game.keep} onClick=${() => put({ keep: !game.keep })}>${icon(game.keep ? "check" : "star")} No lo vendo</button>`}
          </div>`}
        <${Offers} game=${game}/>`}
      ${form ? html`<form class="sh-form" onSubmit=${keepForm}>
          ${field("title", "Título", true)}
          <div>${field("platform", "Consola", true)}${field("region", "Región")}</div>
          ${field("edition", "Edición especial (opcional)")}
          <div class="sh-choice"><span>Estado</span><${Pills} wrap label="Estado" value=${form.state} onChange=${(state) => set({ ...form, state })}
            options=${Object.entries(STATES).map(([value, label]) => ({ value, label }))}/></div>
          ${!review && html`<p class="sh-hint">Si cambias el juego o su estado, el precio se empieza a seguir de cero.</p>`}
          <button class="sh-btn main">${game.twin ? "Es otra copia, archivar" : review ? "Archivar" : "Guardar"}</button>
          ${!review && html`<button type="button" class="sh-btn" onClick=${() => set(null)}>Cancelar</button>`}
        </form>`
        : html`<button class="sh-btn" onClick=${() => set(game)}>${icon("pen")} Corregir datos</button>`}
      <button class="sh-btn bad" onClick=${async () => { if ((game.twin || confirm("¿Quitar este juego y su historial de precios?")) && await run(`/${game.id}`, "DELETE")) close(); }}>
        ${icon("trash")} ${game.twin ? "Es el mismo, quitar esta foto" : "Quitar de la estantería"}</button>
    </div>
  <//>`;
}

export function GameShelf() {
  const [data, set] = useState(null);
  const [error, fail] = useState("");
  const [tab, choose] = useState("follow");
  const [opened, open] = useState("");
  const [told, tell] = useState(null);
  const [prank, joke] = useState(() => !fooled());
  const [left, count] = useState(0);
  const [lost, lose] = useState([]);
  const [whole, unfold] = useState(false);
  const queue = useRef([]), sending = useRef(false), camera = useRef(), files = useRef(), turn = useRef(0);

  // Answers may cross: only the one of the last request is shown.
  async function run(...asked) {
    const mine = ++turn.current;
    try {
      const said = await request(...asked);
      if (mine === turn.current) { set(said); fail(""); }
      return true;
    } catch (e) {
      if (asked.length) toast(e.message);
      else if (mine === turn.current) fail(e.message);
      return false;
    }
  }
  useEffect(() => {
    run();
    const back = () => !document.hidden && run();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  const games = data?.games || [];
  const working = data?.ai && games.some((g) => g.status === "reading" || g.looking || (g.status === "ok" && !g.next && !g.sold));
  useEffect(() => {
    if (!working && !error) return undefined;
    const timer = setTimeout(run, error ? 10000 : 2500);
    return () => clearTimeout(timer);
  }, [data, error]);

  // The photos go up one after another while he takes the next ones.
  async function send(list) {
    queue.current.push(...list);
    count(queue.current.length);
    if (sending.current) return;
    sending.current = true;
    while (queue.current.length) {
      const file = queue.current[0];
      let ready = false;
      try { ready = await run("/photos", "POST", await photo(file)); } catch { toast("No se pudo abrir la foto"); }
      if (!ready) lose((all) => [...all, file]);
      queue.current.shift();
      count(queue.current.length);
    }
    sending.current = false;
  }
  const pick = (e) => { const list = [...e.target.files]; e.target.value = ""; if (list.length) send(list); };
  const again = () => { const list = lost; lose([]); send(list); };

  if (!data) return html`<button class="card empty" onClick=${() => run()}>${error ? error + " · Reintentar" : "Abriendo tu estantería…"}</button>`;
  const reading = games.filter((g) => g.status === "reading").length;
  const review = games.filter((g) => g.status === "review");
  const priceless = prank && victim(games);
  const seen = priceless ? dearer(games, priceless) : games;
  const { sum, moved, own, priced } = totals(seen);
  const best = ranking(seen), sold = games.filter((g) => g.sold);
  const list = tab === "sell" ? best : sold;
  const game = games.find((g) => g.id === opened);
  return html`<section class="shelf" aria-busy=${left > 0}>
    ${priceless && html`<${Inocente} game=${priceless} cover=${html`<${Cover} game=${priceless}/>`} worth=${priceless.worth && money(priceless.worth)} opened=${opened === priceless.id} done=${() => { joke(false); open(""); }}/>`}
    <div class="card sh-hero">
      <h2>Juegos físicos</h2>
      <small>${own === 1 ? "1 juego" : `${own} juegos`}${priced < own ? ` · ${priced} con precio` : ""}</small>
      <strong>${priced ? "≈ " + money(sum) : "Tu estantería"}</strong>
      <small>${priced ? headline(moved, money) : "Haz una foto a la carátula. También vale una balda con los lomos a la vista."}</small>
      <input hidden ref=${camera} type="file" accept="image/*" capture="environment" onChange=${pick}/>
      <input hidden ref=${files} type="file" accept="image/*" multiple onChange=${pick}/>
      <div class="sh-acts"><button class="sh-btn main" onClick=${() => camera.current.click()}>${icon("camera")} Hacer foto</button>
        <button class="sh-btn" onClick=${() => files.current.click()}>${icon("layers")} Elegir fotos</button></div>
      ${(left > 0 || reading > 0) && html`<small role="status">${left ? `Subiendo ${left}… ` : ""}${reading ? (data.ai ? `Identificando ${reading === 1 ? "1 foto" : reading + " fotos"}…` : "Las fotos esperan a que la IA esté activada.") : ""}</small>`}
      ${lost.length > 0 && html`<button class="sh-btn" onClick=${again}>${icon("refresh")} ${lost.length === 1 ? "Una foto no se subió" : `${lost.length} fotos no se subieron`} · Reintentar</button>`}
      ${data.unread && html`<small>Quedan juegos sin leer en la última foto. Hazla más de cerca.</small>`}
      <small class="sh-fine">La IA de Atalaya recibe la foto para identificar el juego.</small>
    </div>
    ${review.length > 0 && html`<div class="card sh-list sh-review"><h3>Por revisar</h3>
      ${(whole ? review : review.slice(0, 3)).map((g) => html`<button class="sh-row" key=${g.id} onClick=${() => open(g.id)}><${Cover} game=${g}/>
        <span><strong>${g.title || "Sin identificar"}</strong><small>${g.twin ? "¿Es otra copia? Ya tienes uno igual." : g.doubt}</small></span>${icon("chevron")}</button>`)}
      ${review.length > 3 && html`<button class="sh-btn" onClick=${() => unfold(!whole)}>${whole ? "Ver menos" : `Ver los ${review.length}`}</button>`}</div>`}
    ${own + sold.length > 0 && html`
      <${Pills} label="Ver" value=${tab} onChange=${choose} options=${[{ value: "follow", label: "Seguimiento" }, { value: "sell", label: "Para vender" },
        ...(sold.length ? [{ value: "sold", label: "Vendidos", hint: String(sold.length) }] : [])]}/>
      ${tab === "follow" ? html`<${Following} games=${seen} open=${open}>
        ${priced > 0 && html`<div class="card sh-briefings"><h3>Briefing anual</h3>
          <small>${data.briefing_due ? `El próximo llega el 1 de enero de ${data.briefing_due + 1}. No hay más avisos.` : "Llega cada 1 de enero."}</small>
          <div class="sh-acts">${data.briefings.map((b) => html`<button class="sh-btn main" key=${b.year} onClick=${() => tell(b)}>${icon("calendar")} Tu ${b.year}</button>`)}
            <button class="sh-btn" onClick=${() => tell(data.year)}>${icon("calendar")} Este año</button></div></div>`}<//>`
      : html`<div class="card sh-list">
        ${tab === "sell" && html`<small>Los que más te conviene vender: por lo que valen y por cómo se mueve su precio.</small>`}
        ${tab === "sold" && html`<small>Has sacado ${money(sold.reduce((v, g) => v + g.sold.price, 0))}.</small>`}
        ${list.map((g, i) => html`<${Row} key=${g.id} game=${g} place=${tab === "sell" ? i + 1 : null} open=${open}/>`)}
        ${!list.length && html`<p class="sh-hint">${tab === "sell" ? (working ? "Buscando precios…" : "Aún no hay juegos con precio para vender.") : "No hay ninguno."}</p>`}
      </div>`}`}
    ${told && html`<${Briefing} year=${told} close=${() => tell(null)} open=${(id) => { if (games.some((g) => g.id === id)) { tell(null); open(id); } else toast("Ese juego ya no está"); }}/>`}
    ${game && game !== priceless && game.status !== "reading" && html`<${Game} key=${game.id} game=${game} run=${run} close=${() => open("")}/>`}
  </section>`;
}
