// The TV and what is plugged into it (its Apple TV, its PC), as one block. On a room's block, a
// strip: what is on (with its cover), the inputs, the apps in one tap (which also turn everything
// on), the volume and the series to go on with. In the TV's sheet and its page in Casa, its tabs
// first, a pill of liquid glass whose tabs each say one live thing (TvTabs): «Biblioteca» (the series
// watched, the ones saved for later, the PC's Steam games (games.js) and the apps), «Esports» (the day's briefing, what is live and the
// agenda: esports.js), «Mando» (the tiles of what the TV can show, which also switch it on, and under
// them one card, TvPlayer: the cinema mode, the bar to drag through the episode, and the remote of what
// is on screen, the Apple TV's pad, the PC's video (pc.js) or the TV's own keys; then its volume
// (its button held chooses where the sound goes) with the key that turns it off, and turning it off
// later: RemotePane) and «Buscar» (a title or a wish, answered by the assistant with each series'
// card: tv-guide.js).
// What plays is shown as the series it belongs to once the server has worked it out (watching.py).
// The server joins the Apple TV to its TV (appliances.py) and drives the steps (tv.py).
// «Mi lista» says who saved each title and can show one person's; a followed series wears a
// green dot while it has an episode nobody has looked at yet; «Seguir viendo» can be edited.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { hasEsports, matchesNow } from "../esports-model.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Avatar } from "../people.js";
import { call, effectiveLang, readPref, refresh, store, toast, writePref } from "../store.js";
import { volumeTargets } from "../tv-volume.js";
import { Bar } from "../ui.js";
import "../strings-esports.js";
import { useWatchTarget } from "./player.js";
import { EsportsPane, WhereToWatch } from "./esports.js";
import { macGame } from "../mac-play.js";
import { GamesPicker, GamesRows, gameName, hasGames } from "./games.js";
import { MacGame } from "./mac-games.js";
import { PcRemote, PcScreen, PcSettings, offLabel, pcOf, pcShown, pcSite, pcTitle, usePc } from "./pc.js";
import { FloatingMenu, useHoldMenu } from "./quick-actions.js";
import { AppMark, appLabel, brandOf, localLink, hasSearchApp, streamerApps } from "./tv-brands.js";
import { FreshDot, Finder, ShowInfo, askInfo, episodeAt, sayIfTvAsleep, shortDay, showLine, takeInfo, takePane, trackedOf, useFinder, useLongPress } from "./tv-guide.js";
import { Remote, SleepTimer } from "./tv-remote.js";

export { streamerApps };

const TV_ON = new Set(["on", "playing", "paused", "idle", "buffering"]);
const BOX_ASLEEP = new Set(["off", "standby", "unavailable", "unknown"]);

const state = (entityId) => (entityId && store.states[entityId]) || null;
const stop = (event) => event.stopPropagation();

// ---- the TV's inputs ----------------------------------------------------------------

// What is plugged into the TV, as webOS names it; everything else is an app.
// «Apple OTT» is the input an Apple TV is on (named over HDMI-CEC); «Apple TV» alone is LG's app.
const DEVICE_SOURCE = /hdmi|apple\s*ott|ps\d|playstation|xbox|nintendo|switch|shield|\bpc\b|game console|chromecast|fire ?tv|blu-?ray|av\d?\b|soundbar/i;
// The TV's own tuner is never offered, neither as an input nor among the apps: nobody here picks it.
// A TV on it still says so (TvOwnRemote, its channel keys).
const TUNER = /live tv|tdt|antena|tuner/i;

/** { devices, apps }: the inputs worth a button, and the rest (the tuner in neither). */
export function tvSources(list = [], boxInput = null) {
  const offered = list.filter((source) => source === boxInput || !TUNER.test(source));
  const devices = offered.filter((source) => source === boxInput || DEVICE_SOURCE.test(source));
  return { devices, apps: offered.filter((source) => !devices.includes(source)) };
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
        : TUNER.test(source)
          ? "antenna"
          : "input";

/** The inputs as small chips, on a room's block: the one on screen is pressed. */
function SourceChips({ entity, media, boxInput }) {
  const { devices } = tvSources(media.source_list, boxInput);
  return html`<div class="chips">
    ${devices.map(
      (source) => html`<button
        type="button"
        class=${`chip small${source === boxInput ? " box" : ""}`}
        aria-pressed=${String(source === media.source)}
        onClick=${(event) => {
          event.stopPropagation();
          call("media_player", "select_source", entity, { source });
        }}
      >
        <${Icon} name=${SOURCE_ICON(source, boxInput)} />${sourceLabel(source, boxInput)}
      </button>`,
    )}
  </div>`;
}

// ---- the volume -----------------------------------------------------------------------

// MediaPlayerEntityFeature bits.
const VOLUME_MUTE = 8;
const VOLUME_SET = 4;
const VOLUME_STEP = 1024;

// Where an LG can send its sound (webOS's names, as tv.py's SOUND_OUTPUTS): offered by holding the
// volume button. Bluetooth is the headphones the TV was last paired with.
const SOUND_OUTPUTS = [
  { id: "tv_speaker", icon: "tv" },
  { id: "external_arc", icon: "soundbar" },
  { id: "bt_soundbar", icon: "headphones" },
];

/** Sending the TV's sound elsewhere: [the output being joined, choose(id)]. Headphones take a few seconds, and may not come. */
function useSoundOutput(appliance, media) {
  const [joining, setJoining] = useState(null);
  const choose = (id) => {
    if (joining || id === media.sound_output) return;
    setJoining(id);
    if (id === "bt_soundbar") toast(t("tv.sound.joining"));
    post(`api/tv/${encodeURIComponent(appliance.id)}/sound`, { output: id })
      .then((answer) => {
        if (answer.took) {
          if (id === "bt_soundbar") toast(t("tv.sound.joined"));
          return;
        }
        if (id === "bt_soundbar") return toast(t("tv.sound.bt_missing"));
        const now = SOUND_OUTPUTS.find((output) => output.id === answer.sound_output);
        toast(t("tv.sound.stayed", { output: now ? t(`tv.sound.${now.id}`) : answer.sound_output || "?" }));
      })
      .catch((error) => toast(error.message))
      .finally(() => setJoining(null));
  };
  return [joining, choose];
}

/**
 * The TV's volume, 0 to 100 %: drag or tap the bar, and the mute button beside it. The bar stays
 * where it was left while the TV gets there (by steps on a soundbar, see volume.py). On a TV that
 * says where its sound goes (an LG), the bar names it, and holding the button opens a small menu of
 * the outputs: the TV's speakers, its eARC and Bluetooth headphones (the tabs' gesture: quick-actions.js).
 */
function pcLevel(pc, target, level) {
  return post(`api/pc/${encodeURIComponent(pc.id)}/volume`, { target, level }).catch((e) => toast(e.message));
}

export function TvVolume({ appliance, entity, media, now }) {
  const features = media.supported_features ?? VOLUME_SET | VOLUME_MUTE;
  const outputs = !!appliance && media.sound_output != null;
  const [joining, choose] = useSoundOutput(appliance || { id: "" }, media);
  const [menu, hold, close, show] = useHoldMenu(choose, outputs);
  const level = media.volume_level != null && !!(features & (VOLUME_SET | VOLUME_STEP));
  if (!level && !outputs && !(features & VOLUME_STEP)) return null;
  const targets = volumeTargets(store.guest ? null : now, appliance?.roles || { media: entity });
  const setVolume = (value) => {
    for (const output of targets) {
      if (output.entity) call("media_player", "volume_set", output.entity, { volume_level: value / 100 });
      else pcLevel(now.pc, output.target, value);
    }
  };
  const muted = !!media.is_volume_muted;
  const canMute = !!(features & VOLUME_MUTE);
  const sound = SOUND_OUTPUTS.find((output) => output.id === media.sound_output) || null;
  const where = sound ? t(`tv.sound.${sound.id}.short`) : media.sound_output || "";
  const group = targets.map((out) => out.name).join(" + ");
  const name = targets.length > 1 ? (now.onPc ? "TV + PC" : group) : outputs && where ? `${t("tv.volume")} · ${where}` : t("tv.volume");
  const mute = t(muted ? "tv.unmute" : "tv.mute");
  const tip = outputs ? (canMute ? `${mute} · ${t("tv.sound.hold")}` : t("tv.sound")) : mute;
  const actions = SOUND_OUTPUTS.map((output) => ({
    id: output.id,
    label: t(`tv.sound.${output.id}`),
    icon: output.icon,
    kind: `sound ${output.id}`,
    place: output.id === joining ? t("tv.sound.going") : output.id === media.sound_output ? t("tv.sound.now") : t(`tv.sound.${output.id}.hint`),
    checked: output.id === media.sound_output,
  }));
  return html`<div class="tv-volume-group" onClick=${stop}>
    ${canMute || outputs
      ? html`<button
          type="button"
          class=${`round tv-mute${muted ? " on" : ""}${outputs ? " holds" : ""}${joining ? " joining" : ""}`}
          aria-pressed=${canMute ? String(muted) : null}
          aria-haspopup=${outputs ? "menu" : null}
          aria-label=${canMute ? mute : t("tv.sound")}
          title=${tip}
          ...${hold}
          onClick=${(event) => (canMute ? call("media_player", "volume_mute", entity, { is_volume_muted: !muted }) : show(event.currentTarget))}
        >
          <${Icon} name=${muted ? "mute" : sound?.id === "bt_soundbar" ? "headphones" : "volume"} />
        </button>`
      : null}
    ${level
      ? html`<${Bar}
          className=${`tv-volume${muted ? " muted" : ""}`}
          value=${Math.round(media.volume_level * 100)}
          min=${0}
          max=${100}
          name=${name}
          label=${targets.length > 1 ? group : name}
          idle=${muted ? t("tv.muted") : null}
          disabled=${!!joining}
          onCommit=${setVolume}
        />`
      : features & VOLUME_STEP ? html`<${VolumeSteps} entity=${entity} name=${name} />` : html`<small class="tv-sound-now">${where}</small>`}
    ${outputs && html`<button type="button" class="round" aria-label=${t("tv.sound")} title=${t("tv.sound")}
      disabled=${!!joining} onClick=${(event) => show(event.currentTarget)}><${Icon} name=${sound?.icon || "soundbar"} /></button>`}
    ${menu &&
    html`<${FloatingMenu}
      actions=${actions}
      anchor=${menu.anchor}
      active=${menu.active}
      held=${menu.held}
      label=${t("tv.sound")}
      width=${280}
      onPick=${(id) => {
        close();
        choose(id);
      }}
      onClose=${close}
    />`}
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
  if (playing) {
    // Disney+ names the series as the title and its episode in the artist: "S1:E8 Part Eight: ...".
    const told = !playing.series && playing.title ? /^S(\d+)\s*:\s*E(\d+)\s+(.+)$/i.exec((playing.artist || "").trim()) : null;
    if (told) Object.assign(playing, { series: playing.title, title: told[3], season: Number(told[1]), episode: Number(told[2]), artist: null });
    placed(playing);
  }
  // The PC plugged into this TV (pc.js) and whether the TV shows it now.
  const pc = pcOf(appliance);
  return { on, media, box: b, hasBox: !!box, boxInput, onBox, playing, pc, onPc: on && pcShown(pc) };
}

/**
 * What plays, as the series the server placed it under: an app that only names the episode
 * (Crunchyroll) still shows its series, season, episode and poster. The episode is the one last
 * watched, or the one that follows it, which is told apart by its title.
 */
function placed(playing) {
  const name = playing.series || playing.title;
  if (!name) return;
  const same = (show) => !show.app || !playing.app || show.app === playing.app;
  const watched = store.watched || [];
  const show =
    watched.find((item) => same(item) && item.name === name) ||
    watched.find((item) => same(item) && item.series !== false && item.episode_title && item.episode_title === playing.title) ||
    watched.find((item) => same(item) && item.series !== false && item.next?.name && item.next.name === playing.title);
  if (!show) return;
  playing.show = show;
  playing.poster = show.poster || show.art || null;
  if (playing.series || show.series === false) return;
  const episode = show.episode_title === playing.title ? { season: show.season, number: show.episode } : show.next?.name === playing.title ? show.next : null;
  if (!episode) return;
  playing.series = show.name;
  playing.season = episode.season;
  playing.episode = episode.number;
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
  if (now.onPc) return [t("pc.short"), pcTitle(now.pc)].filter(Boolean).join(" · ");
  if (now.onBox) {
    if (hasMedia(now.playing)) return [appLabel(now.playing.app), now.playing.series || now.playing.title].filter(Boolean).join(" · ");
    return now.playing?.app ? `${t("tv.box")} · ${appLabel(now.playing.app)}` : t("tv.box");
  }
  return now.media.media_title || (now.media.source ? sourceLabel(now.media.source, now.boxInput) : t("appliance.state.on"));
}

/** The cover of what plays, or the app's mark when there is none (or it fails to load). */
function Art({ playing, size = "" }) {
  const [broken, setBroken] = useState(null);
  // The app's own picture of what plays; else the poster of the series it was placed under.
  const src = playing?.picture ? `api/tv/art/${playing.entity}?v=${encodeURIComponent(playing.picture)}` : playing?.poster || null;
  if (!src || broken === src) return html`<${AppMark} app=${playing?.app || "TV"} size=${size} />`;
  return html`<img class=${`tv-art ${size}${playing.picture ? "" : " poster"}`} src=${src} alt="" loading="lazy" onError=${() => setBroken(src)} />`;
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

/**
 * The sheet's progress bar: drag it (or tap a point) to move through what plays. Where it was
 * dropped is shown until the Apple TV reports its new position.
 */
function Scrubber({ appliance, playing, now }) {
  const track = useRef(null);
  const [drag, setDrag] = useState(null); // seconds, while a finger is on the bar
  const [sent, setSent] = useState(null); // { to, at, report }: what was asked, until a new report comes
  const reported = position(playing, now);
  if (reported == null || !playing.duration) return null;
  const waiting = sent && sent.report === playing.updatedAt && now - sent.at < 6000;
  const at = drag ?? (waiting ? Math.min(playing.duration, sent.to + (isPlaying(playing) ? Math.max(0, now - sent.at) / 1000 : 0)) : reported);
  const pct = Math.min(100, (at / playing.duration) * 100);
  const point = (event) => {
    const box = track.current.getBoundingClientRect();
    return Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)) * playing.duration;
  };
  const drop = (event) => {
    if (drag == null) return;
    const to = Math.round(point(event));
    setDrag(null);
    setSent({ to, at: Date.now(), report: playing.updatedAt });
    navigator.vibrate?.(8);
    post(`api/tv/${encodeURIComponent(appliance.id)}/seek`, { position: to }).catch((error) => {
      setSent(null);
      toast(error.message);
    });
  };
  return html`<div class=${`tv-progress with-times scrub${drag != null ? " dragging" : ""}`}>
    <span
      class="tv-scrub"
      ref=${track}
      role="slider"
      aria-label=${t("tv.seek")}
      aria-valuemin="0"
      aria-valuemax=${Math.round(playing.duration)}
      aria-valuenow=${Math.round(at)}
      aria-valuetext=${clock(at)}
      onPointerDown=${(event) => {
        if (event.button) return;
        event.stopPropagation(); // not a hold on the card around it
        event.currentTarget.setPointerCapture?.(event.pointerId);
        setDrag(point(event));
      }}
      onPointerMove=${(event) => drag != null && setDrag(point(event))}
      onPointerUp=${drop}
      onPointerCancel=${() => setDrag(null)}
      onClick=${stop}
    >
      <span class="track"><i style=${{ width: `${pct}%` }}></i></span>
      <span class="thumb" style=${{ left: `${pct}%` }}></span>
    </span>
    <span class="times"><span>${clock(at)}</span><span>−${clock(playing.duration - at)}</span></span>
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
      sayIfTvAsleep(await post(`api/tv/${encodeURIComponent(appliance.id)}/app`, { app: app || null }), app);
      onOpened?.(app);
    } catch (error) {
      toast(error.message);
    } finally {
      setOpening(null);
    }
  };
  return [opening, open];
}

function AppTiles({ appliance, now, launcher, big = false, here = false }) {
  const [opening, open] = launcher;
  const { tiles } = streamerApps(now.box.source_list || []);
  if (!tiles.length) return null;
  const current = !here && now.onBox ? now.playing?.app : null;
  return html`<div class=${`tv-apps${big ? " big" : ""}`} role="group" aria-label=${t(here ? "player.local" : "tv.watch")} onClick=${stop}>
    ${tiles.map(
      (app) => html`<button
        type="button"
        key=${app}
        class=${`tv-app${opening === app ? " opening" : ""}`}
        aria-pressed=${String(app === current)}
        title=${here ? appLabel(app) : t("tv.open", { app: appLabel(app) })}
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

/**
 * One series watched before: a tap puts it back on, a hold (or a right click) shows its card.
 * While «Seguir viendo» is being edited, a tap does nothing and its × takes it off.
 */
/**
 * How a card of the library behaves: a tap shows its card (its ficha), holding it starts choosing
 * (`pick.hold`); while choosing, a tap picks it or lets it go. `pick` is null where nothing is chosen
 * (the TV's strip).
 */
function usePick(pick, onOpen) {
  const hold = useLongPress(pick ? pick.hold : null);
  const onClick = () => (pick?.on ? pick.toggle() : onOpen());
  return { hold, onClick, className: pick?.on ? ` picking${pick.selected ? " picked" : ""}` : "" };
}

/** The tick in a card's corner while choosing: filled when the card is picked. */
function PickMark({ pick }) {
  if (!pick?.on) return null;
  return html`<span class=${`tv-pick${pick.selected ? " on" : ""}`} aria-hidden="true"><${Icon} name="check" /></span>`;
}

function ShowCard({ show, playing, opening, onResume, onInfo, pick = null }) {
  const card = usePick(pick, () => onInfo?.(show));
  const brand = brandOf(show.app)?.key || "plain";
  const cover = show.poster || show.art;
  const pct = show.position != null && show.duration && !show.finished ? Math.min(100, (show.position / show.duration) * 100) : null;
  const label = t(show.resumes === "episode" ? "tv.resume_episode" : "tv.resume_app", { name: show.name, app: appLabel(show.app) || "" });
  const news = trackedOf(show.catalog)?.fresh;
  const picking = pick?.on;
  return html`<div class=${`tv-show${playing ? " now" : ""}${opening === show.id ? " opening" : ""}${card.className}`} role="listitem" ...${card.hold}>
    <button
      type="button"
      class="tv-show-open"
      title=${picking ? null : t("tv.info", { name: show.name })}
      aria-pressed=${picking ? String(pick.selected) : null}
      onClick=${card.onClick}
    >
      <span class=${`tv-show-art ${brand}`}>
        ${cover ? html`<img class=${show.poster ? null : "video-thumb"} src=${cover} alt="" loading="lazy" draggable=${false} />` : html`<span class="tv-show-initials" aria-hidden="true">${show.name}</span>`}
        <span class="tv-show-app"><${AppMark} app=${show.app || "TV"} size="xs" /></span>
        ${picking
          ? null
          : playing
            ? html`<span class="tv-show-badge">${t("tv.now")}</span>`
            : news
              ? html`<${FreshDot} />`
              : show.fresh > 0 && html`<span class="tv-show-badge fresh">${t("tv.show.fresh")}</span>`}
        ${pct != null && html`<span class="tv-show-progress"><i style=${{ width: `${pct}%` }}></i></span>`}
        <${PickMark} pick=${pick} />
      </span>
      ${cover && html`<b>${show.name}</b>`}
      <small>${showLine(show)}</small>
    </button>
    ${!picking &&
    !playing &&
    onResume &&
    html`<button
      type="button"
      class="tv-show-play"
      title=${label}
      aria-label=${label}
      disabled=${!!opening && opening !== show.id}
      onClick=${(event) => {
        event.stopPropagation();
        onResume(show);
      }}
    >
      <${Icon} name="play" />
    </button>`}
  </div>`;
}

/** One title of «Mi lista»: its poster and name; a tap shows its card, where it is started or taken off. */
function WantedCard({ item, onInfo, pick = null }) {
  const card = usePick(pick, () => onInfo(item));
  const brand = brandOf(item.app)?.key || "plain";
  return html`<div class=${`tv-show wanted${card.className}`} role="listitem" ...${card.hold}>
    <button type="button" class="tv-show-open" title=${pick?.on ? null : t("tv.info", { name: item.title })} aria-pressed=${pick?.on ? String(pick.selected) : null} onClick=${card.onClick}>
      <span class=${`tv-show-art ${brand}`}>
        ${item.poster ? html`<img src=${item.poster} alt="" loading="lazy" draggable=${false} />` : html`<span class="tv-show-initials" aria-hidden="true">${item.title}</span>`}
        ${item.app && html`<span class="tv-show-app"><${AppMark} app=${item.app} size="xs" /></span>`}
        ${!pick?.on && trackedOf(item.catalog)?.fresh && html`<${FreshDot} />`}
        <${Avatar} id=${item.by} name=${item.by_name} label=${item.by ? t("tv.list.by", { name: item.by_name }) : null} />
        <${PickMark} pick=${pick} />
      </span>
      ${item.poster && html`<b>${item.title}</b>`}
      <small>${[item.kind === "film" ? t("tv.info.film") : null, item.year].filter(Boolean).join(" · ")}</small>
    </button>
  </div>`;
}

const RECENT_EPISODE_S = 60 * 86400; // an older newest episode is said without its day

/** A series followed and not in the other rows: a tap shows its card. */
function TrackedCard({ item, onInfo, pick = null }) {
  const card = usePick(pick, () => onInfo(item));
  const brand = brandOf(item.app)?.key || "plain";
  const latest = item.latest;
  const line = item.fresh
    ? t("tv.tracked.new")
    : item.next?.aired
      ? t("tv.tracked.next", { day: shortDay(item.next.aired) })
      : latest?.aired && Date.now() / 1000 - latest.aired < RECENT_EPISODE_S
        ? t("tv.tracked.latest", { where: episodeAt(latest.season, latest.episode), day: shortDay(latest.aired) })
        : latest
          ? episodeAt(latest.season, latest.episode)
          : "";
  return html`<div class=${`tv-show wanted${card.className}`} role="listitem" ...${card.hold}>
    <button type="button" class="tv-show-open" title=${pick?.on ? null : t("tv.info", { name: item.title })} aria-pressed=${pick?.on ? String(pick.selected) : null} onClick=${card.onClick}>
      <span class=${`tv-show-art ${brand}`}>
        <img src=${item.poster} alt="" loading="lazy" draggable=${false} />
        ${item.app && html`<span class="tv-show-app"><${AppMark} app=${item.app} size="xs" /></span>`}
        ${!pick?.on && item.fresh && html`<${FreshDot} />`}
        <${Avatar} id=${item.by} name=${item.by_name} label=${item.by ? t("tv.tracked.by", { name: item.by_name }) : null} />
        <${PickMark} pick=${pick} />
      </span>
      <b>${item.title}</b>
      <small class=${item.fresh ? "tv-new" : ""}>${line}</small>
    </button>
  </div>`;
}

/** The series watched lately on this TV, each with its cover: a row on the strip, a grid in the sheet. */
function ContinueRow({ appliance, now, here = false, big = false, onInfo, onResumed, pickFor = null }) {
  const [opening, setOpening] = useState(null);
  const shows = (store.watched || []).filter((show) => !show.tv || show.tv === appliance.id).slice(0, big ? 12 : 8);
  if (!shows.length) return null;
  const playingNow = (show) => now.onBox && hasMedia(now.playing) && now.playing.show?.id === show.id;
  const resume = async (show) => {
    if (here) {
      const url = localLink(show.app, show);
      if (url) window.open(url, "_blank", "noopener,noreferrer");
      else onInfo({ show });
      return;
    }
    if (opening) return;
    setOpening(show.id);
    try {
      sayIfTvAsleep(await post(`api/tv/${encodeURIComponent(appliance.id)}/resume`, { show: show.id }), show.app);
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
        (show) => html`<${ShowCard}
          key=${show.id}
          show=${show}
          playing=${!here && playingNow(show)}
          opening=${opening}
          onResume=${!here || localLink(show.app, show) ? resume : null}
          onInfo=${onInfo}
          pick=${pickFor ? pickFor(show.id) : null}
        />`,
      )}
    </div>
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

// Near the end of an episode (the credits, or the last minutes) the next one is a tap away.
const NEAR_END_SECONDS = 240;
const NEAR_END_SHARE = 0.85;

/** Whether what plays is an episode of a series close to its end. */
function nearEnd(playing, tick) {
  if (!playing?.duration || !(playing.series || playing.show?.series)) return false;
  const at = position(playing, tick);
  return at != null && (playing.duration - at <= NEAR_END_SECONDS || at / playing.duration >= NEAR_END_SHARE);
}

/** «T1 · E6 · Its name»: the episode that follows, when the list knows it. */
function nextLine(playing) {
  const next = playing.show?.next;
  if (!next || playing.show.episode !== playing.episode || playing.show.season !== playing.season) return "";
  return [t("tv.season", { n: next.season }), t("tv.episode", { n: next.number }), next.name].filter((part) => part != null && part !== "").join(" · ");
}

/** The next episode, now: the button that shows near the end of one. */
function NextEpisode({ appliance, now, tick, compact = false }) {
  const [busy, setBusy] = useState(false);
  // A party guest (guest.js) has the remote only: the series and their episodes are the house's.
  if (store.guest || !now.onBox || !hasMedia(now.playing) || !nearEnd(now.playing, tick)) return null;
  const line = nextLine(now.playing);
  const go = async (event) => {
    event.stopPropagation();
    if (busy) return;
    setBusy(true);
    try {
      const result = await post(`api/tv/${encodeURIComponent(appliance.id)}/episode`, { to: "next" });
      if (!result.changed && result.how !== "page") toast(t("tv.next_episode.failed"));
    } catch (error) {
      toast(error.message || String(error));
    } finally {
      setBusy(false);
    }
  };
  if (compact) {
    return html`<button type="button" class=${`round tv-next${busy ? " busy" : ""}`} aria-label=${t("tv.next_episode")} title=${line ? `${t("tv.next_episode")} · ${line}` : t("tv.next_episode")} onClick=${go}>
      <${Icon} name="forward" />
    </button>`;
  }
  return html`<button type="button" class=${`btn primary tv-next-episode${busy ? " busy" : ""}`} disabled=${busy} onClick=${go}>
    <${Icon} name="forward" />
    <span>${busy ? t("tv.next_episode.going") : t("tv.next_episode")}${line ? html`<small>${line}</small>` : ""}</span>
  </button>`;
}

const HOLD_MS = 300; // held this long, the button shows the sofa's light to slide
const MOVED_PX = 9; // moved this far before that: a scroll, not a hold
const PX_PER_PERCENT = 1.2; // sliding this far moves the sofa's light 1 %: 0 to 100 within a thumb's reach

/**
 * The cinema mode (cinema.py). A tap puts it on or undoes it (the lights back). Held, a bar shows over it
 * with the sofa's light: sliding the finger sets it, and letting go puts the mode on at that light (or
 * moves the sofa there if it is on already). The keyboard taps it with Enter, and sets the light with
 * the arrows while it has the focus.
 */
export function CinemaChip({ appliance, now }) {
  const [busy, setBusy] = useState(false);
  const [sliding, setSliding] = useState(null); // the sofa's light shown while held, in %
  const press = useRef(null);
  useEffect(() => () => clearTimeout(press.current?.timer), []);
  if (!store.cinema || !now.on) return null;
  const mode = store.cinema.active?.[appliance.id];
  const on = !!mode;
  // The house's sofa light is kept as it is: what is chosen here is for this time only (cinema.py keeps
  // it with the mode, and the next mode starts at the house's again). The bar marks the house's.
  const house = store.cinema.level ?? 20;
  const base = mode?.level ?? house;
  const send = async (body) => {
    if (busy) return;
    setBusy(true);
    try {
      store.cinema = await post("api/cinema", { tv: appliance.id, ...body });
    } catch (error) {
      toast(error.message || String(error));
    } finally {
      setBusy(false);
    }
  };
  const clampLevel = (value) => Math.max(1, Math.min(100, Math.round(value)));
  const handlers = {
    onPointerDown: (event) => {
      if (event.button || busy) return;
      event.stopPropagation();
      const held = { x: event.clientX, y: event.clientY, from: base, level: base, holding: false };
      held.timer = setTimeout(() => {
        held.holding = true;
        held.x = held.lastX ?? held.x; // the bar moves from where the finger is when it shows
        navigator.vibrate?.(12);
        setSliding(held.level);
      }, HOLD_MS);
      press.current = held;
      event.currentTarget.setPointerCapture?.(event.pointerId);
    },
    onPointerMove: (event) => {
      const held = press.current;
      if (!held) return;
      held.lastX = event.clientX;
      if (!held.holding) {
        if (Math.hypot(event.clientX - held.x, event.clientY - held.y) > MOVED_PX) {
          clearTimeout(held.timer);
          press.current = null; // a scroll or a swipe
        }
        return;
      }
      event.preventDefault();
      const level = clampLevel(held.from + (event.clientX - held.x) / PX_PER_PERCENT);
      if (level !== held.level) {
        held.level = level;
        if (level === 1 || level === 100 || level % 10 === 0) navigator.vibrate?.(4);
        setSliding(level);
      }
    },
    onPointerUp: (event) => {
      const held = press.current;
      press.current = null;
      if (!held) return;
      event.stopPropagation();
      clearTimeout(held.timer);
      if (held.holding) {
        setSliding(null);
        send({ on: true, level: held.level });
      } else send({ on: !on });
    },
    onPointerCancel: () => {
      clearTimeout(press.current?.timer);
      press.current = null;
      setSliding(null);
    },
    onContextMenu: (event) => event.preventDefault(),
    onClick: (event) => {
      event.stopPropagation();
      if (event.detail === 0) send({ on: !on }); // the keyboard's Enter: a pointer's tap was sent on its way up
    },
    onKeyDown: (event) => {
      const step = { ArrowRight: 5, ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5 }[event.key];
      if (!step) return;
      event.preventDefault();
      send({ on: true, level: clampLevel(base + step) });
    },
  };
  const title = `${t(on ? "tv.cinema.undo" : "tv.cinema.start")}. ${t("tv.cinema.hold")}`;
  return html`<span class=${`tv-cinema-wrap${sliding !== null ? " sliding" : ""}`}>
    ${sliding !== null &&
    html`<span class="tv-cinema-slider" role="status" aria-live="polite" aria-label=${t("tv.cinema.sofa", { level: sliding })}>
      <span class="tv-cinema-slider-head"><span><${Icon} name="sofa" />${t("tv.cinema.sofa_light")}</span><b>${sliding}<small>%</small></b></span>
      <span class="tv-cinema-slider-row">
        <${Icon} name="moon" />
        <span class="tv-cinema-slider-track" style=${`--level:${sliding}%;--house:${house}%`}><span class="tv-cinema-slider-fill"></span><span class="tv-cinema-slider-house" title=${t("tv.cinema.house", { level: house })}></span><span class="tv-cinema-slider-thumb"></span></span>
        <${Icon} name="sun" />
      </span>
    </span>`}
    <button type="button" class=${`tv-cinema${on ? " on" : ""}${busy ? " busy" : ""}`} title=${title} aria-label=${title} aria-pressed=${String(on)} ...${handlers}>
      <${Icon} name="sofa" /><span>${t("tv.cinema")}${on ? ` · ${mode.level ?? base} %` : ""}</span>${on && html`<${Icon} name="x" />`}
    </button>
  </span>`;
}

/**
 * The cinema mode at the bottom of «Mando», like the volume: the round button puts it on or undoes it
 * (the lights back), and the bar sets the sofa's light, putting it on at that light. What is chosen is
 * for this time only: the next mode starts at the house's (cinema.py).
 */
function CinemaRow({ appliance }) {
  const [busy, setBusy] = useState(false);
  const mode = store.cinema?.active?.[appliance.id];
  const on = !!mode;
  const level = mode?.level ?? store.cinema?.level ?? 20;
  const send = async (body) => {
    setBusy(true);
    try {
      store.cinema = await post("api/cinema", { tv: appliance.id, ...body });
    } catch (error) {
      toast(error.message || String(error));
    } finally {
      setBusy(false);
    }
  };
  const title = t(on ? "tv.cinema.undo" : "tv.cinema.start");
  return html`<div class=${`tv-volume-group tv-cinema-row${on ? " on" : ""}`}>
    <button type="button" class=${`round tv-cinema-switch${on ? " on" : ""}${busy ? " busy" : ""}`} aria-pressed=${String(on)} aria-label=${title} title=${title} disabled=${busy} onClick=${() => send({ on: !on })}>
      <${Icon} name="sofa" />
    </button>
    <${Bar}
      className=${`tv-cinema-bar${on ? "" : " off"}`}
      value=${level}
      min=${1}
      max=${100}
      name=${on ? `${t("tv.cinema")} · ${t("tv.cinema.sofa_light")}` : t("tv.cinema")}
      label=${t("tv.cinema.sofa_light")}
      idle=${on ? null : t("tv.cinema.off")}
      onCommit=${(value) => send({ on: true, level: value })}
    />
  </div>`;
}

/** Under everything in «Mando»: the cinema mode, and the PC's screen while the TV shows it. */
function RoomBlock({ appliance, now }) {
  const cinema = !!store.cinema;
  if (!now.on || (!cinema && !now.onPc)) return null;
  return html`<section class="tv-room" aria-label=${t("tv.room")}>
    ${cinema && html`<${CinemaRow} appliance=${appliance} />`}
    ${now.onPc && html`<${PcScreen} pc=${now.pc} />`}
  </section>`;
}

/**
 * The power button's «on»: the TV alone, on the input it had (tv.py power_on), asked again for a while
 * if it does not answer. Choosing an input or an app is what switches inputs, never this.
 */
export function powerOn(appliance) {
  toast(t("tv.power.waking"));
  return post(`api/tv/${encodeURIComponent(appliance.id)}/power`)
    .then((result) => !result.tv_on && toast(t("tv.power.late")))
    .catch((error) => toast(error.message));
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
      if (now.on) call("media_player", "turn_off", appliance.roles.media);
      else powerOn(appliance);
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
        ${showing ? html`<${Art} playing=${now.playing} />` : html`<span class="appliance-icon"><${Icon} name=${now.onPc ? "monitor" : "tv"} /></span>`}
        <span class="tv-text">
          <b>${showing ? now.playing.series || now.playing.title : appliance.name}</b>
          <small>${showing ? [appLabel(now.playing.app), episodeLine(now.playing)].filter(Boolean).join(" · ") : headline(appliance, now)}</small>
          ${showing && html`<${Progress} playing=${now.playing} now=${tick} />`}
        </span>
      </button>
      <${CinemaChip} appliance=${appliance} now=${now} />
      <${NextEpisode} appliance=${appliance} now=${now} tick=${tick} compact />
      <${PlayPause} appliance=${appliance} now=${now} />
      <${PowerButton} appliance=${appliance} now=${now} />
    </div>
    ${now.on && now.media.source_list?.length > 0 && html`<div class="tv-sources"><${SourceChips} entity=${entity} media=${now.media} boxInput=${now.boxInput} /></div>`}
    ${now.on && html`<${TvVolume} appliance=${appliance} entity=${entity} media=${now.media} now=${now} />`}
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
/** The TV off: one «Encender» that keeps its input (powerOn), pulsing until it answers. */
function TvOff({ appliance }) {
  const [waking, setWaking] = useState(false);
  const wake = () => {
    setWaking(true);
    powerOn(appliance).finally(() => setWaking(false));
  };
  return html`<div class=${`tv-remote-off tv-off${waking ? " waking" : ""}`}>
    <span class="appliance-icon"><${Icon} name="power" /></span>
    <small>${t(waking ? "tv.power.waking" : "tv.remote.off")}</small>
    <button type="button" class="btn primary" disabled=${waking} onClick=${wake}><${Icon} name="power" />${t("tv.on")}</button>
  </div>`;
}

/**
 * «Mando»'s player, one card: the bar to drag through the episode (and the next one,
 * near the end) while the Apple TV plays, and the remote of what is on screen (`remote`), which says
 * what it is: the rail above says which input. The cover's colours light the card while it plays.
 * With the TV off it says so: the rail's tiles switch it on with what to watch.
 */
function TvPlayer({ appliance, now, remote }) {
  const tick = useTick(isPlaying(now.playing));
  if (!now.on) {
    return html`<${TvOff} appliance=${appliance} />`;
  }
  const playing = now.onBox && hasMedia(now.playing) ? now.playing : null;
  const live = (playing && isPlaying(playing)) || (now.onPc && now.pc?.state?.page?.video && !now.pc.state.page.video.paused);
  return html`<section class=${`tv-player${playing || now.onPc ? " playing" : ""}${live ? " live" : ""}`} aria-label=${t("tv.player")}>
    ${playing?.picture && html`<div class="tv-hero-glow" aria-hidden="true"><${Art} playing=${playing} /></div>`}
    ${playing && html`<${Scrubber} appliance=${appliance} playing=${playing} now=${tick} />`}
    <${NextEpisode} appliance=${appliance} now=${now} tick=${tick} />
    ${remote && html`<div class="tv-player-remote" key=${now.onPc ? "pc" : now.onBox ? "box" : "tv"}>${remote}</div>`}
  </section>`;
}

function MoreApps({ now, launcher, here }) {
  const [shown, setShown] = useState(false);
  const [opening, open] = launcher;
  const rest = streamerApps(now.box.source_list || []).rest.filter((app) => !here || localLink(app));
  if (!rest.length) return null;
  return html`<button type="button" class="chip quiet tv-more" aria-expanded=${String(shown)} onClick=${() => setShown(!shown)}>
      <${Icon} name="grid" />${t("tv.more_apps", { n: rest.length })}
    </button>
    ${shown &&
    html`<div class="chips apps">
      ${rest.map(
        (app) => html`<button type="button" class="chip" aria-pressed=${String(!here && now.onBox && now.playing?.app === app)} disabled=${!!opening} onClick=${() => open(app)}>
          <${AppMark} app=${app} size="xs" />${appLabel(app)}
        </button>`,
      )}
    </div>`}`;
}

// ---- the sheet's tabs ------------------------------------------------------------------------

const PANE_ICON = { library: "grid", esports: "gamepad", remote: "remote", find: "sparkles" };
const PANE_TONE = { find: "ai", esports: "live" };

/** «Próximo a las 18:00», «3 en directo» or «Agenda»: what the Esports tab says under its name. */
function esportsHint(live) {
  if (live) return t("tv.tab.live", { n: live });
  const now = Date.now();
  const midnight = new Date();
  midnight.setHours(24, 0, 0, 0);
  const next = Object.values(store.esports?.briefs || {})
    .flatMap((brief) => brief.matches || [])
    .map((match) => match.start * 1000)
    .filter((start) => start > now && start < midnight.getTime())
    .sort((a, b) => a - b)[0];
  return next ? t("tv.tab.next", { time: new Date(next).toLocaleTimeString(effectiveLang(), { hour: "2-digit", minute: "2-digit" }) }) : t("tv.tab.agenda");
}

/** What the remote drives now, for its tab: the Apple TV, the PC (and its site), another input, or nothing. */
function remoteHint(now) {
  if (!now.on) return t("tv.tab.off");
  if (now.onPc) return [t("pc.short"), pcSite(now.pc) || gameName(now.pc)].filter(Boolean).join(" · ");
  if (now.onBox) return t("tv.box");
  return now.media.source ? sourceLabel(now.media.source, now.boxInput) : t("appliance.state.on");
}

/**
 * The sheet's tabs as a pill of liquid glass, the same as Casa's switch and the navigation: each tab
 * with its icon, its name and one live line (what is new, what is on, what the remote drives). The
 * indicator slides and stretches, and can be dragged from one tab to the next (vendor/cristal-liquido).
 */
function TvTabs({ panes, pane, hints, badges, onPick }) {
  const nav = useRef(null);
  const tabs = useRef(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  useEffect(() => {
    const glass = window.LiquidGlass;
    if (!glass || !nav.current) return undefined;
    const lens = glass.refract(nav.current);
    // The sheet owns the state: a tap, a drag or an arrow key that ends on a tab picks it.
    tabs.current = glass.tabs(nav.current, { aria: false, onChange: (_, tab) => pick.current(tab.dataset.pane) });
    return () => {
      lens.destroy();
      tabs.current?.destroy();
      tabs.current = null;
    };
  }, []);
  useEffect(() => tabs.current?.refresh(), [pane, panes.join("|")]);
  const size = panes.length >= 4 ? " many" : panes.length === 3 ? " three" : "";
  return html`<div class=${`lg lg-tabbar panel-switch tv-tabs${size}`} role="tablist" aria-label=${t("tv.tabs")} ref=${nav} style=${`--panels:${panes.length}`}>
    <span class="lg-indicator" aria-hidden="true"></span>
    ${panes.map((name) => {
      const badge = badges[name];
      return html`<button
        type="button"
        role="tab"
        key=${name}
        data-pane=${name}
        class=${`lg-tab panel-tab tv-tab ${name}${PANE_TONE[name] ? ` tone-${PANE_TONE[name]}` : ""}`}
        aria-selected=${String(pane === name)}
        tabindex=${pane === name ? 0 : -1}
        onClick=${() => !window.LiquidGlass && onPick(name)}
      >
        <span class="panel-tab-icon">
          <${Icon} name=${PANE_ICON[name]} />
          ${badge && html`<span class=${`panel-badge ${badge.tone}`} role="img" aria-label=${badge.label}></span>`}
        </span>
        <span class="panel-tab-text">
          <b>${t(`tv.pane.${name}`)}</b>
          <small>${hints[name] || " "}</small>
        </span>
      </button>`;
    })}
  </div>`;
}

// ---- «Mando»: what is on screen, and the remote of that --------------------------------------------

// MediaPlayerEntityFeature bits for the TV's own keys.
const PAUSE = 1;
const PREVIOUS_TRACK = 16;
const NEXT_TRACK = 32;
const PLAY = 16384;

/**
 * What the TV can show, as big tiles: the Apple TV and the PC first (each saying what it is up to),
 * then the other inputs. The one on screen is lit, and the remote under it is its remote; a tap on
 * another puts it on the TV (the Apple TV and the PC turn the TV on as well). The TV's own apps fold
 * into a last tile.
 */
function SourceRail({ appliance, now, launcher, pcOrders }) {
  const [more, setMore] = useState(false);
  const [asked, setAsked] = useState(null); // the input just asked for, lit until the TV gets there
  const [opening, open] = launcher;
  const entity = appliance.roles.media;
  const media = now.media;
  const pc = now.pc;
  const pcInput = pc?.input || null;
  const { devices, apps } = tvSources(media.source_list || [], now.boxInput);
  const current = now.onPc ? "pc" : now.onBox ? "box" : now.on ? media.source : null;
  useEffect(() => setAsked(null), [current]);
  // An input the TV never got to stops looking chosen after a while.
  useEffect(() => {
    if (asked == null) return undefined;
    const timer = setTimeout(() => setAsked(null), 12000);
    return () => clearTimeout(timer);
  }, [asked]);
  const tiles = [];
  if (now.hasBox) {
    const app = now.onBox ? (hasMedia(now.playing) ? now.playing.series || now.playing.title : appLabel(now.playing?.app)) : null;
    tiles.push({
      id: "box",
      icon: "tv",
      name: t("tv.box"),
      hint: opening === "box" ? t("tv.src.opening") : now.onBox ? app || t("tv.src.on_screen") : now.on ? t("tv.src.put") : t("tv.src.turn_on"),
      busy: opening === "box",
      go: () => open(null),
    });
  }
  if (pc) {
    tiles.push({
      id: "pc",
      icon: "monitor",
      name: pc.name || t("pc.short"),
      hint:
        pcOrders.busy === "show"
          ? t("tv.src.opening")
          : !now.on
            ? t("tv.src.turn_on")
            : !pc.online && (pc.waking || pc.asleep)
              ? offLabel(pc)
              : now.onPc
                ? pcSite(pc) || gameName(pc) || t("tv.src.on_screen")
                : pc.online
                  ? t("tv.src.put")
                  : t("tv.src.pc_off"),
      busy: pcOrders.busy === "show",
      again: true, // reselect HDMI if the TV reports the right input but has no picture
      go: pcOrders.show,
    });
  }
  if (now.on) {
    for (const source of devices) {
      if (source === now.boxInput || (pcInput && source === pcInput)) continue;
      tiles.push({
        id: source,
        icon: SOURCE_ICON(source, now.boxInput),
        name: sourceLabel(source, now.boxInput),
        hint: source === media.source ? t("tv.src.on_screen") : "",
        go: () => call("media_player", "select_source", entity, { source }),
      });
    }
  }
  if (!tiles.length && !apps.length) return null;
  const lit = asked ?? current;
  // The lit tile is always in sight, however far along the row it is.
  const rail = useRef(null);
  useEffect(() => {
    const tile = rail.current?.querySelector('[aria-pressed="true"]');
    if (!tile || rail.current.scrollWidth <= rail.current.clientWidth) return;
    const left = tile.offsetLeft - rail.current.offsetLeft;
    const right = left + tile.offsetWidth;
    const view = rail.current.scrollLeft;
    if (left < view || right > view + rail.current.clientWidth) rail.current.scrollTo({ left: Math.max(0, left - 16), behavior: "smooth" });
  }, [lit, tiles.length]);
  return html`<div class="tv-src-wrap">
    <div class="tv-src-rail" ref=${rail} role="group" aria-label=${t("tv.src.title")}>
      ${tiles.map(
        (tile) => html`<button
          type="button"
          key=${tile.id}
          class=${`tv-src${tile.busy ? " busy" : ""}`}
          aria-pressed=${String(lit === tile.id)}
          onClick=${() => {
            if (tile.busy || (tile.id === current && !tile.again && !asked)) return;
            navigator.vibrate?.(8);
            setAsked(tile.id);
            const result = tile.go();
            if (tile.id === "pc") result.then(() => setAsked((id) => (id === "pc" ? null : id)));
          }}
        >
          <span class="tv-src-icon"><${Icon} name=${tile.icon} /></span>
          <span class="tv-src-text"><b>${tile.name}</b><small>${tile.hint || " "}</small></span>
        </button>`,
      )}
      ${now.on &&
      apps.length > 0 &&
      html`<button type="button" class="tv-src apps" aria-expanded=${String(more)} aria-pressed=${String(apps.includes(media.source))} onClick=${() => setMore(!more)}>
        <span class="tv-src-icon"><${Icon} name="grid" /></span>
        <span class="tv-src-text"><b>${t("tv.src.apps")}</b><small>${apps.includes(media.source) ? media.source : t("tv.src.apps_n", { n: apps.length })}</small></span>
      </button>`}
    </div>
    ${now.on &&
    more &&
    html`<div class="chips apps tv-src-apps">
      ${apps.map(
        (source) => html`<button type="button" class="chip small" aria-pressed=${String(source === media.source)} onClick=${() => call("media_player", "select_source", entity, { source })}>
          ${source}
        </button>`,
      )}
    </div>`}
  </div>`;
}

/** The TV on an input Atalaya does not drive (the PS5, the TDT, one of its own apps): what it can still do. */
function TvOwnRemote({ appliance, now }) {
  const entity = appliance.roles.media;
  const media = now.media;
  const source = media.source || "";
  const features = media.supported_features || 0;
  const live = TUNER.test(source);
  const isApp = !live && !tvSources(media.source_list || [], now.boxInput).devices.includes(source) && !!source;
  const key = (service, icon, label) =>
    html`<button type="button" class="chip" onClick=${() => call("media_player", service, entity)}><${Icon} name=${icon} />${label}</button>`;
  const chips = [
    live && features & PREVIOUS_TRACK && key("media_previous_track", "down", t("tv.own.channel_down")),
    live && features & NEXT_TRACK && key("media_next_track", "up", t("tv.own.channel_up")),
    isApp && features & (PAUSE | PLAY) && key("media_play_pause", "playpause", t("tv.play_pause")),
  ].filter(Boolean);
  const label = source ? sourceLabel(source, now.boxInput) : t("appliance.state.on");
  return html`<div class="tv-own">
    <span class="appliance-icon"><${Icon} name=${source ? SOURCE_ICON(source, now.boxInput) : "tv"} /></span>
    <div class="tv-own-text">
      <b>${label}</b>
      <small>${t(live ? "tv.own.live" : isApp ? "tv.own.app" : "tv.own.device")}</small>
    </div>
    ${chips.length > 0 && html`<div class="chips tv-own-keys">${chips}</div>`}
  </div>`;
}

function VolumeSteps({ entity, name }) {
  return html`<div class="tv-volume-group">
    <span>${name}</span>
    ${["down", "up"].map((direction) => html`<button type="button" class="round" key=${direction}
      aria-label=${name + (direction === "up" ? " +" : " −")} onClick=${() => call("media_player", "volume_" + direction, entity, {})}>
      ${direction === "up" ? "+" : "−"}
    </button>`)}
  </div>`;
}

function SourceVolume({ appliance, now }) {
  const { pc, box } = now;
  if (now.onBox && appliance.roles.streamer) {
    const entity = appliance.roles.streamer;
    const features = box.supported_features || 0;
    if (box.volume_level != null && features & (VOLUME_SET | VOLUME_STEP))
      return html`<${Bar} name="Apple TV" label="Apple TV" className="tv-volume" value=${Math.round(box.volume_level * 100)}
        onCommit=${(level) => call("media_player", "volume_set", entity, { volume_level: level / 100 })} />`;
    return features & VOLUME_STEP ? html`<${VolumeSteps} name="Apple TV" entity=${entity} />` : null;
  }
  if (!now.onPc || !pc?.online) return null;
  const { audio, page } = pc.state || {};
  return html`${[
    ["windows", audio?.display ? "Windows · HDMI" : "Windows", audio?.windows, audio?.muted],
    ["player", page?.player === "mpv" ? "mpv" : "Chrome", page?.video?.volume, page?.video?.muted],
  ].map(([target, name, value, muted]) => Number.isFinite(value) && html`<${Bar} key=${target} className="tv-volume"
    name=${name} label=${name} value=${Math.min(100, Math.round(value))} idle=${muted ? t("tv.muted") : null}
    onCommit=${(level) => pcLevel(pc, target, level)} />`)}`;
}

/**
 * The «Mando» tab, one remote for whatever the TV shows: the tiles of what it can show at the top, and
 * under them the remote of the one on screen (the Apple TV's pad, the PC's video, or the TV's own
 * keys), then the TV's volume with its power key, turning it off later and the PC's settings. What does
 * not apply is not there.
 */
function RemotePane({ appliance, now, launcher, energy }) {
  const entity = appliance.roles.media;
  const pc = now.pc;
  const pcOrders = usePcOrders(pc);
  const connected = now.on && now.onBox && !!appliance.roles.streamer_remote;
  const [opening, open] = launcher;
  let body = null; // off, the player says so and the rail switches it on
  if (now.onPc) body = html`<${PcRemote} pc=${pc} />`;
  else if (connected) body = html`<${Remote} appliance=${appliance} />`;
  else if (now.onBox)
    body = html`<div class="tv-remote-off">
      <span class="appliance-icon"><${Icon} name="remote" /></span>
      <small>${t("tv.remote.box_asleep")}</small>
      <button type="button" class="btn small" onClick=${() => open(null)}><${Icon} name="tv" />${t(opening === "box" ? "tv.opening_box" : "tv.remote.wake")}</button>
    </div>`;
  else if (now.on) body = html`<${TvOwnRemote} appliance=${appliance} now=${now} />`;
  return html`${pc && !store.guest && html`<${MacGame} pc=${pc} />`}
    <${SourceRail} appliance=${appliance} now=${now} launcher=${launcher} pcOrders=${pcOrders} />
    <${TvPlayer} appliance=${appliance} now=${now} remote=${body} />
    ${now.on && html`<div class="tv-sheet-volume"><${TvVolume} appliance=${appliance} entity=${entity} media=${now.media} now=${now} /><${OffKey} entity=${entity} /></div>`}
    ${now.on && !store.guest && (now.onPc && pc?.online || now.onBox && now.hasBox) && html`
      <details class="tv-fine-volume">
        <summary>${t("tv.fine_volume")}</summary>
        ${now.media.volume_level != null && html`<${Bar} name="TV" label="TV" className="tv-volume" value=${Math.round(now.media.volume_level * 100)}
          onCommit=${(level) => call("media_player", "volume_set", entity, { volume_level: level / 100 })} />`}
        <${SourceVolume} appliance=${appliance} now=${now} />
      </details>`}
    ${now.on && !store.guest && html`<${SleepTimer} appliance=${appliance} episode=${connected && hasMedia(now.playing)} />`}
    ${!store.guest && html`<${RoomBlock} appliance=${appliance} now=${now} />`}
    ${pc && !store.guest && html`<${PcSettings} pc=${pc} />`}
    ${energy}`;
}

/** The remote's power key, at the end of the volume's row, as on the TV's own remote: off now. */
function OffKey({ entity }) {
  const [busy, setBusy] = useState(false);
  return html`<button
    type="button"
    class=${`round tv-power${busy ? " pending" : ""}`}
    aria-label=${t("tv.off")}
    title=${t("tv.off")}
    disabled=${busy}
    onClick=${() => {
      navigator.vibrate?.(8);
      setBusy(true);
      call("media_player", "turn_off", entity).finally(() => setBusy(false));
    }}
  >
    <${Icon} name="power" />
  </button>`;
}

/** The PC's orders when there is a PC; nothing to send otherwise (the hook is always called). */
function usePcOrders(pc) {
  const orders = usePc(pc || { id: "" });
  return pc ? orders : { busy: null, show: () => {} };
}

// ---- the library ------------------------------------------------------------------------------
const WHOSE_KEY = "tv.list.by"; // whose «Mi lista» this device shows: a person's id, or nothing for everyone's

// The three rows of the library and what choosing in each can do: their cards' keys, how one leaves its
// row, and whether its titles can be given to somebody or put first («Mi lista»).
const ROWS = {
  watched: { title: "tv.continue", key: (item) => item.id, drop: (item) => `api/tv/watched/${encodeURIComponent(item.id)}` },
  wanted: { title: "tv.list", key: (item) => item.key, drop: (item) => `api/tv/wanted/${encodeURIComponent(item.key)}`, arrange: true },
  tracked: { title: "tv.tracked", key: (item) => item.key, drop: (item) => `api/tv/tracked/${encodeURIComponent(item.key)}`, unfollow: true },
};

/** The bar that floats over the library while choosing: how many, and what can be done with them. */
function PickBar({ row, items, picked, busy, onAll, onDrop, onGive, onTop, onFollow, onClose }) {
  const chosen = items.filter((item) => picked.includes(ROWS[row].key(item)));
  const n = chosen.length;
  const people = store.tvPeople || [];
  const followable = row !== "tracked" && chosen.some((item) => item.catalog && !trackedOf(item.catalog));
  const whose = n && chosen.every((item) => item.by === chosen[0].by) ? chosen[0].by : undefined;
  return html`<div class="tv-pickbar lg" role="toolbar" aria-label=${t("tv.pick.title")}>
    <div class="tv-pickbar-head">
      <button type="button" class="iconbtn" aria-label=${t("tv.pick.close")} title=${t("tv.pick.close")} onClick=${onClose}><${Icon} name="x" /></button>
      <b>${n ? t(n === 1 ? "tv.pick.one" : "tv.pick.many", { n }) : t("tv.pick.none")}</b>
      <span class="grow"></span>
      <button type="button" class="chip small quiet" onClick=${onAll}>${t(n === items.length ? "tv.pick.none_all" : "tv.pick.all")}</button>
    </div>
    <div class="tv-pickbar-actions">
      <button type="button" class="chip tv-pick-drop" disabled=${!n || busy} onClick=${onDrop}>
        <${Icon} name=${ROWS[row].unfollow ? "bell" : "trash"} />${t(ROWS[row].unfollow ? "tv.pick.unfollow" : "tv.pick.drop")}
      </button>
      ${ROWS[row].arrange &&
      html`<button type="button" class="chip" disabled=${!n || busy} onClick=${onTop}><${Icon} name="up" />${t("tv.pick.top")}</button>
        ${people.map(
          (person) => html`<button type="button" class="chip" aria-pressed=${String(whose === person.id)} disabled=${!n || busy} onClick=${() => onGive(person.id)}>
            <${Avatar} id=${person.id} name=${person.name} />${t("tv.pick.give", { name: person.name })}
          </button>`,
        )}`}
      ${followable &&
      html`<button type="button" class="chip" disabled=${busy} onClick=${onFollow}><${Icon} name="bell" />${t("tv.pick.follow")}</button>`}
    </div>
  </div>`;
}

/** «Mi lista»: everyone's, or one person's (the choice is kept on this device). */
function WantedList({ onInfo, onFind, pickFor, action }) {
  const [whose, setWhose] = useState(() => readPref(WHOSE_KEY));
  const wanted = store.wanted || [];
  const people = [...new Map(wanted.filter((item) => item.by).map((item) => [item.by, item.by_name || item.by])).entries()];
  // A filter is worth showing when the list is not all one person's.
  const filter = people.length > 1 || (people.length === 1 && wanted.some((item) => !item.by));
  const chosen = filter && people.some(([id]) => id === whose) ? whose : null;
  const shown = chosen ? wanted.filter((item) => item.by === chosen) : wanted;
  const pick = (id) => {
    setWhose(id);
    writePref(WHOSE_KEY, id);
  };
  return html`<div class="group-title tv-group"><span>${t("tv.list")}</span>${wanted.length > 0 && html`<small>${shown.length}</small>`}${action}</div>
    ${filter &&
    html`<div class="chips tv-whose" role="group" aria-label=${t("tv.list.people")}>
      <button type="button" class="chip small" aria-pressed=${String(!chosen)} onClick=${() => pick(null)}><${Icon} name="users" />${t("tv.list.all")}</button>
      ${people.map(
        ([id, name]) => html`<button type="button" class="chip small" aria-pressed=${String(chosen === id)} onClick=${() => pick(id)}>
          <${Avatar} id=${id} name=${name} />${name}
        </button>`,
      )}
    </div>`}
    ${wanted.length > 0
      ? html`<div class="tv-continue big"><div class="tv-shows" role="list">
          ${shown.map((item) => html`<${WantedCard} key=${item.key} item=${item} onInfo=${onInfo} pick=${pickFor(item.key)} />`)}
        </div></div>`
      : html`<button type="button" class="tv-list-empty" onClick=${onFind}><${Icon} name="plus" /><span>${t("tv.list.empty")}</span></button>`}`;
}

/**
 * The «Biblioteca» tab: «Seguir viendo», «Mi lista», the series followed and the apps. A tap on a card
 * shows its ficha; holding one starts choosing in its row, and a bar then takes the chosen off their row,
 * gives them to somebody or puts them first («Mi lista»), or follows them.
 */
function Library({ appliance, now, here, launcher, onInfo, onResumed, onFind, onPickGames }) {
  const [picking, setPicking] = useState(null); // { row, keys }
  const [busy, setBusy] = useState(false);
  const mine = (store.watched || []).filter((item) => !item.tv || item.tv === appliance.id);
  const wanted = store.wanted || [];
  // The followed series not already on a card above: the others wear their dot there.
  const followed = (store.tracked || []).filter(
    (item) => !mine.some((show) => show.catalog === item.catalog) && !wanted.some((saved) => saved.catalog === item.catalog),
  );
  const rows = { watched: mine, wanted, tracked: followed };
  const items = picking ? rows[picking.row] : [];
  // A row emptied while choosing in it ends the choosing.
  useEffect(() => {
    if (picking && !items.length) setPicking(null);
  }, [picking, items.length]);
  useEffect(() => {
    if (!picking) return undefined;
    const onKey = (event) => event.key === "Escape" && setPicking(null);
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [!!picking]);
  const pickFor = (row) => (key) => {
    const on = picking?.row === row;
    const selected = on && picking.keys.includes(key);
    const toggle = () => setPicking((current) => (current?.row === row ? { row, keys: current.keys.includes(key) ? current.keys.filter((k) => k !== key) : [...current.keys, key] } : { row, keys: [key] }));
    return { on, selected, toggle, hold: toggle };
  };
  const chosen = () => items.filter((item) => picking.keys.includes(ROWS[picking.row].key(item)));
  // Each change goes to the server one title at a time; the page shows it at once and puts back
  // what the server refused.
  const each = async (work) => {
    setBusy(true);
    let failed = null;
    for (const item of chosen()) {
      try {
        await work(item);
      } catch (error) {
        failed = error;
      }
    }
    setBusy(false);
    if (failed) toast(failed.message);
  };
  const drop = async () => {
    const row = picking.row;
    const list = { watched: "watched", wanted: "wanted", tracked: "tracked" }[row];
    const gone = new Set(picking.keys);
    const before = store[list];
    store[list] = before.filter((item) => !gone.has(ROWS[row].key(item)));
    refresh();
    const n = gone.size;
    await each((item) => post(ROWS[row].drop(item), undefined, "DELETE"));
    setPicking(null);
    toast(t(row === "tracked" ? "tv.pick.unfollowed" : "tv.pick.dropped", { n }));
  };
  const give = (by) => each((item) => post(`api/tv/wanted/${encodeURIComponent(item.key)}`, { by }, "PATCH"));
  const top = async () => {
    // The last chosen ends up first: put them first in reverse, so they keep the order they had.
    const order = chosen().reverse();
    setBusy(true);
    try {
      for (const item of order) await post(`api/tv/wanted/${encodeURIComponent(item.key)}`, { top: true }, "PATCH");
    } catch (error) {
      toast(error.message);
    }
    setBusy(false);
  };
  const follow = () =>
    each((item) =>
      item.catalog && !trackedOf(item.catalog) ? post("api/tv/tracked", { catalog: item.catalog, title: item.title || item.name, app: item.app || null }) : null,
    ).then(() => toast(t("tv.pick.followed")));
  const all = () =>
    setPicking((current) => {
      const keys = rows[current.row].map(ROWS[current.row].key);
      return { row: current.row, keys: current.keys.length === keys.length ? [] : keys };
    });
  const choose = (row) =>
    picking?.row !== row &&
    html`<span class="tv-group-actions">
      <button type="button" class="chip small quiet" onClick=${() => setPicking({ row, keys: [] })}><${Icon} name="check" />${t("tv.pick.start")}</button>
    </span>`;
  const games = hasGames(now.pc) && !store.guest && html`<${GamesRows} pc=${now.pc} onPick=${onPickGames} onPlayed=${onResumed} />`;
  if (!now.hasBox) return html`<div class="tv-library">${games}</div>`;
  return html`<div class=${`tv-library${picking ? " picking" : ""}`}>
    ${mine.length > 0
      ? html`<div class="group-title tv-group"><span>${t("tv.continue")}</span>${choose("watched")}</div>
          <${ContinueRow} appliance=${appliance} now=${now} here=${here} big onInfo=${(item) => onInfo({ show: item })} onResumed=${onResumed} pickFor=${pickFor("watched")} />`
      : html`<p class="hint">${t("tv.library.empty")}</p>`}
    ${mine.length + wanted.length > 0 && !picking && html`<small class="hint tv-library-hint">${t("tv.library.hint")}</small>`}
    <${WantedList} onInfo=${(picked) => onInfo({ result: picked })} onFind=${onFind} pickFor=${pickFor("wanted")} action=${wanted.length > 0 && choose("wanted")} />
    ${games}
    ${followed.length > 0 &&
    html`<div class="group-title tv-group"><span>${t("tv.tracked")}</span>${choose("tracked")}</div>
      <div class="tv-continue big"><div class="tv-shows" role="list">
        ${followed.map(
          (item) => html`<${TrackedCard} key=${item.key} item=${item} onInfo=${(picked) => onInfo({ result: { ...picked, kind: "series" } })} pick=${pickFor("tracked")(item.key)} />`,
        )}
      </div></div>`}
    <div class="group-title"><span>${t(here ? "player.local" : "tv.watch")}</span></div>
    <${AppTiles} appliance=${appliance} here=${here} now=${now} launcher=${launcher} big />
    <${MoreApps} now=${now} launcher=${launcher} here=${here} />
    ${picking &&
    html`<${PickBar}
      row=${picking.row}
      items=${items}
      picked=${picking.keys}
      busy=${busy}
      onAll=${all}
      onDrop=${drop}
      onGive=${give}
      onTop=${top}
      onFollow=${follow}
      onClose=${() => setPicking(null)}
    />`}
  </div>`;
}

/**
 * Everything the TV and what is plugged into it can do, in the TV's sheet: what is on, and its tabs.
 * The tabs a TV has depend on what it has: the library and the search with an Apple TV, the esports
 * catalog when the server offers it and the remote always.
 */
export function TvControls({ appliance, energy }) {
  const now = tvNow(appliance);
  const pc = now.pc;
  const connected = now.on && now.onBox && !!appliance.roles.streamer_remote;
  // A party guest (guest.js) gets the remote alone.
  const panes = store.guest ? ["remote"] : [(now.hasBox || hasGames(pc)) && "library", hasEsports() && "esports", "remote", now.hasBox && "find"].filter(Boolean);
  // What was asked for from the room's block (a series' card), or the remote, which says what is on,
  // when something is on or the TV is off (it switches it on).
  const [info, setInfo] = useState(() => takeInfo(appliance.id));
  const [asked, setPane] = useState(() => takePane(appliance.id) || (info ? "library" : macGame(store.pc, pc) || !now.on || (connected && hasMedia(now.playing)) || (now.onPc && (pc.state?.page || pc.state?.steam?.game)) ? "remote" : null));
  const pane = panes.includes(asked) ? asked : !now.hasBox && !pc ? "remote" : panes[0];
  // Which way the last switch went, so the new tab slides in from that side.
  const [step, setStep] = useState(0);
  const go = (name) => {
    setStep(Math.sign(panes.indexOf(name) - panes.indexOf(pane)));
    setPane(name);
  };
  const [pickingGames, setPickingGames] = useState(false); // every Steam game of the PC, to choose from
  const toRemote = () => {
    setInfo(null);
    setPickingGames(false);
    go("remote");
  };
  const launcher = useLauncher(appliance, toRemote);
  const [where, chooseWhere] = useWatchTarget();
  // The library's apps open on the TV or here: the Mac is for what Esports and the channels open.
  const libraryWhere = where === "mac" ? "tv" : where;
  const here = libraryWhere === "here";
  const libraryLauncher = here ? [null, (app) => {
    const url = localLink(app);
    if (url) window.open(url, "_blank", "noopener,noreferrer");
  }] : launcher;
  const finder = useFinder(appliance);
  const [gameQuery, setGameQuery] = useState("");
  const show = (name, query = "") => {
    setGameQuery(query);
    setInfo(null);
    setPickingGames(false);
    go(name);
  };
  const card = info && html`<${ShowInfo} here=${here} key=${info.result?.key || info.show?.id || info.name} appliance=${appliance} target=${info} canSearch=${hasSearchApp(now.box.source_list)} onBack=${() => setInfo(null)} onStarted=${toRemote} />`;
  // Each tab's live line and its dot: new episodes, matches on, what the remote drives.
  const fresh = (store.tracked || []).filter((item) => item.fresh).length;
  const live = panes.includes("esports") ? matchesNow().length : 0;
  const halfway = (store.watched || []).filter((item) => !item.tv || item.tv === appliance.id).length;
  const listed = (store.wanted || []).length;
  const onMac = !store.guest && macGame(store.pc, pc);
  const playingGame = now.onPc && gameName(pc);
  const games = (pc?.games || []).length;
  const hints = {
    library: onMac
      ? t("mac.tab", { name: onMac.name })
      : playingGame
      ? t("pc.gaming", { name: playingGame })
      : fresh
        ? t(fresh === 1 ? "tv.tab.fresh_one" : "tv.tab.fresh", { n: fresh })
        : halfway
          ? t("tv.tab.halfway", { n: halfway })
          : listed
            ? t("tv.tab.listed", { n: listed })
            : games
              ? t("tv.tab.games", { n: games })
              : "",
    esports: panes.includes("esports") ? esportsHint(live) : "",
    remote: onMac ? t("mac.tab", { name: onMac.name }) : remoteHint(now),
    find: t(store.assistant?.enabled ? "tv.tab.find_ai" : "tv.tab.find"),
  };
  const badges = {
    library: fresh > 0 && { tone: "ok", label: t(fresh === 1 ? "tv.tab.fresh_one" : "tv.tab.fresh", { n: fresh }) },
    esports: live > 0 && { tone: "live", label: t("blocks.live") },
  };
  const slide = step > 0 ? " from-right" : step < 0 ? " from-left" : "";
  return html`${panes.length > 1 && html`<${TvTabs} panes=${panes} pane=${pane} hints=${hints} badges=${badges} onPick=${(name) => show(name)} />`}
    ${pane === "library" &&
    html`<section class=${`tv-pane${slide}`} role="tabpanel">
      ${now.hasBox && !pickingGames && html`<${WhereToWatch} where=${libraryWhere} onChange=${chooseWhere} />`}
      ${card ||
      (pickingGames && pc
        ? html`<${GamesPicker} pc=${pc} onBack=${() => setPickingGames(false)} />`
        : html`<${Library} appliance=${appliance} now=${now} here=${here} launcher=${libraryLauncher} onInfo=${setInfo} onResumed=${toRemote} onFind=${() => show("find")} onPickGames=${() => setPickingGames(true)} />`)}
    </section>`}
    ${pane === "esports" && html`<section class=${`tv-pane${slide}`} role="tabpanel"><${EsportsPane} where=${where} chooseWhere=${chooseWhere} initialQuery=${gameQuery} pc=${pc} onOpened=${toRemote} /></section>`}
    ${pane === "find" &&
    html`<section class=${`tv-pane${slide}`} role="tabpanel">${card && html`<${WhereToWatch} where=${libraryWhere} onChange=${chooseWhere} />`}${card || html`<${Finder} finder=${finder} onEsports=${hasEsports() && ((query) => show("esports", query))} onPick=${(result) => setInfo({ result })} />`}</section>`}
    ${pane === "remote" &&
    html`<section class=${`tv-pane tv-remote-pane${slide}`} role="tabpanel">
      <${RemotePane} appliance=${appliance} now=${now} launcher=${launcher} energy=${energy} />
    </section>`}`;
}

/** The line a TV's chip and row show: what is on. */
export function tvSummary(appliance) {
  return headline(appliance, tvNow(appliance));
}
