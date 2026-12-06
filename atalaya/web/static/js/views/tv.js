// The TV and the Apple TV on it, as one block. On a room's block, a strip: what is on (with its
// cover), the inputs, the apps in one tap (which also turn everything on), the volume and the
// series to go on with. In the TV's sheet, what is on and three tabs: «Biblioteca» (the series
// watched and the apps), «Mando» (the Apple TV's remote and the TV's own controls) and «Buscar»
// (a title or a wish, answered by the assistant with each series' card: tv-guide.js).
// The server joins the Apple TV to its TV (appliances.py) and drives the steps (tv.py).

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { call, store, toast } from "../store.js";
import { Bar } from "../ui.js";
import { AppMark, appLabel, brandOf, hasSearchApp, streamerApps } from "./tv-brands.js";
import { Finder, ShowInfo, askInfo, takeInfo, useFinder, useLongPress } from "./tv-guide.js";
import { Remote } from "./tv-remote.js";

export { streamerApps };

const TV_ON = new Set(["on", "playing", "paused", "idle", "buffering"]);
const BOX_ASLEEP = new Set(["off", "standby", "unavailable", "unknown"]);

const state = (entityId) => (entityId && store.states[entityId]) || null;
const stop = (event) => event.stopPropagation();

// ---- the TV's inputs ----------------------------------------------------------------

// What is plugged into the TV (or its tuner), as webOS names it; everything else is an app.
// «Apple OTT» is the input an Apple TV is on (named over HDMI-CEC); «Apple TV» alone is LG's app.
const DEVICE_SOURCE = /hdmi|apple\s*ott|ps\d|playstation|xbox|nintendo|switch|shield|\bpc\b|game console|chromecast|fire ?tv|blu-?ray|av\d?\b|live tv|tdt|antena|tuner|soundbar/i;

/** { devices, apps }: the inputs worth a button, and the rest. */
export function tvSources(list = [], boxInput = null) {
  const devices = list.filter((source) => source === boxInput || DEVICE_SOURCE.test(source));
  return { devices, apps: list.filter((source) => !devices.includes(source)) };
}

/** "PS5 Game Console" reads "PS5"; the Apple TV's input reads "Apple TV". */
export function sourceLabel(source, boxInput = null) {
  if (source && source === boxInput) return t("tv.box");
  return source.replace(/\s*game console$/i, "").replace(/^live tv$/i, t("tv.live"));
}

const SOURCE_ICON = (source, boxInput) =>
  source === boxInput || /apple|shield|chromecast|fire/i.test(source)
    ? "tv"
    : /ps\d|playstation|xbox|nintendo|switch|game/i.test(source)
      ? "gamepad"
      : /pc\b/i.test(source)
        ? "monitor"
        : /live tv|tdt|antena|tuner/i.test(source)
          ? "antenna"
          : "input";

function SourceChips({ entity, media, boxInput, compact = false }) {
  const [more, setMore] = useState(false);
  const { devices, apps } = tvSources(media.source_list, boxInput);
  const chip = (source) => html`<button
    type="button"
    class=${`chip${compact ? " small" : ""}${source === boxInput ? " box" : ""}`}
    aria-pressed=${String(source === media.source)}
    onClick=${(event) => {
      event.stopPropagation();
      call("media_player", "select_source", entity, { source });
    }}
  >
    <${Icon} name=${SOURCE_ICON(source, boxInput)} />${sourceLabel(source, boxInput)}
  </button>`;
  return html`<div class="chips">
      ${devices.map(chip)}
      ${!compact &&
      apps.length > 0 &&
      html`<button type="button" class="chip quiet" aria-expanded=${String(more)} onClick=${() => setMore(!more)}>
        <${Icon} name="grid" />${t("tv.apps", { n: apps.length })}
      </button>`}
    </div>
    ${!compact && more && html`<div class="chips apps">${apps.map(chip)}</div>`}`;
}

// ---- the volume -----------------------------------------------------------------------

// MediaPlayerEntityFeature bits.
const VOLUME_MUTE = 8;
const VOLUME_SET = 4;
const VOLUME_STEP = 1024;

/**
 * The TV's volume, 0 to 100 %: drag or tap the bar, and the mute button beside it. The
 * bar stays where it was left while the TV gets there (by steps on a soundbar, see volume.py).
 */
function TvVolume({ entity, media }) {
  const features = media.supported_features ?? VOLUME_SET | VOLUME_MUTE;
  if (media.volume_level == null || !(features & (VOLUME_SET | VOLUME_STEP))) return null;
  const muted = !!media.is_volume_muted;
  const mute = t(muted ? "tv.unmute" : "tv.mute");
  return html`<div class="tv-volume-group" onClick=${stop}>
    ${features & VOLUME_MUTE
      ? html`<button
          type="button"
          class=${`round tv-mute${muted ? " on" : ""}`}
          aria-pressed=${String(muted)}
          aria-label=${mute}
          title=${mute}
          onClick=${() => call("media_player", "volume_mute", entity, { is_volume_muted: !muted })}
        >
          <${Icon} name=${muted ? "mute" : "volume"} />
        </button>`
      : null}
    <${Bar}
      className=${`tv-volume${muted ? " muted" : ""}`}
      value=${Math.round(media.volume_level * 100)}
      min=${0}
      max=${100}
      name=${t("tv.volume")}
      label=${t("tv.volume")}
      idle=${muted ? t("tv.muted") : null}
      onCommit=${(level) => call("media_player", "volume_set", entity, { volume_level: level / 100 })}
    />
  </div>`;
}

// ---- what is on -----------------------------------------------------------------------

/** The TV and its box, read from their states. */
export function tvNow(appliance) {
  const roles = appliance.roles;
  const tv = state(roles.media);
  const media = tv?.a || {};
  const on = TV_ON.has(tv?.s);
  const box = state(roles.streamer);
  const boxInput = appliance.streamer_input || null;
  const onBox = on && !!boxInput && media.source === boxInput;
  const awake = !!box && !BOX_ASLEEP.has(box.s);
  const b = box?.a || {};
  const playing =
    onBox && awake
      ? {
          entity: roles.streamer,
          state: box.s,
          app: b.app_name || null,
          title: b.media_title || null,
          series: b.media_series_title || null,
          season: b.media_season ?? null,
          episode: b.media_episode ?? null,
          artist: b.media_artist || null,
          duration: Number(b.media_duration) || null,
          position: b.media_position != null ? Number(b.media_position) : null,
          updatedAt: b.media_position_updated_at ? Date.parse(b.media_position_updated_at) : null,
          picture: b.picture || null,
        }
      : null;
  return { on, media, box: b, hasBox: !!box, boxInput, onBox, playing };
}

const isPlaying = (playing) => playing?.state === "playing";
const hasMedia = (playing) => !!(playing && (playing.title || playing.series));

/** Where the episode is now, in seconds: the last report plus the time since, while it plays. */
function position(playing, now) {
  if (playing?.position == null) return null;
  const since = isPlaying(playing) && playing.updatedAt ? (now - playing.updatedAt) / 1000 : 0;
  return Math.min(playing.duration || Infinity, playing.position + Math.max(0, since));
}

const clock = (seconds) => {
  if (seconds == null || !Number.isFinite(seconds)) return "";
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
};

/** Re-render every second while something plays, for the progress bar. */
function useTick(active) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

/** "T2 · E5 · Hacia la luz", or the title alone, or the artist for music. */
function episodeLine(playing) {
  const parts = [];
  if (playing.season != null) parts.push(t("tv.season", { n: playing.season }));
  if (playing.episode != null) parts.push(t("tv.episode", { n: playing.episode }));
  if (playing.series && playing.title) parts.push(playing.title);
  else if (playing.artist) parts.push(playing.artist);
  return parts.join(" · ");
}

/** What the strip and the sheet say under the TV's name. */
function headline(appliance, now) {
  if (!now.on) return t("appliance.state.off");
  if (now.onBox) {
    if (hasMedia(now.playing)) return [appLabel(now.playing.app), now.playing.series || now.playing.title].filter(Boolean).join(" · ");
    return now.playing?.app ? `${t("tv.box")} · ${appLabel(now.playing.app)}` : t("tv.box");
  }
  return now.media.media_title || (now.media.source ? sourceLabel(now.media.source, now.boxInput) : t("appliance.state.on"));
}

/** The cover of what plays, or the app's mark when there is none (or it fails to load). */
function Art({ playing, size = "" }) {
  const [broken, setBroken] = useState(null);
  const src = playing?.picture ? `api/tv/art/${playing.entity}?v=${encodeURIComponent(playing.picture)}` : null;
  if (!src || broken === src) return html`<${AppMark} app=${playing?.app || "TV"} size=${size} />`;
  return html`<img class=${`tv-art ${size}`} src=${src} alt="" loading="lazy" onError=${() => setBroken(src)} />`;
}

function Progress({ playing, now, times = false }) {
  const at = position(playing, now);
  if (at == null || !playing.duration) return null;
  const pct = Math.min(100, (at / playing.duration) * 100);
  return html`<div class=${`tv-progress${times ? " with-times" : ""}`}>
    <span class="track"><i style=${{ width: `${pct}%` }}></i></span>
    ${times && html`<span class="times"><span>${clock(at)}</span><span>−${clock(playing.duration - at)}</span></span>`}
  </div>`;
}

// ---- actions -------------------------------------------------------------------------

/** Open an app on the Apple TV (or just the Apple TV), turning the TV on and putting the input. */
function useLauncher(appliance, onOpened) {
  const [opening, setOpening] = useState(null);
  const open = async (app) => {
    if (opening) return;
    setOpening(app || "box");
    try {
      await post(`api/tv/${encodeURIComponent(appliance.id)}/app`, { app: app || null });
      onOpened?.(app);
    } catch (error) {
      toast(error.message);
    } finally {
      setOpening(null);
    }
  };
  return [opening, open];
}

function AppTiles({ appliance, now, launcher, big = false }) {
  const [opening, open] = launcher;
  const { tiles } = streamerApps(now.box.source_list || []);
  if (!tiles.length) return null;
  const current = now.onBox ? now.playing?.app : null;
  return html`<div class=${`tv-apps${big ? " big" : ""}`} role="group" aria-label=${t("tv.watch")} onClick=${stop}>
    ${tiles.map(
      (app) => html`<button
        type="button"
        key=${app}
        class=${`tv-app${opening === app ? " opening" : ""}`}
        aria-pressed=${String(app === current)}
        title=${t("tv.open", { app: appLabel(app) })}
        disabled=${!!opening && opening !== app}
        onClick=${() => open(app)}
      >
        <${AppMark} app=${app} size=${big ? "l" : ""} />
        <small>${appLabel(app)}</small>
      </button>`,
    )}
  </div>`;
}

// ---- «Seguir viendo» ---------------------------------------------------------------------

/** "T1 · E18", or the app when the app does not say the episode. */
function showLine(show) {
  const parts = [];
  if (show.season != null) parts.push(t("tv.season", { n: show.season }));
  if (show.episode != null) parts.push(t("tv.episode", { n: show.episode }));
  return parts.length ? parts.join(" · ") : appLabel(show.app) || "";
}

/** One series watched before: a tap puts it back on, a hold (or a right click) shows its card. */
function ShowCard({ show, playing, opening, big, onResume, onInfo }) {
  const hold = useLongPress(onInfo ? () => onInfo(show) : null);
  const brand = brandOf(show.app)?.key || "plain";
  // The sheet's grid is of posters, the strip's row of stills: each prefers the picture of its own shape,
  // and one of the other shape is shown whole over a blurred copy of itself.
  const cover = big ? show.poster || show.art : show.art || show.poster;
  const whole = !!cover && cover === (big ? show.art : show.poster) && !!(big ? !show.poster : !show.art);
  const pct = show.position != null && show.duration ? Math.min(100, (show.position / show.duration) * 100) : null;
  const label = t(show.resumes === "episode" ? "tv.resume_episode" : "tv.resume_app", { name: show.name, app: appLabel(show.app) || "" });
  return html`<div class=${`tv-show${playing ? " now" : ""}${opening === show.id ? " opening" : ""}`} role="listitem" ...${hold}>
    <button type="button" class="tv-show-open" title=${label} aria-label=${label} disabled=${!!opening && opening !== show.id} onClick=${() => onResume(show)}>
      <span class=${`tv-show-art ${brand}${whole ? " whole" : ""}`}>
        ${whole && html`<img class="tv-show-blur" src=${cover} alt="" loading="lazy" draggable=${false} />`}
        ${cover ? html`<img src=${cover} alt="" loading="lazy" draggable=${false} />` : html`<span class="tv-show-initials" aria-hidden="true">${show.name}</span>`}
        <span class="tv-show-app"><${AppMark} app=${show.app || "TV"} size="xs" /></span>
        ${playing ? html`<span class="tv-show-badge">${t("tv.now")}</span>` : html`<span class="tv-show-play" aria-hidden="true"><${Icon} name="play" /></span>`}
        ${pct != null && html`<span class="tv-show-progress"><i style=${{ width: `${pct}%` }}></i></span>`}
      </span>
      ${cover && html`<b>${show.name}</b>`}
      <small>${showLine(show)}</small>
    </button>
  </div>`;
}

/** The series watched lately on this TV, each with its cover: a row on the strip, a grid in the sheet. */
function ContinueRow({ appliance, now, big = false, onInfo, onResumed }) {
  const [opening, setOpening] = useState(null);
  const shows = (store.watched || []).filter((show) => !show.tv || show.tv === appliance.id).slice(0, big ? 12 : 8);
  if (!shows.length) return null;
  const playingName = now.onBox && hasMedia(now.playing) ? now.playing.series || now.playing.title : null;
  const playingNow = (show) => !!playingName && (show.name === playingName || show.episode_title === playingName);
  const resume = async (show) => {
    if (opening) return;
    setOpening(show.id);
    try {
      await post(`api/tv/${encodeURIComponent(appliance.id)}/resume`, { show: show.id });
      onResumed?.(show);
    } catch (error) {
      toast(error.message);
    } finally {
      setOpening(null);
    }
  };
  return html`<div class=${`tv-continue${big ? " big" : ""}`} onClick=${stop}>
    ${!big && html`<small class="tv-row-title">${t("tv.continue")}</small>`}
    <div class="tv-shows" role="list">
      ${shows.map(
        (show) => html`<${ShowCard} key=${show.id} show=${show} playing=${playingNow(show)} opening=${opening} big=${big} onResume=${resume} onInfo=${onInfo} />`,
      )}
    </div>
    ${big && html`<small class="hint tv-library-hint">${t("tv.library.hint")}</small>`}
  </div>`;
}

function PlayPause({ appliance, now, big = false }) {
  if (!now.playing || !hasMedia(now.playing)) return null;
  const playing = isPlaying(now.playing);
  return html`<button
    type="button"
    class=${`round tv-play${big ? " big" : ""}${playing ? " on" : ""}`}
    aria-label=${t("tv.play_pause")}
    title=${t("tv.play_pause")}
    onClick=${(event) => {
      event.stopPropagation();
      call("media_player", "media_play_pause", appliance.roles.streamer);
    }}
  >
    <${Icon} name=${playing ? "pause" : "play"} />
  </button>`;
}

function PowerButton({ appliance, now }) {
  return html`<button
    type="button"
    class="power"
    aria-pressed=${String(now.on)}
    aria-label=${t(now.on ? "tv.off" : "tv.on")}
    title=${t(now.on ? "tv.off" : "tv.on")}
    onClick=${(event) => {
      event.stopPropagation();
      call("media_player", now.on ? "turn_off" : "turn_on", appliance.roles.media);
    }}
  >
    <${Icon} name="power" />
  </button>`;
}

// ---- the strip on a room's block ------------------------------------------------------

/** The TV on a room's block: what is on, the inputs, the apps and the volume, without opening anything. */
export function TvStrip({ appliance, onOpen }) {
  const now = tvNow(appliance);
  const tick = useTick(isPlaying(now.playing));
  const launcher = useLauncher(appliance);
  const entity = appliance.roles.media;
  const showing = now.onBox && hasMedia(now.playing);
  return html`<div class=${`tv-strip${now.on ? " on" : ""}${now.hasBox ? " with-box" : ""}${showing ? " showing" : ""}`} onClick=${stop}>
    <div class="tv-head">
      <button type="button" class="tv-name" onClick=${() => onOpen(appliance.id)}>
        ${showing ? html`<${Art} playing=${now.playing} />` : html`<span class="appliance-icon"><${Icon} name="tv" /></span>`}
        <span class="tv-text">
          <b>${showing ? now.playing.series || now.playing.title : appliance.name}</b>
          <small>${showing ? [appLabel(now.playing.app), episodeLine(now.playing)].filter(Boolean).join(" · ") : headline(appliance, now)}</small>
          ${showing && html`<${Progress} playing=${now.playing} now=${tick} />`}
        </span>
      </button>
      <${PlayPause} appliance=${appliance} now=${now} />
      <${PowerButton} appliance=${appliance} now=${now} />
    </div>
    ${now.on && now.media.source_list?.length > 0 && html`<div class="tv-sources"><${SourceChips} entity=${entity} media=${now.media} boxInput=${now.boxInput} compact /></div>`}
    ${now.on && html`<${TvVolume} entity=${entity} media=${now.media} />`}
    ${now.hasBox && html`<${AppTiles} appliance=${appliance} now=${now} launcher=${launcher} />`}
    ${now.hasBox &&
    html`<${ContinueRow}
      appliance=${appliance}
      now=${now}
      onInfo=${(show) => {
        askInfo(appliance.id, { show });
        onOpen(appliance.id);
      }}
    />`}
  </div>`;
}

// ---- the sheet ------------------------------------------------------------------------

/** The big card at the top of the sheet: the cover, the series and episode, the progress and the controls. */
function TvHero({ appliance, now, launcher, onInfo }) {
  const tick = useTick(isPlaying(now.playing));
  const [opening, open] = launcher;
  const showing = now.onBox && hasMedia(now.playing);
  const hold = useLongPress(showing ? onInfo : null);
  if (!now.on) {
    return html`<div class="tv-hero off">
      <span class="appliance-icon"><${Icon} name="tv" /></span>
      <div class="tv-hero-text"><b>${t("appliance.state.off")}</b><small>${now.hasBox ? t("tv.off_hint") : t("tv.off_hint_plain")}</small></div>
      <button type="button" class="btn primary" onClick=${() => (now.hasBox ? open(null) : call("media_player", "turn_on", appliance.roles.media))}>
        <${Icon} name="power" />${opening === "box" ? t("tv.opening_box") : t("tv.on")}
      </button>
    </div>`;
  }
  if (!now.onBox || !now.playing) {
    return html`<div class="tv-hero quiet">
      <span class="appliance-icon"><${Icon} name=${SOURCE_ICON(now.media.source || "", now.boxInput)} /></span>
      <div class="tv-hero-text"><b>${headline(appliance, now)}</b><small>${now.hasBox && !now.onBox ? t("tv.box_hint") : ""}</small></div>
      ${now.hasBox && !now.onBox && html`<button type="button" class="btn" onClick=${() => open(null)}><${Icon} name="tv" />${t("tv.box")}</button>`}
    </div>`;
  }
  const playing = now.playing;
  const name = playing.series || playing.title;
  return html`<div class=${`tv-hero playing${isPlaying(playing) ? " live" : ""}`} ...${hold}>
    ${showing && playing.picture && html`<div class="tv-hero-glow" aria-hidden="true"><${Art} playing=${playing} /></div>`}
    <div class="tv-hero-main">
      <button type="button" class="tv-hero-open" disabled=${!showing} title=${showing ? t("tv.info", { name }) : null} onClick=${onInfo}>
        <${Art} playing=${playing} size="xl" />
        <span class="tv-hero-text">
          <small class="tv-hero-app">${appLabel(playing.app) || t("tv.box")}${showing ? ` · ${t(isPlaying(playing) ? "tv.playing" : "tv.paused")}` : ""}</small>
          <b>${showing ? name : t("tv.nothing")}</b>
          ${showing && html`<span>${episodeLine(playing)}</span>`}
        </span>
      </button>
      <${PlayPause} appliance=${appliance} now=${now} big />
    </div>
    ${showing && html`<${Progress} playing=${playing} now=${tick} times />`}
  </div>`;
}

function MoreApps({ now, launcher }) {
  const [shown, setShown] = useState(false);
  const [opening, open] = launcher;
  const { rest } = streamerApps(now.box.source_list || []);
  if (!rest.length) return null;
  return html`<button type="button" class="chip quiet tv-more" aria-expanded=${String(shown)} onClick=${() => setShown(!shown)}>
      <${Icon} name="grid" />${t("tv.more_apps", { n: rest.length })}
    </button>
    ${shown &&
    html`<div class="chips apps">
      ${rest.map(
        (app) => html`<button type="button" class="chip" aria-pressed=${String(now.onBox && now.playing?.app === app)} disabled=${!!opening} onClick=${() => open(app)}>
          <${AppMark} app=${app} size="xs" />${appLabel(app)}
        </button>`,
      )}
    </div>`}`;
}

const PANES = ["library", "remote", "find"];

/** Everything the TV and its Apple TV can do, in the TV's sheet: what is on, and three tabs. */
export function TvControls({ appliance, energy }) {
  const now = tvNow(appliance);
  const entity = appliance.roles.media;
  const connected = now.on && now.onBox && !!appliance.roles.streamer_remote;
  // What was asked for from the room's block (a series' card), or the remote when something is on.
  const [info, setInfo] = useState(() => takeInfo(appliance.id));
  const [pane, setPane] = useState(() => (info ? "library" : connected && hasMedia(now.playing) ? "remote" : "library"));
  const toRemote = () => {
    setInfo(null);
    setPane("remote");
  };
  const launcher = useLauncher(appliance, toRemote);
  const finder = useFinder(appliance);
  const show = (name) => {
    setInfo(null);
    setPane(name);
  };
  const playingInfo = () => {
    const playing = now.playing;
    const name = playing.series || playing.title;
    const watched = (store.watched || []).find((item) => item.name === name || item.episode_title === name);
    setInfo(watched && watched.series !== false ? { show: watched } : { name, app: playing.app });
  };
  const card = info && html`<${ShowInfo} key=${info.result?.key || info.show?.id || info.name} appliance=${appliance} target=${info} canSearch=${hasSearchApp(now.box.source_list)} onBack=${() => setInfo(null)} onStarted=${toRemote} />`;
  const watched = (store.watched || []).some((item) => !item.tv || item.tv === appliance.id);
  return html`<${TvHero} appliance=${appliance} now=${now} launcher=${launcher} onInfo=${playingInfo} />
    ${now.hasBox &&
    html`<div class="seg tv-tabs" role="tablist">
      ${PANES.map(
        (name) => html`<button type="button" role="tab" aria-selected=${String(pane === name)} aria-pressed=${String(pane === name)} onClick=${() => show(name)}>
          <${Icon} name=${{ library: "grid", remote: "gamepad", find: "sparkles" }[name]} />${t(`tv.pane.${name}`)}
        </button>`,
      )}
    </div>`}
    ${now.hasBox &&
    pane === "library" &&
    html`<section class="tv-pane" role="tabpanel">
      ${card ||
      html`${watched
          ? html`<div class="group-title"><span>${t("tv.continue")}</span></div>
              <${ContinueRow} appliance=${appliance} now=${now} big onInfo=${(item) => setInfo({ show: item })} onResumed=${toRemote} />`
          : html`<p class="hint">${t("tv.library.empty")}</p>`}
        <div class="group-title"><span>${t("tv.watch")}</span></div>
        <${AppTiles} appliance=${appliance} now=${now} launcher=${launcher} big />
        <${MoreApps} now=${now} launcher=${launcher} />`}
    </section>`}
    ${now.hasBox &&
    pane === "find" &&
    html`<section class="tv-pane" role="tabpanel">${card || html`<${Finder} finder=${finder} onPick=${(result) => setInfo({ result })} />`}</section>`}
    ${(!now.hasBox || pane === "remote") &&
    html`<section class="tv-pane" role="tabpanel">
      ${connected && html`<${Remote} appliance=${appliance} />`}
      ${now.hasBox &&
      !connected &&
      html`<div class="tv-remote-off">
        <span class="appliance-icon"><${Icon} name="gamepad" /></span>
        <small>${t(now.on ? "tv.remote.other_input" : "tv.remote.off")}</small>
        <button type="button" class="btn small" onClick=${() => launcher[1](null)}><${Icon} name="tv" />${t(launcher[0] === "box" ? "tv.opening_box" : "tv.remote.connect")}</button>
      </div>`}
      ${now.on && html`<div class="tv-sheet-volume"><${TvVolume} entity=${entity} media=${now.media} /></div>`}
      ${now.on &&
      now.media.source_list?.length > 0 &&
      html`<div class="group-title"><span>${t("tv.source")}</span></div>
        <${SourceChips} entity=${entity} media=${now.media} boxInput=${now.boxInput} />`}
      ${now.on &&
      html`<div class="appliance-actions">
        <button type="button" class="btn" onClick=${() => call("media_player", "turn_off", entity)}><${Icon} name="power" />${t("tv.off")}</button>
      </div>`}
      ${energy}
    </section>`}`;
}

/** The line a TV's chip and row show: what is on. */
export function tvSummary(appliance) {
  return headline(appliance, tvNow(appliance));
}
