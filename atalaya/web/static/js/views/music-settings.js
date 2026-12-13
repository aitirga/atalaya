import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { SectionHead } from "../ui.js";
import { message, post } from "../spotify.js";

const localTime = (date) => new Date(+date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

function useSettings(path) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef("");
  const sequence = useRef(0);
  async function send(action = "state", fields = {}) {
    if (pending.current && (action === "state" || pending.current !== "state")) return;
    const id = ++sequence.current;
    pending.current = action;
    if (action !== "state") { setBusy(true); setError(""); }
    try {
      const answer = await post("./api/" + path, { action, ...fields });
      if (sequence.current !== id) return;
      if (answer.url) return answer.url;
      setData(answer);
    } catch (e) {
      if (sequence.current === id) {
        if (e.message === "denied") setData(null);
        setError(e.message);
      }
    } finally {
      if (sequence.current === id) { pending.current = ""; setBusy(false); }
    }
  }
  useEffect(() => {
    send();
    const timer = setInterval(() => send(), 15000);
    const refresh = () => send();
    window.addEventListener("focus", refresh);
    return () => { clearInterval(timer); window.removeEventListener("focus", refresh); };
  }, []);
  return { data, error, busy, send };
}

const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

/** Print the QR from this page: a sheet with «Atalaya» and the code, which alone prints (spotify.css). */
function printPage(qr) {
  document.getElementById("qr-print")?.remove();
  const sheet = document.createElement("div");
  sheet.id = "qr-print";
  const title = document.createElement("h1");
  title.textContent = "Atalaya";
  const code = new Image();
  code.src = qr;
  code.alt = "QR";
  sheet.append(title, code);
  document.body.append(sheet);
  window.addEventListener("afterprint", () => sheet.remove(), { once: true });
  window.print();
}

/** The printable QR (a PDF), fetched by the app itself, which holds the key the server asks for. */
function usePrintable(link) {
  const [pdf, setPdf] = useState(null);
  useEffect(() => {
    setPdf(null);
    if (!link) return;
    let alive = true;
    fetch("./evento/qr", { credentials: "same-origin", cache: "no-store" })
      .then((response) => (response.ok ? response.blob() : null))
      .then((blob) => alive && blob && setPdf(new File([blob], "Atalaya-QR.pdf", { type: "application/pdf" })))
      .catch(() => {});
    return () => { alive = false; };
  }, [link]);
  return pdf;
}

function EventSettings({ lang }) {
  const { data, error, busy, send } = useSettings("event");
  const [start, setStart] = useState(() => localTime(new Date()));
  const [end, setEnd] = useState(() => localTime(new Date(Date.now() + 4 * 3600000)));
  const [copied, setCopied] = useState(false);
  const pdf = usePrintable(data?.event?.url);
  const en = lang === "en";
  if (!data) return null;
  const event = data.event;
  const print = (e) => {
    e.preventDefault();
    // An app on a phone's home screen cannot print: its share sheet can, given the PDF alone (with a
    // title beside it, iOS leaves Print out). Everywhere else the browser prints this page, QR only.
    if (standalone() && pdf && navigator.canShare?.({ files: [pdf] })) navigator.share({ files: [pdf] }).catch(() => {});
    else printPage(event.qr);
  };
  const when = seconds => new Date(seconds * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
  const create = () => {
    setCopied(false);
    send("create", { id: data.id, start: Date.parse(start)/1000, end: Date.parse(end)/1000 });
  };
  return html`<section>
    <${SectionHead} title=${en ? "Party QR" : "QR de fiesta"} />
    <div class="sp sp-box">
      ${!data.enabled ? html`<p>${en ? "Set public_host to enable temporary internet access." : "Configura public_host para dar acceso temporal desde internet."}</p>`
      : html`
        ${data.demo && html`<small>Demo · ${en ? "Local preview" : "Vista previa local"}</small>`}
        ${event ? html`
          <strong class="sp-badge">${event.active ? en ? "● QR active" : "● QR activo" : en ? "QR scheduled" : "QR programado"}</strong>
          <div class="sp-pass">
            <a href="./evento/qr" target="_blank" rel="noopener" onClick=${print} title=${en ? "Print QR" : "Imprimir QR"}>
              <img src=${event.qr} alt="QR" />
            </a>
            <b>Spotify · ${event.id === data.id ? data.name : event.name}</b>
            <div>${when(event.start)} – ${when(event.end)}</div>
          </div>
          ${event.id !== data.id && html`<p>${en ? "Guests can't add songs until this playlist is selected again." : "Los invitados no podrán añadir canciones hasta que vuelvas a elegir esta lista."}</p>`}
          <div class="sp-flex sp-wrap">
            <button class="sp-primary" onClick=${print}>${en ? "Print QR" : "Imprimir QR"}</button>
            <button onClick=${async () => {
              try { await navigator.clipboard.writeText(event.url); setCopied(true); }
              catch { window.prompt(en ? "Event link" : "Enlace del evento", event.url); }
            }}>${copied ? en ? "Copied" : "Copiado" : en ? "Copy link" : "Copiar enlace"}</button>
            <button disabled=${busy} onClick=${() => send("revoke")}>${en ? "End access" : "Cerrar acceso"}</button>
          </div>` : html`
          <b>Spotify · ${data.name}</b>
          <div class="sp-flex sp-wrap">
            <label>${en ? "From" : "Desde"}<input type="datetime-local" value=${start} onInput=${e => setStart(e.target.value)} /></label>
            <label>${en ? "Until" : "Hasta"}<input type="datetime-local" value=${end} onInput=${e => setEnd(e.target.value)} /></label>
          </div>
          <button class="sp-primary" disabled=${busy || !start || !end} onClick=${create}>${en ? "Generate QR" : "Generar QR"}</button>`}
        <small>${en ? "During these hours, whoever scans it sees the 3D house map and its temperatures, and can switch the lights, use the TV remote and add songs to this list. Nothing else: not who is home, notices, shopping, expenses or settings." : "Durante ese horario, quien lo escanee verá el mapa 3D de la casa y sus temperaturas, y podrá encender las luces, usar el mando de la TV y añadir canciones a esta lista. Nada más: ni quién está en casa, ni avisos, compra, gastos o ajustes."}</small>
      `}
      ${error && html`<p role="alert">${message(error,en)}</p>`}
    </div>
  </section>`;
}

function AccountSettings({ lang }) {
  const { data, error, busy, send } = useSettings("spotify/account");
  const [client, setClient] = useState(null);
  const [copied, setCopied] = useState(false);
  const en = lang === "en";
  if (!data) return null;
  async function connect() {
    const popup = window.open("about:blank", "_blank");
    if (popup) popup.opener = null;
    const url = await send("connect", { client: client ?? data.client });
    if (url) (popup || window).location.href = url;
    else popup?.close();
  }
  return html`<section>
    <${SectionHead} title="Spotify" />
    <div class="sp sp-box">
      ${data.connected ? html`
        <b class="sp-badge">${en ? "● Account connected" : "● Cuenta conectada"}</b>
        <a href="#/casa/tools/spotify">${en ? "Open playlist" : "Abrir lista"} ↗</a>
        <button disabled=${busy} onClick=${() => send("disconnect")}>${en ? "Disconnect account" : "Desconectar cuenta"}</button>`
      : !data.redirect ? html`<p>${en ? "Open Atalaya over HTTPS or at 127.0.0.1 to connect." : "Abre Atalaya por HTTPS o en 127.0.0.1 para conectar."}</p>`
      : html`
        <p>${en ? "Create a Web API app in " : "Crea una aplicación Web API en "}<a href="https://developer.spotify.com/dashboard" target="_blank" rel="noopener noreferrer">Spotify for Developers ↗</a>${en ? " and register this Redirect URI." : " y registra esta Redirect URI."}</p>
        <code>${data.redirect}</code>
        <button onClick=${async () => {
          try { await navigator.clipboard.writeText(data.redirect); setCopied(true); }
          catch { window.prompt("Redirect URI", data.redirect); }
        }}>${copied ? en ? "Copied" : "Copiado" : en ? "Copy Redirect URI" : "Copiar Redirect URI"}</button>
        <label>Client ID<input placeholder="Client ID" autocapitalize="off" autocomplete="off" spellcheck="false" value=${client ?? data.client} onInput=${e => setClient(e.target.value)} /></label>
        <button class="sp-primary" disabled=${busy || !(client ?? data.client).trim()} onClick=${connect}>${en ? "Connect Spotify" : "Conectar Spotify"}</button>`}
      <small>${en ? "Search the catalog and save private playlists. Playback on HomePods also requires Spotify in Music Assistant." : "Busca en el catálogo y guarda listas privadas. Para escuchar en los HomePod también debes vincular Spotify en Music Assistant."}</small>
      ${error && html`<p role="alert">${message(error,en)}</p>`}
    </div>
  </section>`;
}

export function MusicSettings({ lang }) {
  return html`<${EventSettings} lang=${lang} /><${AccountSettings} lang=${lang} />`;
}
