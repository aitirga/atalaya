// The bertsolari championship in the tournament explorer (views/esports-tournaments.js; the server's bertso.py).
//
// It is not a videogame, so it has no matches of two sides: the championship's phases (qualifiers,
// semifinals in two rounds, the final) as steps, the final with where to watch it live, and each semifinal
// as a session with its versions (the whole session from bertsoa.eus, EITB's programme, Tartalo's best of).
// A session's chapters are its phases: each exercise with its singers (and its topic when the AI found it),
// and inside, when the AI listened to it, each verse to jump to. Phases detected by the AI say so, quietly.
//
// Without spoilers: no points, no winners, no finalists, none of the YouTube versions' own titles, and
// no phase that tells a result (the scoring); a head-to-head shows that it is there but not who sings it.

import { html } from "../../vendor/preact-htm.js";
import { exercises, phasesShown, singersLine, spans, verseMarks } from "../bertso.js";
import { LiveMark, dayLabel, localDay } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang } from "../store.js";
import "../strings-bertso.js";

const clock = (seconds) => {
  const s = Math.max(0, Math.round(seconds || 0));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
};

const longDay = (iso) => new Date(localDay(iso)).toLocaleDateString(effectiveLang(), { weekday: "long", day: "numeric", month: "long" });

/** The championship's phases as steps, the one on now lit; then the final, with where to watch it live. */
export function BertsoChampionship({ bertso, hidden, now, opening, onOpen }) {
  const final = bertso.final;
  return html`<section class="bz-champ">
    <ol class="bz-steps">
      ${bertso.phases.map(
        (phase) => html`<li key=${phase.key} class=${`bz-step ${phase.status}`}>
          <span class="bz-dot" aria-hidden="true">${phase.status === "over" ? html`<${Icon} name="check" />` : null}</span>
          <b>${phase.name}</b>
          <small>${phase.eu}${phase.sessions > 1 ? ` · ${t("bertso.sessions", { n: phase.sessions })}` : ""}</small>
        </li>`,
      )}
    </ol>
    <article class=${`bz-final ${final.status}`}>
      <span class="bz-final-art" aria-hidden="true"><${Icon} name="trophy" /></span>
      <div class="bz-final-text">
        <span class="bz-final-tags">
          ${final.status === "live" ? html`<${LiveMark} label=${t("bertso.final.live")} />` : html`<small>${dayLabel(localDay(final.date), now)}</small>`}
        </span>
        <b>${t("bertso.final")}</b>
        <small>${[longDay(final.date), final.time, final.venue].filter(Boolean).join(" · ")}</small>
        <small class="bz-champion"><${Icon} name="star" />${t("bertso.champion", { name: final.champion })}</small>
      </div>
      <div class="bz-final-watch">
        <span class="tag"><${Icon} name="tv" />${final.tv}</span>
        ${final.watch.map((place) =>
          /youtube\.com/.test(place.url)
            ? html`<button type="button" key=${place.url} class=${`chip small${opening === place.url ? " busy" : ""}`} disabled=${!!opening} onClick=${() => onOpen(place.url)}
                title=${place.note ? t("bertso.final.probable") : ""}><${Icon} name="play" />${place.name}${place.note ? " ?" : ""}</button>`
            : html`<a key=${place.url} class="chip small" href=${place.url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${place.name}</a>`,
        )}
      </div>
      ${hidden
        ? html`<small class="hint bz-covered"><${Icon} name="eyeoff" />${t("bertso.finalists.hidden")}</small>`
        : html`<div class="bz-finalists" role="list" aria-label=${t("bertso.finalists")}>
            ${final.finalists.map((name) => html`<span role="listitem" key=${name} class="bz-singer">${name}</span>`)}
          </div>`}
    </article>
  </section>`;
}

/** Rows of points (the standings' shape: rank, team, record), only with spoilers on. */
export function Points({ title, rows, note = null, mark = 0 }) {
  return html`<div class="bz-points">
    ${title && html`<b>${title}</b>`}
    <ol>
      ${rows.map(
        (row) => html`<li key=${row.team} class=${mark && row.rank <= mark ? "through" : ""}>
          <span class="bz-rank">${row.rank}</span><span class="bz-name">${row.team}</span><span class="bz-score">${row.record}</span>
        </li>`,
      )}
    </ol>
    ${note && html`<small class="hint">${note}</small>`}
  </div>`;
}

/** The championship's standings (who went to the final), only with spoilers on. */
export function BertsoStandings({ bertso, hidden }) {
  if (hidden || !bertso.standings?.length) return null;
  return html`<div class="group-title"><span>${t("bertso.standings")}</span></div>
    ${bertso.standings.map((table) => html`<${Points} key=${table.id} title=${table.title} rows=${table.rows} note=${table.note} mark=${7} />`)}`;
}

/** The session as one bar: each phase a stretch tinted by its kind, the playing moment marked. */
function SessionBar({ phases, total, at = null }) {
  const placed = spans(phases, total);
  return html`<div class="bz-bar" aria-hidden="true">
    ${phases.map((phase, index) => html`<i key=${phase.start} class=${`bz-kind-${phase.kind}`} style=${`left:${placed[index].left * 100}%;width:${placed[index].width * 100}%`}></i>`)}
    ${at !== null && total > 0 && html`<span class="bz-now" style=${`left:${Math.min(100, (at / total) * 100)}%`}></span>`}
  </div>`;
}

/**
 * A session's phases to jump along: grouped by exercise (each pair, each singer alone, a row), each with its
 * singers, its topic and meter when known, and its verses as small marks. `onJump(at)` plays from there.
 */
export function PhaseList({ session, hidden, busy = false, onJump }) {
  const shown = phasesShown(session.phases, hidden);
  if (!shown.length) return null;
  const total = session.seconds || shown.at(-1).end || 0;
  return html`<div class="bz-phases">
    <div class="bz-phases-head">
      <${SessionBar} phases=${shown} total=${total} />
      ${session.ai && html`<small class="bz-ai" title=${session.method || ""}><${Icon} name="sparkles" />${t("bertso.ai")}</small>`}
    </div>
    <ol class="bz-exercises">
      ${exercises(shown).map(
        (group) => html`<li key=${group.key} class=${`bz-exercise bz-kind-${group.kind}`}>
          <span class="bz-exercise-head">
            <i class="bz-swatch" aria-hidden="true"></i>
            <b>${group.label}</b>
            ${group.meter && html`<small>${group.meter}</small>`}
          </span>
          <ul>
            ${group.phases.map((phase) => {
              const covered = hidden && phase.spoiler;
              const verses = verseMarks(phase);
              return html`<li key=${phase.start} class="bz-phase">
                <button type="button" class="bz-phase-go" disabled=${busy} onClick=${() => onJump(phase.start)} aria-label=${t("bertso.jump", { at: clock(phase.start) })}>
                  <span class="bz-at">${clock(phase.start)}</span>
                  <span class="bz-phase-text">
                    <b>${covered ? t("bertso.covered") : singersLine(phase.singers) || phase.label || group.label}</b>
                    ${(phase.topic || phase.topic_eu) && !covered && html`<small>${phase.topic || phase.topic_eu}</small>`}
                  </span>
                  <${Icon} name="play" />
                </button>
                ${verses.length > 1 && // one verse alone (a greeting) is the phase itself
                !covered &&
                html`<span class="bz-verses" role="group" aria-label=${t("bertso.verses")}>
                  ${verses.map(
                    (verse) => html`<button type="button" key=${verse.at} class="bz-verse" disabled=${busy} onClick=${() => onJump(verse.at)}
                      title=${[t("bertso.verse", { n: verse.n }), verse.singer, clock(verse.at)].filter(Boolean).join(" · ")}>
                      ${t("bertso.verse", { n: verse.n })}${verse.singer && html`<small>${singersLine([verse.singer], 1)}</small>`}
                    </button>`,
                  )}
                </span>`}
              </li>`;
            })}
          </ul>
        </li>`,
      )}
    </ol>
  </div>`;
}
