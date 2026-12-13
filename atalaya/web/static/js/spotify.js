// The event page imports just this component and Preact. No house store, device API or WebSocket.
import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";

export async function post(path, body, token) {
  const guest = token !== undefined;
  const response = await fetch(path, {
    method: "POST",
    credentials: guest ? "omit" : "same-origin",
    headers: { "Content-Type": "application/json", ...(guest && { "X-Atalaya-Event": token }) },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "network");
  return result;
}

export function message(code, en) {
  const errors = {
    early: ["El evento aún no ha empezado.", "The event hasn’t started yet."],
    closed: ["Este QR ya no está activo.", "This QR code is no longer active."],
    inactive: ["La lista del evento está en pausa.", "The event playlist is on hold."],
    changed: ["La lista ha cambiado. Vuelve a intentarlo.", "The list changed. Please try again."],
    dates: ["Revisa las fechas de inicio y fin.", "Check the start and end times."],
    denied: ["Tu dispositivo no tiene permiso.", "This device doesn’t have permission."],
    slow: ["Espera un poco antes de volver a intentarlo.", "Please wait a moment before trying again."],
    stop: ["Apaga la reproducción para cambiar de lista.", "Stop playback before changing playlists."],
    setup: ["Falta configurar Music Assistant.", "Set up Music Assistant first."],
    playback: ["No se pudo reproducir. Revisa Music Assistant y los HomePod.", "Playback failed. Check Music Assistant and the HomePods."],
    name: ["Usa un nombre nuevo para esta lista.", "Use a new name for this playlist."],
    full: ["Has alcanzado el límite de la lista.", "Playlist limit reached."],
    again: ["Vuelve a buscar la canción.", "Search for this track again."],
    client: ["Revisa el Client ID de Spotify.", "Check the Spotify Client ID."],
    login: ["Hay que volver a conectar la cuenta de Spotify.", "Please reconnect the Spotify account."],
    spotify: ["Spotify no responde. Inténtalo más tarde.", "Spotify is unavailable. Try again later."],
    network: ["No se pudo conectar con Atalaya.", "Couldn’t reach Atalaya."],
  };
  return (errors[code] || errors.network)[en ? 1 : 0];
}

function Song({ song }) {
  return html`<span class="sp-song"><b>${song.name}</b><small>${song.artist}</small></span>`;
}

export function Spotify({ lang, token }) {
  const guest = token !== undefined;
  const en = lang === "en";
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [saved, setSaved] = useState("");
  const version = useRef(0);
  const expiry = useRef(null);
  const request = (body) => post(guest ? "/api/event/spotify" : "./api/spotify", body, token);
  function close(reason) {
    version.current++;
    setData(null);
    setResults(null);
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
          setError((value) => ["network", "early", "inactive", "closed"].includes(value) ? "" : value);
        }
      } catch (e) {
        if (alive && current === version.current) {
          if (guest && ["closed", "early", "inactive"].includes(e.message)) close(e.message);
          else setError(e.message);
          if (e.message === "closed") return;
        }
      }
      if (alive) timer = setTimeout(poll, 5000);
    }
    poll();
    return () => { alive = false; clearTimeout(timer); clearTimeout(expiry.current); };
  }, [token]);
  async function act(action, args = {}) {
    if (busy) return;
    const current = ++version.current;
    setBusy(true);
    setError("");
    setSaved("");
    try {
      const value = await request({ action, id: data.id, ...args });
      if (current !== version.current) return;
      if (action === "search") setResults(value.results);
      else if (action === "export") setSaved(value.url);
      else {
        show(value);
        if (action === "create") { setCreating(false); setName(""); }
        if (action === "add") { setResults(null); setQuery(""); }
      }
    } catch (e) {
      if (guest && ["closed", "early", "inactive"].includes(e.message)) close(e.message);
      else setError(e.message);
    } finally {
      version.current++;
      setBusy(false);
    }
  }

  const warning = error || data?.error;
  if (!data) return html`<div class="sp sp-box" role="status">Atalaya · Spotify · ${warning ? message(warning,en) : "…"}</div>`;
  const mod = data.moderator && !guest;
  const available = guest || data.connected || data.ready || data.demo;
  const now = data.current;
  const search = en ? "Search Spotify" : "Buscar en Spotify";
  const add = en ? "Add" : "Añadir";
  const disabled = busy || data.on;
  return html`<div class="sp">
    <div class="sp-hero">
      <div class="sp-flex sp-top"><strong>${guest ? "Atalaya · " : ""}Spotify</strong>
        <span>${data.demo ? "Demo · " : ""}${en ? "Living room" : "Sala de estar"}</span>
      </div>
      <div class="sp-flex sp-now">
        <div class="sp-record" aria-hidden="true"></div>
        <div class="sp-song">
          <small>${data.on ? data.radio ? "Endless Mix" : en ? "Now playing" : "Sonando ahora" : en ? "Shared playlist" : "Lista compartida"}</small>
          <h2>${now?.name || data.name}</h2>
          <span>${now?.artist || (data.on ? "…" : en ? "Playback off" : "Reproducción apagada")}</span>
        </div>
      </div>
      ${mod && html`<div class="sp-flex">
        <button class="sp-primary" disabled=${busy || (!data.ready && !data.on)} onClick=${() => act(data.on ? "stop" : "play")}>
          ${data.on ? en ? "■ Stop" : "■ Apagar" : en ? "▶ Play" : "▶ Reproducir"}
        </button>
        ${data.on && html`<button disabled=${busy} onClick=${() => act("skip")}>${en ? "Skip" : "Saltar"} ›</button>`}
      </div>`}
      ${!guest && html`<small>${en ? "Endless Mix keeps playing when the queue runs out." : "Al acabarse la cola, Endless Mix sigue con música similar."}</small>`}
    </div>

    ${!guest && !data.ready && html`<p class="sp-box">${en ? "To play here, connect Spotify and the living room HomePods via AirPlay in Music Assistant. Select their group in spotify_player." : "Para reproducir, conecta Spotify y los HomePod del salón por AirPlay en Music Assistant. Elige su grupo en spotify_player."}</p>`}
    ${!guest && !data.connected && !data.demo && html`<a href="#/system">${en ? "Connect Spotify in Settings" : "Conectar Spotify en Configuración"} ↗</a>`}
    ${warning && html`<p role="alert">${guest ? (en ? "Music is unavailable right now." : "La música no está disponible ahora.") : message(warning, en)}</p>`}

    ${mod && html`<div class="sp-box">
      <div class="sp-flex">
        <select aria-label=${en ? "Playlist" : "Lista"} disabled=${disabled} value=${data.id} onChange=${e => act("select", { list: e.target.value })}>
          ${Object.entries(data.lists).map(([id,title]) => html`<option value=${id} key=${id}>${title}</option>`)}
        </select>
        <button disabled=${disabled} onClick=${() => setCreating(!creating)}>${creating ? "×" : en ? "+ New" : "+ Nueva"}</button>
      </div>
      ${creating && html`<form class="sp-flex" onSubmit=${e => { e.preventDefault(); act("create", { name }); }}>
        <input required maxlength="48" placeholder=${en ? "Playlist name" : "Nombre de la lista"} value=${name} onInput=${e => setName(e.target.value)} />
        <button disabled=${disabled}>${en ? "Create" : "Crear"}</button>
      </form>`}
      <div class="sp-flex sp-wrap">
        ${data.played > 0 && html`<button disabled=${disabled} onClick=${() => act("replay")}>${en ? "From the start" : "Desde el principio"}</button>`}
        ${data.connected && !data.demo && (data.played + data.queue.length > 0) && html`<button disabled=${busy} onClick=${() => act("export")}>${en ? "Save private copy to Spotify" : "Guardar copia privada en Spotify"}</button>`}
        ${saved && html`<a href=${saved} target="_blank" rel="noopener noreferrer">${en ? "Open copy" : "Abrir copia"} ↗</a>`}
      </div>
    </div>`}

    <div class="sp-box">
      <form class="sp-flex" onSubmit=${e => { e.preventDefault(); act("search", { query: query.trim() }); }}>
        <input type="search" aria-label=${search} placeholder=${search} maxlength="100" required disabled=${!available}
          value=${query} onInput=${e => { setQuery(e.target.value); setResults(null); }} />
        <button class="sp-primary" disabled=${busy || !query.trim() || !available}>${en ? "Search" : "Buscar"}</button>
      </form>
      ${data.demo && !data.connected && !results && html`<small>Demo · Daft Punk, Rosalía, Dua Lipa, The Weeknd</small>`}
      ${results && !results.length && html`<small>${en ? "No tracks found" : "No se encontraron canciones"}</small>`}
      ${results?.map(song => html`<div key=${song.uri} class="sp-row sp-flex">
        <${Song} song=${song} />
        <button disabled=${busy} aria-label=${add+" "+song.name} onClick=${() => act("add", { uri: song.uri })}>+ ${add}</button>
      </div>`)}
    </div>
    <div class="sp-box">
      <div class="sp-flex sp-top"><h3>${en ? "Up next" : "A continuación"}</h3><small>${data.name}</small></div>
      ${!data.queue.length && !data.next && html`<small>${en ? "No requests yet. Add a song above." : "Sin peticiones. Busca una canción para añadirla."}</small>`}
      ${data.queue.map((song,i) => html`<div class="sp-flex sp-row" key=${song.id}>
        <small>${i+1}</small><${Song} song=${song} />
        ${mod && html`<div class="sp-controls">
          ${[["up","↑",en ? "Move up" : "Subir",i===0],["down","↓",en ? "Move down" : "Bajar",i===data.queue.length-1],["remove","×",en ? "Remove" : "Descartar",false]].map(
            ([action,symbol,label,edge]) => html`<button disabled=${busy || edge} aria-label=${label+" "+song.name} onClick=${() => act(action, { track: song.id })}>${symbol}</button>`)}
        </div>`}
      </div>`)}
      ${data.next && html`<div class="sp-flex sp-row"><${Song} song=${data.next} /><small>Endless Mix</small></div>`}
    </div>
  </div>`;
}
