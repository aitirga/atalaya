// The house's music, in pieces both pages use: the covers, the song rows, the «now playing» stage and
// the polling of the list in use. A party guest's Spotify tab (guest.js), whose pass the server knows by
// its cookie (guests.py), gets the `Spotify` view: what plays, what comes next, and a search to add songs. The house's own
// studio (views/music.js) is in Casa › Tools › Spotify. No house store here: just the list.
import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";

export async function post(path, body) {
  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "network");
  return result;
}

const ERRORS = {
  early: ["El evento aún no ha empezado.", "The event hasn’t started yet."],
  closed: ["Este QR ya no está activo.", "This QR code is no longer active."],
  inactive: ["La lista del evento está en pausa.", "The event playlist is on hold."],
  changed: ["La lista ha cambiado. Vuelve a intentarlo.", "The list changed. Please try again."],
  dates: ["Revisa las fechas de inicio y fin.", "Check the start and end times."],
  denied: ["Tu dispositivo no tiene permiso.", "This device doesn’t have permission."],
  slow: ["Espera un poco antes de volver a intentarlo.", "Please wait a moment before trying again."],
  stop: ["Apaga la reproducción antes de hacer esto.", "Stop playback before doing this."],
  setup: ["Falta configurar Music Assistant.", "Set up Music Assistant first."],
  playback: ["No se pudo reproducir. Revisa Music Assistant y los HomePod.", "Playback failed. Check Music Assistant and the HomePods."],
  name: ["Ponle un nombre a la lista.", "Give the playlist a name."],
  full: ["Has alcanzado el límite de la lista.", "Playlist limit reached."],
  again: ["Vuelve a buscar la canción.", "Search for this track again."],
  dupe: ["Esa canción ya está en la lista.", "That song is already on the list."],
  client: ["Revisa el Client ID de Spotify.", "Check the Spotify Client ID."],
  login: ["Hay que volver a conectar la cuenta de Spotify.", "Please reconnect the Spotify account."],
  scope: ["Vuelve a conectar Spotify para ver tus listas.", "Reconnect Spotify to see your playlists."],
  private: ["Spotify no deja abrir esta lista desde aquí.", "Spotify doesn’t let this list be opened from here."],
  empty: ["Esa lista no tiene canciones que traer.", "That playlist has no songs to bring."],
  last: ["Es la única lista: crea otra antes de borrarla.", "It’s the only list: make another before deleting it."],
  ai: ["La IA no está disponible. Revisa la clave de OpenAI.", "The AI isn’t available. Check the OpenAI key."],
  nothing: ["No encontré esas canciones en Spotify. Prueba con otras palabras.", "I couldn’t find those songs on Spotify. Try other words."],
  spotify: ["Spotify no responde. Inténtalo más tarde.", "Spotify is unavailable. Try again later."],
  network: ["No se pudo conectar con Atalaya.", "Couldn’t reach Atalaya."],
};

export function message(code, en) {
  return (ERRORS[code] || ERRORS.network)[en ? 1 : 0];
}

export const clock = (ms) => {
  const seconds = Math.round((ms || 0) / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

/** A list's length: «42 min», «1 h 20 min». */
export function hours(ms) {
  const minutes = Math.round((ms || 0) / 60000);
  if (minutes < 60) return `${minutes} min`;
  const rest = minutes % 60;
  return rest ? `${Math.floor(minutes / 60)} h ${rest} min` : `${Math.floor(minutes / 60)} h`;
}

/** A name to compare, as the server does: no accents and no case. */
export const fold = (text) =>
  String(text || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();

export const hueOf = (text) => [...String(text || "")].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 0);

/** A picture from Spotify's servers, gone quietly when it cannot load (no internet, the demo). */
function Picture({ src, onFail }) {
  return html`<img src=${src} alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onError=${onFail} />`;
}

/** A song's or an album's square: its cover, or its initial on the colour of its name. */
export function Art({ src, hue, label = "", round = false, className = "" }) {
  const [failed, setFailed] = useState("");
  const shown = src && failed !== src;
  return html`<span class=${`sp-art${round ? " circle" : ""} ${className}`} style=${`--h:${hue ?? hueOf(label)}`} aria-hidden="true">
    ${shown ? html`<${Picture} src=${src} onFail=${() => setFailed(src)} />` : html`<b>${(label || "♪").trim().charAt(0).toUpperCase()}</b>`}
  </span>`;
}

/**
 * A list's cover: Spotify's own for a list brought from there, four of its albums when it has them, one
 * when it has fewer, or its name on a gradient of its colour. A list the assistant made wears a sparkle.
 */
export function Cover({ list, className = "" }) {
  const [failed, setFailed] = useState([]);
  const fail = (src) => () => setFailed((gone) => [...gone, src]);
  const covers = (list.covers || []).filter((src) => !failed.includes(src));
  const image = list.image && !failed.includes(list.image) ? list.image : "";
  let face;
  if (image) face = html`<${Picture} src=${image} onFail=${fail(image)} />`;
  else if (covers.length >= 4)
    face = html`<span class="sp-mosaic">${covers.slice(0, 4).map((src) => html`<${Picture} key=${src} src=${src} onFail=${fail(src)} />`)}</span>`;
  else if (covers.length) face = html`<${Picture} src=${covers[0]} onFail=${fail(covers[0])} />`;
  else face = html`<span class="sp-cover-name">${list.name}</span>`;
  return html`<span class=${`sp-cover ${className}`} style=${`--h:${list.hue ?? hueOf(list.name)}`} aria-hidden="true">
    ${face}
    ${list.source === "ai" && html`<i class="sp-cover-mark ai"><${Icon} name="sparkles" /></i>`}
    ${list.source === "spotify" && html`<i class="sp-cover-mark"><${Icon} name="spotify" /></i>`}
  </span>`;
}

/** Three bars that dance while something plays. */
export const Equalizer = () => html`<span class="sp-eq" aria-hidden="true"><i></i><i></i><i></i></span>`;

/** A song: its cover, name and artist, its length, and whatever buttons the row needs. */
export function SongRow({ song, number, dim = false, playing = false, onArt, artLabel, children }) {
  const art = html`<${Art} src=${song.image} label=${song.album || song.name} />`;
  return html`<div class=${`sp-row${dim ? " dim" : ""}${playing ? " playing" : ""}`}>
    ${number != null && html`<span class="sp-num">${playing ? html`<${Equalizer} />` : number}</span>`}
    ${onArt ? html`<button type="button" class="sp-art-button" aria-label=${artLabel} title=${artLabel} onClick=${onArt}>${art}<${Icon} name="play" /></button>` : art}
    <span class="sp-song"><b>${song.name}</b><small>${song.artist}${song.album ? html`<span class="sp-album"> · ${song.album}</span>` : ""}</small></span>
    ${song.ms > 0 && html`<span class="sp-time">${clock(song.ms)}</span>`}
    ${children}
  </div>`;
}

/** The stage at the top: the song that plays on its own colours, its record turning. */
export function NowPlaying({ data, en, top, children }) {
  const now = data.current;
  const hue = now ? hueOf(now.album || now.name) : data.hue;
  const status = data.on ? (data.radio ? "Endless Mix" : en ? "Now playing" : "Sonando ahora") : en ? "Playback off" : "Música apagada";
  return html`<section class=${`sp-hero${data.on ? " on" : ""}`} style=${`--h:${hue ?? 150}`}>
    ${now?.image && html`<div class="sp-hero-glow" aria-hidden="true"><${Picture} src=${now.image} onFail=${() => {}} /></div>`}
    <div class="sp-hero-top">
      <span class="sp-brand"><${Icon} name="spotify" />Spotify</span>
      ${top}
    </div>
    <div class="sp-stage">
      <div class="sp-sleeve">
        <span class="sp-disc" aria-hidden="true"></span>
        <${Art} src=${now?.image} hue=${hue} label=${now?.album || now?.name || data.name} className="big" />
      </div>
      <div class="sp-now">
        <small>${data.on && html`<${Equalizer} />`}${status}</small>
        <h2>${now?.name || data.name}</h2>
        <p>${now ? now.artist : data.on ? "…" : en ? `The list «${data.name}» is ready` : `La lista «${data.name}» está lista`}</p>
      </div>
    </div>
    ${children}
  </section>`;
}

/**
 * The list in use, asked again every few seconds. `send` posts one action and shows the state it answers;
 * a guest's page closes when its party ends.
 */
export function useMusic({ guest = false, lang, every = 5000 } = {}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const version = useRef(0);
  const expiry = useRef(null);
  const request = (body) => post("./api/spotify", { lang, ...body });
  function close(reason) {
    version.current++;
    setData(null);
    setError(reason);
  }
  function show(state) {
    setData(state);
    if (guest) {
      clearTimeout(expiry.current);
      if (state.remaining < 2000000) expiry.current = setTimeout(() => close("closed"), state.remaining * 1000);
    }
  }
  useEffect(() => {
    let timer;
    let alive = true;
    async function poll() {
      const current = version.current;
      try {
        const state = await request({ action: "state" });
        if (alive && current === version.current) {
          show(state);
          setError((value) => (["network", "early", "inactive", "closed", "playback"].includes(value) ? "" : value));
        }
      } catch (e) {
        if (alive && current === version.current) {
          if (guest && ["closed", "early", "inactive"].includes(e.message)) close(e.message);
          else setError(e.message);
          if (e.message === "closed") return;
        }
      }
      if (alive) timer = setTimeout(poll, document.hidden ? every * 3 : every);
    }
    poll();
    return () => {
      alive = false;
      clearTimeout(timer);
      clearTimeout(expiry.current);
    };
  }, [guest]);
  /** One action. Answers with a state show it; the answer is returned, a failure thrown. */
  async function send(action, args = {}) {
    const current = ++version.current;
    try {
      const value = await request({ action, id: data?.id, ...args });
      if (value.queue && current === version.current) show(value);
      return value;
    } catch (e) {
      if (guest && ["closed", "early", "inactive"].includes(e.message)) close(e.message);
      throw e;
    } finally {
      version.current++;
    }
  }
  return { data, error, setError, send, guest };
}

/** A party guest's music: what plays, what comes next, and a search to add a song. */
export function Spotify({ lang, guest: party = false }) {
  const en = lang === "en";
  const { data, error, setError, send, guest } = useMusic({ guest: party, lang });
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null);
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState([]);
  async function act(action, args) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const value = await send(action, args);
      if (action === "search") setResults(value.results);
      if (action === "add") setAdded((uris) => [...uris, args.uri]);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const warning = error || data?.error;
  if (!data) return html`<div class="sp sp-box" role="status">Atalaya · Spotify · ${warning ? message(warning, en) : "…"}</div>`;
  const search = en ? "Search for a song" : "Busca una canción";
  const quiet = guest && !["inactive", "slow", "changed", "dupe"].includes(warning);
  return html`<div class="sp">
    <${NowPlaying} data=${data} en=${en} top=${html`<span>${data.demo ? "Demo · " : ""}${en ? "Living room" : "Salón"}</span>`} />
    ${warning && html`<p class="sp-alert" role="alert">${quiet ? (en ? "Music is unavailable right now." : "La música no está disponible ahora.") : message(warning, en)}</p>`}
    <form class="sp-search" onSubmit=${(e) => { e.preventDefault(); act("search", { query: query.trim() }); }}>
      <${Icon} name="search" />
      <input type="search" enterkeyhint="search" aria-label=${search} placeholder=${search} maxlength="100" required
        value=${query} onInput=${(e) => { setQuery(e.target.value); setResults(null); }} />
      <button class="sp-go" disabled=${busy || !query.trim()}>${en ? "Search" : "Buscar"}</button>
    </form>
    ${results && html`<div class="sp-box sp-results">
      ${!results.length && html`<small>${en ? "No songs found" : "No se encontraron canciones"}</small>`}
      ${results.map((song) => {
        const done = added.includes(song.uri) || data.queue.some((s) => s.uri === song.uri);
        return html`<${SongRow} key=${song.uri} song=${song}>
          <button type="button" class=${`sp-add${done ? " done" : ""}`} disabled=${busy || done}
            aria-label=${`${en ? "Add" : "Añadir"} ${song.name}`} onClick=${() => act("add", { uri: song.uri })}>
            <${Icon} name=${done ? "check" : "plus"} />
          </button>
        <//>`;
      })}
    </div>`}
    <div class="sp-box">
      <div class="sp-head"><h3>${en ? "Up next" : "A continuación"}</h3><small>${data.name}</small></div>
      ${!data.queue.length && !data.next && html`<small>${en ? "No requests yet. Search for a song to add it." : "Aún no hay peticiones. Busca una canción para añadirla."}</small>`}
      ${data.queue.map((song, i) => html`<${SongRow} key=${song.id} song=${song} number=${i + 1} />`)}
      ${data.next && html`<${SongRow} song=${data.next}><span class="sp-pill">Endless Mix</span><//>`}
    </div>
  </div>`;
}
