// Life's glances: what is going on in the house right now, one strip each, and only while it is worth
// a look. The robot while it cleans or needs somebody, the TV while it is on, the series with a new
// episode, and the shopping list. Each leads to its place in Casa (or Compra), where all of it is.

import { html } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store } from "../store.js";
import "../strings-casa.js";
import { freshShows, openTv, tvsOf } from "./casa.js";
import { RobotStrip, robotNow } from "./robot.js";
import { ShoppingGlance } from "./shopping.js";
import { tvNow, tvSummary } from "./tv.js";
import { appLabel } from "./tv-brands.js";

/** The cover of what plays: the app's own picture, else the series' poster (as tv.js draws it). */
const artOf = (playing) => (playing?.picture ? `api/tv/art/${playing.entity}?v=${encodeURIComponent(playing.picture)}` : playing?.poster || null);

function Strip({ tone, icon, art, title, sub, label, onClick }) {
  return html`<button type="button" class=${`now-strip ${tone}`} aria-label=${label} title=${label} onClick=${onClick}>
    <span class="now-strip-icon">${art ? html`<img src=${art} alt="" loading="lazy" />` : html`<${Icon} name=${icon} />`}</span>
    <span class="now-strip-text"><b>${title}</b><small>${sub}</small></span>
    <${Icon} name="chevron" />
  </button>`;
}

/** "Netflix · T2 · E5", and whether it is paused. */
const playingLine = (playing) =>
  [
    appLabel(playing.app),
    playing.season != null ? t("tv.season", { n: playing.season }) : null,
    playing.episode != null ? t("tv.episode", { n: playing.episode }) : null,
    playing.state === "paused" ? t("tv.paused") : null,
  ]
    .filter(Boolean)
    .join(" · ");

function TvGlance({ tv }) {
  const now = tvNow(tv);
  const playing = now.onBox && now.playing && (now.playing.series || now.playing.title) ? now.playing : null;
  return html`<${Strip}
    tone=${playing?.state === "playing" ? "tv live" : "tv"}
    icon="tv"
    art=${playing && artOf(playing)}
    title=${playing ? playing.series || playing.title : tv.name}
    sub=${playing ? playingLine(playing) : tvSummary(tv)}
    label=${t("life.tv.open")}
    onClick=${() => openTv(tv.id)}
  />`;
}

function FreshGlance({ shows }) {
  const first = shows[0];
  const name = first.name || first.title || first.series;
  return html`<${Strip}
    tone="fresh"
    icon="sparkles"
    art=${first.poster || first.art || null}
    title=${shows.length === 1 ? t("life.fresh.one", { name }) : t("life.fresh.many", { n: shows.length })}
    sub=${shows.length === 1 ? t("life.fresh.sub") : shows.map((show) => show.name || show.title || show.series).join(", ")}
    label=${t("life.tv.open")}
    onClick=${() => {
      const tv = tvsOf().find((item) => !first.tv || item.id === first.tv);
      if (tv) openTv(tv.id);
      else location.hash = "#/casa/tv";
    }}
  />`;
}

export function NowGlances() {
  const robots = (store.vacuums || []).filter((robot) => {
    const now = robotNow(robot);
    return now.busy || now.phase === "error" || (store.robotKeeper[robot.id]?.notices?.length || 0) > 0;
  });
  const tvs = tvsOf().filter((tv) => tvNow(tv).on);
  const fresh = tvsOf().length ? freshShows() : [];
  // The list keeps a row of its own, wide enough for its emojis; the others share theirs.
  return html`<div class="life-glances">
    ${(robots.length > 0 || tvs.length > 0 || fresh.length > 0) &&
    html`<div class="life-now">
      ${robots.map((robot) => html`<${RobotStrip} key=${robot.id} robot=${robot} />`)}
      ${tvs.map((tv) => html`<${TvGlance} key=${tv.id} tv=${tv} />`)}
      ${fresh.length > 0 && html`<${FreshGlance} shows=${fresh} />`}
    </div>`}
    <${ShoppingGlance} />
  </div>`;
}
