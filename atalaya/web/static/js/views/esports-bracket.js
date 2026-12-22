// The draw of a championship with nobody's name on it, to put oneself at a place without learning who got there
// (the layout is in ../esports-bracket.js; the page around it in esports-explorer.js).
//
// Each stage in order: a tree when it is known which match leads to which, else its rounds in rows. A match says
// only which one it is and when, and how it stands for the house. Tapping it opens it under its stage: watch from
// there, go to its day, or ask who plays. The names of all of them come only with their switch, never kept.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { hourLabel, localDay } from "../blocks.js";
import { drawOf, inHalf, matchPlace } from "../esports-bracket.js";
import { stageName, sureGames } from "../esports-timeline.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang } from "../store.js";
import { episodeState } from "./episode.js";
import { LangTag, Sides, languageName, matchOptions } from "./esports-tournaments.js";
import "../strings-esports.js";

const WIDE = 146; // a match of the tree
const HIGH = 52;
const ACROSS = 26; // between columns, where the lines go
const DOWN = 10;
const HEAD = 26; // «Cuadro superior», «Cuadro inferior»

const said = (name) => stageName(name, effectiveLang());
// One match is «Semifinal»; «Semifinales», as the pages call a day, is all of them.
// And «Partido de eliminación» does not fit in its box: «Eliminación» says as much there.
const nameOf = (round) => (/^semi-?final$/i.test(round) ? "Semifinal" : said(round).replace(/^Partido (?:de )?(\p{Ll})/u, (_, letter) => letter.toUpperCase()));
const shortDay = (date) => new Date(localDay(date)).toLocaleDateString(effectiveLang(), { weekday: "short", day: "numeric", month: "short" }).replaceAll(".", "");
const longDay = (date) => new Date(localDay(date)).toLocaleDateString(effectiveLang(), { weekday: "long", day: "numeric", month: "long" });

/** One match: what it is and when; who plays it only with the names on. */
function Spot({ match, label, small, place, playable, picked, names, tile, style, onPick }) {
  const state = place ? t(`esports.tl.${place}`) : null;
  return html`<button type="button" class=${`${tile ? "br-tile" : "br-node"}${place ? ` ${place}` : ""}${playable ? "" : " quiet"}${picked ? " on" : ""}${names ? " named" : ""}`} style=${style}
      aria-pressed=${String(picked)} aria-label=${[label, small, names ? `${match.a} vs ${match.b}` : null, state].filter(Boolean).join(" · ")} onClick=${() => onPick(match, label)}>
    ${names ? html`<b>${match.a} <i>vs</i> ${match.b}</b><small>${label}</small>` : html`<b>${label}</b><small>${small}</small>`}
    ${place === "seen" ? html`<span class="br-mark"><${Icon} name="check" /></span>` : place === "half" ? html`<span class="br-mark"><i class="tl-half"></i></span>` : null}
  </button>`;
}

function Tree({ tree, spot }) {
  const { nodes, edges, columns, rows, split } = tree;
  const top = split === null ? 0 : HEAD;
  const left = (x) => x * (WIDE + ACROSS);
  const down = (y) => top + y * (HIGH + DOWN) + (split !== null && y >= split ? HEAD + DOWN : 0);
  const width = left(columns - 1) + WIDE;
  const height = down(rows - 1) + HIGH;
  const at = new Map(nodes.map((node) => [node.match.id, node]));
  return html`<div class="br-scroll"><div class="br-tree" style=${{ width: `${width}px`, height: `${height}px` }}>
    <svg class="br-lines" width=${width} height=${height} aria-hidden="true">
      ${edges.map(({ from, to }) => {
        const [one, other] = [at.get(from), at.get(to)];
        const [x1, y1, x2, y2] = [left(one.x) + WIDE, down(one.y) + HIGH / 2, left(other.x), down(other.y) + HIGH / 2];
        const middle = x2 - ACROSS / 2;
        return html`<path key=${`${from}-${to}`} d=${`M${x1} ${y1}H${middle}V${y2}H${x2}`} />`;
      })}
    </svg>
    ${split !== null && html`<span class="br-half" style=${{ top: 0 }}>${t("esports.br.upper")}</span>
      <span class="br-half" style=${{ top: `${down(split) - HEAD}px` }}>${t("esports.br.lower")}</span>`}
    ${nodes.map((node, n) => spot(node.match, node.match.round ? nameOf(split === null ? node.match.round : inHalf(node.match.round)) : t("esports.br.match", { n: n + 1 }), {
      style: { left: `${left(node.x)}px`, top: `${down(node.y)}px`, width: `${WIDE}px`, height: `${HIGH}px` },
    }))}
  </div></div>`;
}

/** The match tapped: from where to watch it, its day, and who plays only when asked. */
function Picked({ picked, options, games, covered, hidden, opening, onReveal, onGo, onDay, onClose }) {
  const { match, title } = picked;
  const box = useRef(null);
  useEffect(() => { box.current?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }, [match.id]);
  const first = options[0];
  const others = options.slice(1).filter((option, index, all) => option.language !== first?.language && all.findIndex((one) => one.language === option.language) === index);
  const busy = !!opening;
  return html`<section class="br-pick" ref=${box} aria-label=${title}>
    <header>
      <span><b>${title}</b><small>${[match.date && longDay(match.date), match.start && hourLabel(match.start * 1000), match.format].filter(Boolean).join(" · ")}</small></span>
      <button type="button" class="round" onClick=${onClose} aria-label=${t("esports.br.close")} title=${t("esports.br.close")}><${Icon} name="x" /></button>
    </header>
    <${Sides} a=${match.a_name || match.a} b=${match.b_name || match.b} covered=${covered} onReveal=${onReveal} score=${hidden ? null : match.score} winner=${hidden ? null : match.winner} />
    ${first
      ? html`<div class="tl-actions">
          <button type="button" class=${`btn tn-watch${opening === first.url ? " busy" : ""}`} disabled=${busy} onClick=${() => onGo(first)}>
            <${Icon} name="play" /><span><b>${t(first.kind === "session" ? "esports.br.from" : "esports.br.vod")}</b><small>${[languageName(first.language), first.label].filter(Boolean).join(" · ")}</small></span>
          </button>
          ${others.map((option) => html`<button type="button" key=${option.url} class="btn br-other" disabled=${busy} onClick=${() => onGo(option)} aria-label=${t("esports.tn.other_casters", { lang: languageName(option.language) })} title=${t("esports.tn.other_casters", { lang: languageName(option.language) })}><${LangTag} code=${option.language} /></button>`)}
        </div>`
      : html`<small class="hint">${t(match.status === "soon" ? "esports.tl.soon" : "esports.br.none")}</small>`}
    ${games.length > 1 && html`<div class="tl-games" role="group" aria-label=${t("esports.tl.games")}>
      ${games.map((at, n) => html`<button type="button" key=${at} disabled=${busy} onClick=${() => onGo({ ...first, at })} aria-label=${t("esports.tl.game.jump", { n: n + 1 })}>${t("esports.tl.game", { n: n + 1 })}</button>`)}
    </div>`}
    ${match.date && html`<button type="button" class="chip small" onClick=${() => onDay(match.date)}><${Icon} name="film" />${t("esports.br.day")}</button>`}
  </section>`;
}

/** `onOpen(url)`, `onSeek(url, at)`: what puts a video on; `onDay(date)`: to the timeline, at that day. */
export function Bracket({ matches, sessions, lang, hidden, opening, onOpen, onSeek, onDay }) {
  const [names, setNames] = useState(false);
  const [shown, setShown] = useState(() => new Set());
  const [picked, setPicked] = useState(null); // { match, title }
  const stages = drawOf(matches);
  const pick = (stage) => (match, label) => setPicked((now) => (now?.match.id === match.id ? null : { match, title: stage && !label.includes(said(stage)) ? `${said(stage)} · ${label}` : label }));
  const go = (option) => (option.at ? onSeek(option.url, option.at) : onOpen(option.url));
  const spotOf = (stage, tile) => (match, label, more) => html`<${Spot} key=${match.id} match=${match} label=${label} small=${match.date ? shortDay(match.date) : ""} tile=${tile} names=${names}
    place=${matchPlace(match, sessions, episodeState)} playable=${match.in.length + match.vods.length > 0} picked=${picked?.match.id === match.id} onPick=${pick(stage)} ...${more} />`;
  const card = (own) => {
    const match = picked && own.find((one) => one.id === picked.match.id);
    if (!match) return null;
    const options = matchOptions(match, sessions, lang);
    const chapter = sessions.find((session) => session.id === options[0]?.session)?.chapters.find((one) => one.match === match.id);
    const games = (chapter?.games || []).slice(0, hidden ? sureGames(match.format) : undefined);
    return html`<${Picked} picked=${{ ...picked, match }} options=${options} games=${games} hidden=${hidden} covered=${!names && !shown.has(match.id)} opening=${opening}
      onReveal=${() => setShown((all) => new Set(all).add(match.id))} onGo=${go} onDay=${onDay} onClose=${() => setPicked(null)} />`;
  };
  const root = useRef(null);
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const toStage = (n) => root.current?.querySelectorAll(".br-stage")[n]?.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
  return html`<div class="br" ref=${root}>
    <div class="br-top">
      <small class="hint">${t(names ? "esports.br.hint.names" : "esports.br.hint")}</small>
      <button type="button" class="chip small" aria-pressed=${String(names)} onClick=${() => setNames(!names)}><${Icon} name=${names ? "eyeoff" : "eye"} />${t(names ? "esports.br.names.hide" : "esports.br.names.show")}</button>
    </div>
    ${stages.length > 1 && html`<div class="br-stages" role="group" aria-label=${t("esports.br.stages")}>
      ${stages.map(({ stage }, n) => stage && html`<button type="button" key=${stage} class="chip small" onClick=${() => toStage(n)}>${said(stage)}</button>`)}
    </div>`}
    ${stages.map(({ stage, tree, rounds }) => html`<section class="br-stage" key=${stage || ""}>
      ${stage && html`<h4>${said(stage)}</h4>`}
      ${tree
        ? html`<${Tree} tree=${tree} spot=${spotOf(stage, false)} />${card(tree.nodes.map((node) => node.match))}`
        : rounds.map(({ round, dates, matches: own }) => {
            const spot = spotOf([round && said(round)].filter(Boolean).join("") || stage, true);
            return html`<div class="br-round" key=${round || dates[0]}>
              <span class="br-when"><b>${round ? said(round) : dates[0] ? shortDay(dates[0]) : ""}</b>${round && dates.length > 0 && html`<small>${dates.length > 1 ? `${shortDay(dates[0])} – ${shortDay(dates.at(-1))}` : shortDay(dates[0])}</small>`}</span>
              <div class="br-tiles">${own.map((match, n) => spot(match, t("esports.br.match", { n: n + 1 }), { small: dates.length > 1 && match.date ? shortDay(match.date) : match.start ? hourLabel(match.start * 1000) : "" }))}</div>
              ${card(own)}
            </div>`;
          })}
    </section>`)}
  </div>`;
}
