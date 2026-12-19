// The house's music studio, in Casa › Tools › Spotify (music_routes.py). On top, what plays in the living
// room, with its volume and each HomePod's; then a search of Spotify (songs, artists, albums, playlists)
// whose «+» adds to the list chosen; the assistant, which composes a list from a few words; the house's
// own lists as cards; and the Spotify account's lists, to bring them in. A list, an album or a draft
// opens in a sheet. Only the house's moderators get the studio: anybody else, the list in use (spotify.js).

import { cardAttrs } from "../blocks.js";
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { Art, Cover, Equalizer, NowPlaying, SongRow, Spotify, fold, hours, hueOf, message, post, useMusic } from "../spotify.js";
import { effectiveLang, toast } from "../store.js";
import "../strings-music.js";
import { Bar, SectionHead } from "../ui.js";
import { Pills } from "../pills.js";

const HUES = [8, 28, 45, 95, 150, 185, 210, 240, 275, 320];
const FILTERS = [
  ["all", "music.search.all"],
  ["tracks", "music.search.songs"],
  ["artists", "music.search.artists"],
  ["albums", "music.search.albums"],
  ["playlists", "music.search.lists"],
];

const songs = (n) => (!n ? t("music.songs.none") : n === 1 ? t("music.songs.one") : t("music.songs", { n }));
const meta = (...parts) => parts.filter(Boolean).join(" · ");

/** A list's colour as the sheet's glow (r g b). */
function glowOf(hue) {
  const s = 0.62;
  const l = 0.55;
  const a = s * Math.min(l, 1 - l);
  const f = (n) => {
    const k = (n + hue / 30) % 12;
    return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))));
  };
  return [f(0), f(8), f(4)];
}

export function MusicStudio() {
  const lang = effectiveLang();
  const en = lang === "en";
  const music = useMusic({ lang });
  const { data, error } = music;
  const [sheet, setSheet] = useState(null);
  const [target, setTarget] = useState("");
  const [query, setQuery] = useState("");
  const searchRef = useRef(null);

  if (!data) return html`<div class="sp sp-box" role="status">${error ? message(error, en) : "…"}</div>`;
  if (!data.moderator) return html`<${Spotify} lang=${lang} />`;

  const lists = data.lists || [];
  const into = lists.find((list) => list.id === target) || lists.find((list) => list.id === data.id) || lists[0];
  async function run(action, args = {}) {
    try {
      return await music.send(action, args);
    } catch (e) {
      toast(message(e.message, en));
      return null;
    }
  }
  async function addSongs(uris, list = into) {
    const single = uris.length === 1;
    const value = await run(single ? "add" : "add_many", single ? { uri: uris[0], list: list.id } : { uris, list: list.id });
    if (value) toast(value.added > 1 ? t("music.added.many", { n: value.added, name: list.name }) : t("music.added", { name: list.name }));
    return value;
  }
  const ctx = {
    data,
    send: music.send,
    run,
    en,
    into,
    addSongs,
    setTarget,
    open: setSheet,
    findSongs(list) {
      setTarget(list);
      setSheet(null);
      requestAnimationFrame(() => {
        searchRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
        searchRef.current?.focus();
      });
    },
  };
  const close = () => setSheet(null);
  const searching = query.trim().length >= 2;
  return html`<div class="sp sp-studio">
    <${Stage} ctx=${ctx} />
    ${data.error && html`<p class="sp-alert" role="alert">${message(data.error, en)}</p>`}
    ${!data.ready && !data.trio?.selected && html`<p class="sp-box sp-note">${t("music.setup")}</p>`}
    ${!data.connected && !data.demo && html`<a class="sp-link" href="#/system">${t("music.connect")} ↗</a>`}
    <${Search} ctx=${ctx} query=${query} setQuery=${setQuery} inputRef=${searchRef} />
    ${!searching &&
    html`<${Composer} ctx=${ctx} />
      <${Lists} ctx=${ctx} />
      ${(data.connected || data.demo) && html`<${SpotifyShelf} ctx=${ctx} />`}`}
    ${sheet?.kind === "list" && html`<${ListSheet} key=${sheet.id} ctx=${ctx} id=${sheet.id} onClose=${close} />`}
    ${sheet?.kind === "item" && html`<${ItemSheet} key=${sheet.uri} ctx=${ctx} uri=${sheet.uri} onClose=${close} />`}
    ${sheet?.kind === "draft" && html`<${DraftSheet} ctx=${ctx} draft=${sheet.draft} onClose=${close} />`}
    ${sheet?.kind === "new" && html`<${NewListSheet} ctx=${ctx} onClose=${close} />`}
  </div>`;
}

/** What plays: the record, the buttons, the volume of the group and, opened, of each HomePod. */
function Stage({ ctx }) {
  const { data, run, en } = ctx;
  const [speakers, setSpeakers] = useState(false);
  const [busy, setBusy] = useState(false);
  const press = async (action) => {
    setBusy(true);
    await run(action);
    setBusy(false);
  };
  const volume = data.volume;
  const each = volume?.speakers || [];
  const from = html`<button type="button" class="sp-from" onClick=${() => ctx.open({ kind: "list", id: data.id })}>
    ${t("music.from", { name: data.name })}<${Icon} name="chevron" />
  </button>`;
  return html`<${NowPlaying} data=${data} en=${en} top=${from}>
    ${data.trio && html`<div class="sp-output">
      <button type="button" role="switch" aria-checked=${String(data.trio.selected)}
        disabled=${busy || data.on || (!data.trio.available && !data.trio.selected)}
        onClick=${async () => {
          setBusy(true);
          await run("output", { trio: !data.trio.selected });
          setBusy(false);
        }}>HomePod + Echo Studio</button>
      ${!data.trio.available
        ? html`<details><summary>${t("music.trio.setup")}</summary>${t("music.trio.help")}</details>`
        : data.on && html`<small>${t("music.trio.stop")}</small>`}
    </div>`}
    <div class="sp-controls">
      <button type="button" class="sp-play" disabled=${busy || (!data.ready && !data.on)}
        aria-label=${data.on ? t("music.stop") : t("music.play")} title=${data.on ? t("music.stop") : t("music.play")}
        onClick=${() => press(data.on ? "stop" : "play")}>
        <${Icon} name=${data.on ? "stop" : "play"} />
      </button>
      ${data.on && html`<button type="button" class="sp-round" disabled=${busy} aria-label=${t("music.skip")} title=${t("music.skip")} onClick=${() => press("skip")}>
        <${Icon} name="next" />
      </button>`}
      ${volume?.level != null &&
      html`<${Bar} className="sp-bar" value=${Math.round(volume.level * 100)} name=${html`<${Icon} name="volume" />`}
        label=${t("music.volume")} onCommit=${(level) => run("volume", { level: level / 100 })} />`}
      ${each.length > 1 &&
      html`<button type="button" class="sp-round" aria-expanded=${String(speakers)} aria-label=${speakers ? t("music.speakers.hide") : t("music.speakers")}
        title=${speakers ? t("music.speakers.hide") : t("music.speakers")} onClick=${() => setSpeakers(!speakers)}>
        <${Icon} name="layers" />
      </button>`}
    </div>
    ${speakers &&
    each.length > 1 &&
    html`<div class="sp-speakers">
      ${each.map(
        (speaker) => html`<${Bar} key=${speaker.id} className="sp-bar" value=${Math.round((speaker.level ?? 0) * 100)} name=${speaker.name}
          label=${`${t("music.volume")} · ${speaker.name}`} onCommit=${(level) => run("volume", { level: level / 100, speaker: speaker.id })} />`,
      )}
    </div>`}
    ${data.queue.length > 0 &&
    html`<div class="sp-upnext">
      <small>${t("music.next")}</small>
      ${data.queue.slice(0, 2).map(
        (song) => html`<span key=${song.id}><${Art} src=${song.image} label=${song.album || song.name} /><b>${song.name}</b><em>${song.artist}</em></span>`,
      )}
    </div>`}
  <//>`;
}

/** The search: as one types, songs, artists, albums and playlists; a «+» adds a song to the list chosen. */
function Search({ ctx, query, setQuery, inputRef }) {
  const { data, send, into } = ctx;
  const [found, setFound] = useState(null);
  const [filter, setFilter] = useState("all");
  const [busy, setBusy] = useState(false);
  const rich = data.connected || data.demo;
  useEffect(() => {
    const words = query.trim();
    if (words.length < 2) {
      setFound(null);
      return undefined;
    }
    let alive = true;
    const timer = setTimeout(async () => {
      setBusy(true);
      try {
        const value = await send("search", { query: words, kinds: rich ? ["track", "artist", "album", "playlist"] : ["track"] });
        if (alive) setFound({ q: words, ...value });
      } catch (e) {
        if (alive) toast(message(e.message, ctx.en));
      } finally {
        if (alive) setBusy(false);
      }
    }, 420);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [query]);
  return html`<section class="sp-find">
    <form class="sp-search" role="search" onSubmit=${(e) => { e.preventDefault(); inputRef.current?.blur(); }}>
      <${Icon} name="search" />
      <input ref=${inputRef} type="search" enterkeyhint="search" maxlength="100" placeholder=${t("music.search")} aria-label=${t("music.search")}
        value=${query} onInput=${(e) => setQuery(e.target.value)} />
      ${busy && html`<span class="sp-spin" aria-hidden="true"></span>`}
      ${query && html`<button type="button" class="sp-clear" aria-label=${t("close")} onClick=${() => setQuery("")}><${Icon} name="x" /></button>`}
    </form>
    ${found &&
    html`<div class="sp-findbar">
        ${rich &&
        html`<div class="seg" role="group">
          ${FILTERS.map(([key, label]) => html`<button type="button" aria-pressed=${String(filter === key)} onClick=${() => setFilter(key)}>${t(label)}</button>`)}
        </div>`}
        <div class="sp-target">
          <span>${t("music.add.to")}</span>
          <${Pills} label=${t("music.add.to")} value=${into.id} onChange=${ctx.setTarget}
            options=${data.lists.map((list) => ({ value: list.id, label: list.name }))} />
        </div>
      </div>
      ${!rich && html`<small class="sp-muted">${t("music.search.only")}</small>`}
      <${Results} ctx=${ctx} found=${found} filter=${filter} />`}
  </section>`;
}

function Results({ ctx, found, filter }) {
  const { results: tracks = [], artists = [], albums = [], playlists = [] } = found;
  if (!tracks.length && !artists.length && !albums.length && !playlists.length)
    return html`<div class="card empty">${t("music.search.none", { q: found.q })}</div>`;
  const all = filter === "all";
  const show = (kind) => all || filter === kind;
  // An artist whose name is what was typed leads the results, as on Spotify.
  const star = all && artists[0] && fold(artists[0].name) === fold(found.q) ? artists[0] : null;
  const open = (item) => () => ctx.open({ kind: "item", uri: item.uri });
  return html`
    ${star &&
    html`<button type="button" class="sp-star" onClick=${open(star)}>
      <${Art} src=${star.image} label=${star.name} round className="big" />
      <span><small>${t("music.search.top")}</small><b>${star.name}</b><em>${t("music.search.artists")}</em></span>
      <${Icon} name="chevron" />
    </button>`}
    ${show("tracks") &&
    tracks.length > 0 &&
    html`<div class="sp-box sp-results">
      ${all && html`<div class="sp-head"><h3>${t("music.search.songs")}</h3></div>`}
      ${(all ? tracks.slice(0, 5) : tracks).map((song) => html`<${AddRow} key=${`${ctx.into.id}:${song.uri}`} ctx=${ctx} song=${song} />`)}
    </div>`}
    ${show("artists") &&
    artists.length > 0 &&
    html`<${Shelf} title=${all && t("music.search.artists")} grid=${!all}>
      ${artists.map((item) => html`<${Tile} key=${item.uri} item=${item} round onOpen=${open(item)} />`)}
    <//>`}
    ${show("albums") &&
    albums.length > 0 &&
    html`<${Shelf} title=${all && t("music.search.albums")} grid=${!all}>
      ${albums.map((item) => html`<${Tile} key=${item.uri} item=${item} sub=${meta(item.artist, item.year)} onOpen=${open(item)} />`)}
    <//>`}
    ${show("playlists") &&
    playlists.length > 0 &&
    html`<${Shelf} title=${all && t("music.search.lists")} grid=${!all}>
      ${playlists.map((item) => html`<${Tile} key=${item.uri} item=${item} sub=${item.owner} onOpen=${open(item)} />`)}
    <//>`}
  `;
}

function Shelf({ title, grid, children }) {
  return html`<div class="sp-shelf-wrap">
    ${title && html`<div class="sp-head"><h3>${title}</h3></div>`}
    <div class=${grid ? "sp-grid" : "sp-shelf"}>${children}</div>
  </div>`;
}

function Tile({ item, sub, round = false, liked = false, mark, onOpen }) {
  return html`<button type="button" class=${`sp-tile${round ? " circle" : ""}`} onClick=${onOpen}>
    ${liked ? html`<span class="sp-art sp-liked" aria-hidden="true"><b>♥</b></span>` : html`<${Art} src=${item.image} label=${item.name} round=${round} />`}
    ${mark && html`<i class="sp-tile-mark"><${Icon} name="check" /></i>`}
    <b>${item.name}</b>
    ${sub && html`<small>${sub}</small>`}
  </button>`;
}

/** A song with a «+» that adds it to `list` (the search's list unless another is given), and a tick once added. */
function AddRow({ ctx, song, list }) {
  const [done, setDone] = useState(false);
  const into = list || ctx.into;
  const add = async () => {
    setDone(true);
    if (!(await ctx.addSongs([song.uri], into))) setDone(false);
  };
  return html`<${SongRow} song=${song}>
    <button type="button" class=${`sp-add${done ? " done" : ""}`} disabled=${done} aria-label=${t("music.add", { name: song.name })}
      title=${t("music.add", { name: song.name })} onClick=${add}>
      <${Icon} name=${done ? "check" : "plus"} />
    </button>
  <//>`;
}

/** While the assistant works: a wave and what it is doing (it thinks, then each song is looked up). */
function useWork() {
  const [phase, setPhase] = useState(0);
  const timers = useRef([]);
  const start = () => {
    setPhase(1);
    timers.current = [setTimeout(() => setPhase(2), 6000), setTimeout(() => setPhase(3), 16000)];
  };
  const stop = () => {
    timers.current.forEach(clearTimeout);
    setPhase(0);
  };
  useEffect(() => stop, []);
  return { phase, start, stop };
}

function Working({ phase }) {
  return html`<div class="sp-ai-work" role="status">
    <span class="sp-wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>
    <span>${t(["music.ai.thinking", "music.ai.thinking", "music.ai.finding", "music.ai.almost"][phase])}</span>
  </div>`;
}

/** The assistant's card: a few words, or one of the ideas, become a draft list. */
function Composer({ ctx }) {
  const { data, run } = ctx;
  const [prompt, setPrompt] = useState("");
  const [count, setCount] = useState(20);
  const work = useWork();
  if (!data.ai) return html`<p class="sp-ai-off"><${Icon} name="sparkles" /><span>${t("music.ai.off")}</span></p>`;
  async function go(text = prompt) {
    const words = text.trim();
    if (!words || work.phase) return;
    setPrompt(words);
    work.start();
    const value = await run("compose", { prompt: words, count, mode: "new" });
    work.stop();
    if (value?.draft) ctx.open({ kind: "draft", draft: { ...value.draft, count } });
  }
  return html`<section class="sp-ai">
    <div class="sp-ai-head">
      <span class="sp-orb" aria-hidden="true"><${Icon} name="sparkles" /></span>
      <div><h3>${t("music.ai.title")}</h3><p>${t("music.ai.lead")}</p></div>
    </div>
    <form class="sp-ai-form" onSubmit=${(e) => { e.preventDefault(); go(); }}>
      <textarea rows="2" maxlength="400" placeholder=${t("music.ai.placeholder")} aria-label=${t("music.ai.title")} value=${prompt} disabled=${work.phase > 0}
        onInput=${(e) => setPrompt(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go(); } }}></textarea>
      <div class="sp-ai-row">
        <span class="sp-muted">${t("music.ai.size")}</span>
        <div class="seg" role="group" aria-label=${t("music.ai.size")}>
          ${[10, 20, 30].map((n) => html`<button type="button" aria-pressed=${String(count === n)} onClick=${() => setCount(n)}>${n}</button>`)}
        </div>
        <span class="grow"></span>
        <button class="sp-ai-go" disabled=${work.phase > 0 || !prompt.trim()}><${Icon} name="sparkles" />${t("music.ai.go")}</button>
      </div>
    </form>
    ${work.phase > 0
      ? html`<${Working} phase=${work.phase} />`
      : html`<div class="sp-ideas">
          ${t("music.ai.ideas").split("|").map((idea) => html`<button type="button" class="sp-idea" onClick=${() => go(idea)}>${idea}</button>`)}
        </div>`}
  </section>`;
}

/** The house's lists as cards, the one in use first; the first card makes a new one. */
function Lists({ ctx }) {
  const { data } = ctx;
  const lists = [...data.lists].sort((a, b) => (b.id === data.id) - (a.id === data.id) || (b.updated || 0) - (a.updated || 0));
  return html`<section>
    <${SectionHead} title=${t("music.lists")} count=${lists.length} />
    <div class="sp-lists">
      <button type="button" class="sp-card sp-new" onClick=${() => ctx.open({ kind: "new" })}>
        <span class="sp-cover"><${Icon} name="plus" /></span>
        <b>${t("music.lists.new")}</b>
      </button>
      ${lists.map((list) => {
        const active = list.id === data.id;
        const on = active && data.on;
        return html`<button type="button" key=${list.id} class=${`sp-card${active ? " active" : ""}${on ? " on" : ""}`} style=${`--h:${list.hue}`}
          onClick=${() => ctx.open({ kind: "list", id: list.id })}>
          <${Cover} list=${list} />
          <b>${list.name}</b>
          <small>${on ? html`<${Equalizer} />${t("music.playing")}` : active ? html`<span class="sp-dot"></span>${t("music.inuse")}` : meta(songs(list.count), list.ms && hours(list.ms))}</small>
        </button>`;
      })}
    </div>
  </section>`;
}

/** The account's own playlists (and its liked songs), to bring in. An older link has to be made again first. */
function SpotifyShelf({ ctx }) {
  const { data, send, en } = ctx;
  const [items, setItems] = useState(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    if (!data.reads) return undefined;
    let alive = true;
    send("library")
      .then((value) => alive && setItems(value.playlists))
      .catch((e) => alive && setProblem(e.message));
    return () => {
      alive = false;
    };
  }, [data.reads]);
  async function reconnect() {
    const popup = window.open("about:blank", "_blank");
    if (popup) popup.opener = null;
    try {
      const account = await post("./api/spotify/account", { action: "state" });
      const { url } = await post("./api/spotify/account", { action: "connect", client: account.client });
      (popup || window).location.href = url;
    } catch (e) {
      popup?.close();
      toast(message(e.message, en));
    }
  }
  const head = html`<${SectionHead} title=${t("music.spotify")} count=${items?.length} />`;
  if (!data.reads)
    return html`<section>${head}<div class="sp-box sp-reconnect"><${Icon} name="spotify" /><span>${t("music.spotify.scope")}</span>
      <button type="button" class="btn small" onClick=${reconnect}>${t("music.spotify.reconnect")}</button></div></section>`;
  const imported = (uri) => data.lists.some((list) => list.spotify === uri);
  return html`<section>
    ${head}
    ${problem
      ? html`<p class="sp-alert" role="alert">${message(problem, en)}</p>`
      : !items
        ? html`<div class="sp-shelf">${[0, 1, 2, 3].map((n) => html`<span key=${n} class="sp-tile skeleton"></span>`)}</div>`
        : !items.length
          ? html`<div class="card empty">${t("music.spotify.none")}</div>`
          : html`<div class="sp-shelf">
              ${items.map(
                (item) => html`<${Tile} key=${item.uri} item=${{ ...item, name: item.liked ? t("music.spotify.liked") : item.name }} liked=${item.liked}
                  sub=${songs(item.count)} mark=${imported(item.uri)} onOpen=${() => ctx.open({ kind: "item", uri: item.uri })} />`,
              )}
            </div>`}
  </section>`;
}

/** One of the house's lists: play it, use it as the queue, edit it, ask the assistant for more, its songs. */
function ListSheet({ ctx, id, onClose }) {
  const { data, run } = ctx;
  const summary = data.lists.find((list) => list.id === id);
  const [list, setList] = useState(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(null);
  const [sure, setSure] = useState(false);
  const [more, setMore] = useState(null);
  const [link, setLink] = useState("");
  const work = useWork();
  const stamp = summary ? `${summary.updated}:${summary.count}:${data.id}:${data.played}` : "";
  useEffect(() => {
    if (!summary) return;
    run("open", { list: id }).then((value) => value && setList(value.list));
  }, [stamp]);
  useEffect(() => {
    if (!summary) onClose();
  }, [!summary]);
  if (!summary) return null;

  const active = id === data.id;
  const tracks = list?.tracks || [];
  const played = active ? list?.played || 0 : 0;
  const edit = (action, args = {}) => run(action, { list: id, ...args });
  function move(track, action) {
    setList((old) => {
      const rows = [...old.tracks];
      const index = rows.findIndex((row) => row.id === track);
      if (action === "remove") rows.splice(index, 1);
      else rows.splice(index + (action === "down" ? 1 : -1), 0, rows.splice(index, 1)[0]);
      return { ...old, tracks: rows };
    });
    edit(action, { track });
  }
  async function suggest() {
    setMore(null);
    work.start();
    const value = await run("compose", { mode: "more", list: id, count: 10 });
    work.stop();
    setMore(value?.draft || null);
  }
  async function exportCopy() {
    const value = await edit("export");
    if (value?.url) {
      setLink(value.url);
      toast(t("music.list.exported"));
    }
  }
  async function save(e) {
    e.preventDefault();
    if (await edit("update", form)) setEditing(false);
  }
  async function remove() {
    if (!sure) {
      setSure(true);
      return;
    }
    if (await edit("delete")) toast(t("music.list.deleted"));
  }
  const source = summary.source === "ai" ? t("music.made.ai") : summary.source === "spotify" ? t("music.made.spotify") : "";
  const current = data.on ? data.current?.id : "";
  const row = (song, index, dim) => html`<${SongRow} key=${song.id} song=${song} number=${index + 1} dim=${dim && song.id !== current} playing=${song.id === current}
    onArt=${data.ready ? () => edit("play", { track: song.id }) : null} artLabel=${t("music.list.fromhere", { name: song.name })}>
    ${!dim &&
    html`<span class="sp-mini">
      <button type="button" disabled=${index === played} aria-label=${t("music.up", { name: song.name })} onClick=${() => move(song.id, "up")}><${Icon} name="up" /></button>
      <button type="button" disabled=${index === tracks.length - 1} aria-label=${t("music.down", { name: song.name })} onClick=${() => move(song.id, "down")}><${Icon} name="down" /></button>
      <button type="button" aria-label=${t("music.remove", { name: song.name })} onClick=${() => move(song.id, "remove")}><${Icon} name="x" /></button>
    </span>`}
  <//>`;
  const tools = html`<button type="button" class="round" aria-pressed=${String(editing)} aria-label=${t("music.list.rename")} title=${t("music.list.rename")}
    onClick=${() => {
      setForm({ name: summary.name, note: summary.note || "", hue: summary.hue });
      setEditing(!editing);
      setSure(false);
    }}><${Icon} name="pen" /></button>`;
  return html`<${Sheet} label=${summary.name} title=${summary.name} subtitle=${meta(songs(summary.count), summary.ms && hours(summary.ms), source)}
    actions=${tools} glow=${glowOf(summary.hue)} className="sp-sheet" onClose=${onClose}>
    <div class="sp-detail" style=${`--h:${summary.hue}`}>
      <${Cover} list=${summary} className="big" />
      <div class="sp-detail-info">
        ${summary.note && html`<p class="sp-lede">${summary.note}</p>`}
        <p class="sp-muted">${active ? t("music.list.inuse") : t("music.list.queue.hint")}</p>
        <div class="sp-actions">
          ${active && data.on
            ? html`<button type="button" class="sp-cta playing" onClick=${() => run("stop")}><${Equalizer} />${t("music.stop")}</button>`
            : html`<button type="button" class="sp-cta" disabled=${!data.ready || !tracks.length} onClick=${() => edit("play")}><${Icon} name="play" />${t("music.list.play")}</button>`}
          ${!active && html`<button type="button" class="btn small" onClick=${() => edit("select")}><${Icon} name="list" />${t("music.list.queue")}</button>`}
          ${data.ai && html`<button type="button" class="btn small sp-ai-btn" disabled=${work.phase > 0 || !tracks.length} onClick=${suggest}><${Icon} name="sparkles" />${t("music.list.more")}</button>`}
          <button type="button" class="btn small" onClick=${() => ctx.findSongs(id)}><${Icon} name="search" />${t("music.list.addsongs")}</button>
          ${active && played > 0 && html`<button type="button" class="btn small" onClick=${() => edit("replay")}><${Icon} name="repeat" />${t("music.list.replay")}</button>`}
          ${data.connected && !data.demo && tracks.length > 0 && html`<button type="button" class="btn small" onClick=${exportCopy}><${Icon} name="spotify" />${t("music.list.export")}</button>`}
          ${link && html`<a class="btn small" href=${link} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${t("music.list.open")}</a>`}
        </div>
      </div>
    </div>
    ${editing &&
    form &&
    html`<form class="sp-edit" onSubmit=${save}>
      <label>${t("music.list.rename")}<input maxlength="48" required value=${form.name} onInput=${(e) => setForm({ ...form, name: e.target.value })} /></label>
      <label>${t("music.list.note")}<input maxlength="200" value=${form.note} onInput=${(e) => setForm({ ...form, note: e.target.value })} /></label>
      <${Hues} value=${form.hue} onChange=${(hue) => setForm({ ...form, hue })} />
      <div class="sp-actions">
        <button class="sp-cta">${t("music.save")}</button>
        <button type="button" class=${`btn small sp-danger${sure ? " sure" : ""}`} onClick=${remove}><${Icon} name="trash" />${sure ? t("music.list.delete.sure") : t("music.list.delete")}</button>
      </div>
    </form>`}
    ${work.phase > 0 && html`<${Working} phase=${work.phase} />`}
    ${more &&
    html`<div class="sp-more">
      <div class="sp-head">
        <h3><${Icon} name="sparkles" />${t("music.list.more.title")}</h3>
        <button type="button" class="btn small sp-ai-btn" onClick=${async () => (await ctx.addSongs(more.tracks.map((s) => s.uri), summary)) && setMore(null)}>
          ${t("music.list.more.add")}
        </button>
        <button type="button" class="round small" aria-label=${t("close")} onClick=${() => setMore(null)}><${Icon} name="x" /></button>
      </div>
      ${more.tracks.map((song) => html`<${AddRow} key=${song.uri} ctx=${ctx} song=${song} list=${summary} />`)}
    </div>`}
    ${list && !tracks.length && html`<p class="sp-muted sp-empty">${t("music.list.empty")}</p>`}
    ${played > 0 &&
    html`<details class="sp-played">
      <summary>${t("music.list.played", { n: played })}</summary>
      ${tracks.slice(0, played).map((song, i) => row(song, i, true))}
    </details>`}
    <div class="sp-tracks">${tracks.slice(played).map((song, i) => row(song, played + i, false))}</div>
  <//>`;
}

function Hues({ value, onChange }) {
  return html`<div class="sp-hues" role="group" aria-label=${t("music.list.color")}>
    ${HUES.map(
      (hue) => html`<button type="button" key=${hue} style=${`--h:${hue}`} aria-pressed=${String(value === hue)} aria-label=${`${t("music.list.color")} ${hue}`}
        onClick=${() => onChange(hue)}></button>`,
    )}
  </div>`;
}

/** An album, an artist (its albums) or a Spotify playlist: add its songs, make a list of it, bring it in. */
function ItemSheet({ ctx, uri, onClose }) {
  const { run, into } = ctx;
  const [stack, setStack] = useState([uri]);
  const [item, setItem] = useState(null);
  const shown = stack[stack.length - 1];
  useEffect(() => {
    setItem(null);
    run("browse", { uri: shown }).then((value) => (value ? setItem(value) : stack.length > 1 ? setStack(stack.slice(0, -1)) : onClose()));
  }, [shown]);
  const name = item ? (item.liked ? t("music.spotify.liked") : item.name) : "…";
  const uris = (item?.tracks || []).map((song) => song.uri);
  async function asList() {
    const value = await run("create", { name: item.name, tracks: uris, hue: hueOf(item.name) });
    if (value?.created) ctx.open({ kind: "list", id: value.created });
  }
  async function bring() {
    const value = await run("import", { uri: shown });
    if (value?.created) {
      toast(t("music.spotify.imported", { name }));
      ctx.open({ kind: "list", id: value.created });
    }
  }
  const back = stack.length > 1 && html`<button type="button" class="round" aria-label=${t("music.back")} onClick=${() => setStack(stack.slice(0, -1))}><${Icon} name="back" /></button>`;
  const subtitle = !item ? "" : item.type === "album" ? meta(t("music.by", { name: item.artist }), item.year) : item.type === "playlist" ? meta(item.owner, songs(item.count || uris.length)) : "";
  const imported = item?.imported;
  return html`<${Sheet} label=${name} title=${name} subtitle=${subtitle} actions=${back} glow=${glowOf(hueOf(name))} className="sp-sheet" onClose=${onClose}>
    ${!item
      ? html`<div class="sp-detail"><span class="sp-art big skeleton"></span><div class="sp-detail-info"><span class="skeleton sp-line"></span><span class="skeleton sp-line"></span></div></div>`
      : html`<div class="sp-detail" style=${`--h:${hueOf(name)}`}>
          ${item.liked ? html`<span class="sp-art big sp-liked"><b>♥</b></span>` : html`<${Art} src=${item.image} label=${name} round=${item.type === "artist"} className="big" />`}
          <div class="sp-detail-info">
            <div class="sp-actions">
              ${item.type === "playlist" &&
              html`<button type="button" class="sp-cta" disabled=${!uris.length} onClick=${bring}>
                <${Icon} name=${imported ? "refresh" : "plus"} />${imported ? t("music.spotify.reimport") : t("music.spotify.import")}
              </button>`}
              ${imported && html`<button type="button" class="btn small" onClick=${() => ctx.open({ kind: "list", id: imported })}><${Icon} name="list" />${t("music.spotify.open")}</button>`}
              ${item.type === "album" && html`<button type="button" class="sp-cta" disabled=${!uris.length} onClick=${asList}><${Icon} name="plus" />${t("music.album.asList")}</button>`}
              ${uris.length > 0 && html`<button type="button" class="btn small" onClick=${() => ctx.addSongs(uris)}><${Icon} name="list" />${t("music.album.addall", { name: into.name })}</button>`}
            </div>
          </div>
        </div>
        ${item.type === "artist" &&
        html`<${Shelf} title=${t("music.artist.albums")} grid>
          ${item.albums.map((album) => html`<${Tile} key=${album.uri} item=${album} sub=${album.year} onOpen=${() => setStack([...stack, album.uri])} />`)}
        <//>`}
        <div class="sp-tracks">
          ${(item.tracks || []).slice(0, 150).map((song) => html`<${AddRow} key=${`${into.id}:${song.uri}`} ctx=${ctx} song=${song} />`)}
        </div>
        ${(item.tracks || []).length > 150 && html`<p class="sp-muted">+${item.tracks.length - 150}</p>`}`}
  <//>`;
}

/** A draft from the assistant: its cover and name, its songs (any can go), a change asked in words, and save. */
function DraftSheet({ ctx, draft: first, onClose }) {
  const { run } = ctx;
  const [draft, setDraft] = useState(first);
  const [name, setName] = useState(first.name);
  const [change, setChange] = useState("");
  const [busy, setBusy] = useState(false);
  const work = useWork();
  const count = draft.count || 20;
  const covers = [...new Set(draft.tracks.map((song) => song.image).filter(Boolean))].slice(0, 4);
  const cover = { name, hue: draft.hue, covers, source: "ai" };
  async function compose(args) {
    work.start();
    const value = await run("compose", { count, ...args });
    work.stop();
    if (value?.draft) {
      setDraft({ ...value.draft, count });
      setName(value.draft.name);
      setChange("");
    }
  }
  const again = () => compose({ mode: "new", prompt: draft.prompt });
  const refine = (e) => {
    e.preventDefault();
    if (change.trim())
      compose({ mode: "refine", prompt: change.trim(), original: draft.prompt, name, tracks: draft.tracks.map((song) => song.uri) });
  };
  async function save(play) {
    setBusy(true);
    const value = await run("create", { name, note: draft.note, hue: draft.hue, source: "ai", tracks: draft.tracks.map((song) => song.uri) });
    if (value?.created && play) await run("play", { list: value.created });
    setBusy(false);
    if (value?.created) {
      toast(t("music.draft.saved", { name }));
      ctx.open({ kind: "list", id: value.created });
    }
  }
  const total = draft.tracks.reduce((sum, song) => sum + (song.ms || 0), 0);
  const working = work.phase > 0;
  return html`<${Sheet} label=${t("music.draft")} title=${t("music.draft")} subtitle=${meta(songs(draft.tracks.length), total && hours(total), draft.missing > 0 && t("music.draft.missing", { n: draft.missing }))}
    glow=${glowOf(draft.hue)} className="sp-sheet sp-draft" onClose=${onClose}>
    <div class="sp-detail" ...${cardAttrs(draft.design)} style=${`--h:${draft.hue}`}>
      <${Cover} list=${cover} className="big" />
      <div class="sp-detail-info">
        <input class="sp-title-input" maxlength="48" aria-label=${t("music.lists.name")} value=${name} onInput=${(e) => setName(e.target.value)} />
        ${draft.note && html`<p class="sp-lede">${draft.note}</p>`}
        <div class="sp-actions">
          <button type="button" class="sp-cta" disabled=${busy || working || !draft.tracks.length || !name.trim()} onClick=${() => save(true)}><${Icon} name="play" />${t("music.draft.saveplay")}</button>
          <button type="button" class="btn small" disabled=${busy || working || !draft.tracks.length || !name.trim()} onClick=${() => save(false)}><${Icon} name="check" />${t("music.draft.save")}</button>
          <button type="button" class="btn small sp-ai-btn" disabled=${busy || working} onClick=${again}><${Icon} name="refresh" />${t("music.draft.again")}</button>
        </div>
      </div>
    </div>
    <form class="sp-refine" onSubmit=${refine}>
      <${Icon} name="sparkles" />
      <input maxlength="300" placeholder=${t("music.draft.change")} aria-label=${t("music.draft.change")} value=${change} disabled=${working} onInput=${(e) => setChange(e.target.value)} />
      <button class="sp-ai-go" disabled=${working || !change.trim()}>${t("music.draft.apply")}</button>
    </form>
    ${working && html`<${Working} phase=${work.phase} />`}
    <div class=${`sp-tracks${working ? " busy" : ""}`}>
      ${draft.tracks.map(
        (song, i) => html`<${SongRow} key=${song.uri} song=${song} number=${i + 1}>
          <span class="sp-mini"><button type="button" aria-label=${t("music.remove", { name: song.name })}
            onClick=${() => setDraft({ ...draft, tracks: draft.tracks.filter((s) => s.uri !== song.uri) })}><${Icon} name="x" /></button></span>
        <//>`,
      )}
    </div>
  <//>`;
}

function NewListSheet({ ctx, onClose }) {
  const [name, setName] = useState("");
  const [hue, setHue] = useState(() => HUES[Math.floor(Math.random() * HUES.length)]);
  async function create(e) {
    e.preventDefault();
    const value = await ctx.run("create", { name, hue });
    if (value?.created) ctx.open({ kind: "list", id: value.created });
  }
  return html`<${Sheet} label=${t("music.lists.new")} title=${t("music.lists.new")} glow=${glowOf(hue)} className="sp-sheet" onClose=${onClose}>
    <form class="sp-edit" onSubmit=${create}>
      <div class="sp-detail" style=${`--h:${hue}`}>
        <${Cover} list=${{ name: name || t("music.lists.new"), hue }} className="big" />
        <div class="sp-detail-info">
          <input class="sp-title-input" required maxlength="48" placeholder=${t("music.lists.name")} aria-label=${t("music.lists.name")} value=${name} onInput=${(e) => setName(e.target.value)} />
          <${Hues} value=${hue} onChange=${setHue} />
          <div class="sp-actions"><button class="sp-cta" disabled=${!name.trim()}><${Icon} name="plus" />${t("music.lists.create")}</button></div>
        </div>
      </div>
    </form>
  <//>`;
}
