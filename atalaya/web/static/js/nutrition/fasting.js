import { html, useState, useEffect, useRef } from "../../vendor/preact-htm.js";
import { Pills } from "../pills.js";
import { toast } from "../store.js";
import { ico, dateLabel, Remove } from "./common.js";
import { dayIndex, shift } from "./model.js";
import { HOUR, at, clock, dayOf, duration, finished, problem, propose, running, since } from "./fast-model.js";

const QUARTER = 15 * 60000;
const weekday = (day, style = "short") => new Date(day + "T12:00").toLocaleDateString("es-ES", { weekday: style });
const span = (r) => clock(r.start) + " → " + (r.end ? clock(r.end) : "ahora");
const hours = (ms) => (ms / HOUR).toLocaleString("es-ES", { maximumFractionDigits: 1 });

function useNow() {
  const [now, set] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => set(Date.now()), 10000);
    return () => clearInterval(id);
  }, []);
  return now;
}

/** The card of the diary: the fast going on today, or the one that ended on the day being looked at. */
export function Fasting({ entries, show, cfg, save, busy, day, data }) {
  const now = useNow();
  const today = day === data.today;
  const active = today && running(entries);
  const done = finished(entries);
  const own = done[day]?.at(-1);
  const goal = cfg.fastHours;
  const last = today && !own ? Object.keys(done).filter((d) => d < day).sort().at(-1) : null;
  const shown = active || own || (last && done[last].at(-1));
  const length = shown ? (shown.end || now) - shown.start : 0;
  const open = (row) => show("fast", "Ayuno", row);
  return html`<div class="nu-card nu-fasting nu-half">
    <div class="nu-line nu-space"><div class="nu-kicker">${ico("moon")} Ayuno</div>
      <button class="nu-mini" aria-label="Apuntar un ayuno" onClick=${() => open({ day })}>${ico("plus")}</button></div>
    <div class="nu-fasttime">${shown ? duration(length) : "—"}</div>
    <small>${active ? "Desde las " + clock(active.start) + (dayOf(active.start) === day ? "" : " del " + dateLabel(dayOf(active.start)))
      : own ? span(own)
      : last ? "El último, " + dateLabel(last)
      : today ? "Sin ayuno en marcha" : "Sin ayuno apuntado"}${goal ? " · meta " + goal + "\u00a0h" : ""}</small>
    ${goal && html`<progress aria-label="Horas de ayuno" value=${active || own ? Math.min(goal, length / HOUR) : 0} max=${goal}/>`}
    ${today
      ? html`<button disabled=${busy} class="nu-btn" onClick=${() => save(active ? { ...active, end: Date.now() } : { kind: "fast", start: Date.now() })}>
          ${ico(active ? "stop" : "play")}${active ? "Terminar" : "Empezar"}</button>
        <div class="nu-fast-links">
          <button class="nu-link" onClick=${() => open(active || { day, running: true })}>${active ? "Cambiar horas" : "Empecé antes"}</button>
          <button class="nu-link" onClick=${() => open({ day: shift(day, -1) })}>Días pasados</button>
        </div>`
      : html`<button class="nu-btn" onClick=${() => open(own || { day })}>${ico(own ? "pen" : "plus")}${own ? "Editar" : "Apuntar"}</button>`}
  </div>`;
}

/** Seven days with the hours fasted, by the day each fast ended. One tap opens that day. */
function Week({ done, day, today, goal, pick }) {
  const [end, setEnd] = useState(() => shift(today, -7 * Math.floor((dayIndex(today) - dayIndex(day)) / 7)));
  const days = Array.from({ length: 7 }, (_, i) => shift(end, i - 6));
  const total = (d) => (done[d] || []).reduce((sum, r) => sum + r.end - r.start, 0);
  const max = Math.max((goal || 16) * HOUR, ...days.map(total));
  const move = (to) => setEnd(to > today ? today : to);
  return html`<div class="nu-fast-week">
    <div class="nu-calendar">
      <button type="button" class="nu-icon" aria-label="Semana anterior" onClick=${() => move(shift(end, -7))}>${ico("back")}</button>
      <label>${ico("calendar")}${dateLabel(days[0])} – ${end === today ? "hoy" : dateLabel(end)}
        <input type="date" aria-label="Ir a una fecha" value=${day} max=${today} min="2000-01-01" onChange=${(e) => {
          const value = e.target.value;
          if (!value || !e.target.validity.valid || !pick(value)) return;
          move(shift(today, -7 * Math.floor((dayIndex(today) - dayIndex(value)) / 7)));
        }}/></label>
      <button type="button" class="nu-icon" aria-label="Semana siguiente" disabled=${end >= today} onClick=${() => move(shift(end, 7))}>${ico("chevron")}</button>
    </div>
    <div class="nu-week" role="group" aria-label="Día en que terminó el ayuno">${days.map((d) => {
      const ms = total(d);
      return html`<button type="button" key=${d} aria-pressed=${d === day} onClick=${() => pick(d)}
        aria-label=${weekday(d, "long") + " " + dateLabel(d) + " · " + (ms ? duration(ms) : "sin ayuno")}>
        <b>${ms ? hours(ms) + " h" : "+"}</b><span><i style=${{ height: (100 * ms) / max + "%" }}/></span>
        <small>${d === today ? "Hoy" : weekday(d)}<br/>${Number(d.slice(8))}</small></button>`;
    })}</div>
  </div>`;
}

/** One end of the fast: its day in pills, its time, and a quarter of an hour either way. */
function Moment({ icon, title, value, day, days, onChange }) {
  const time = Number.isFinite(value) ? clock(value) : "";
  return html`<div class="nu-moment">
    <div class="nu-moment-head"><span class="nu-badge">${ico(icon)}</span><strong>${title}</strong></div>
    ${days && html`<${Pills} className="nu-moment-days" label=${"Día · " + title} value=${day} options=${days} onChange=${(d) => onChange(at(d, time || "00:00"))}/>`}
    <div class="nu-moment-time">
      <button type="button" class="nu-btn" aria-label=${title + ", 15 minutos antes"} onClick=${() => onChange(value - QUARTER)}>${ico("minus")}15 min</button>
      <input type="time" aria-label=${"Hora · " + title} value=${time} onChange=${(e) => e.target.value && onChange(at(day, e.target.value))}/>
      <button type="button" class="nu-btn" aria-label=${title + ", 15 minutos después"} onClick=${() => onChange(value + QUARTER)}>${ico("plus")}15 min</button>
    </div>
  </div>`;
}

const past = (list) => list.map(([value, label]) => ({ value, label, hint: weekday(value) + " " + Number(value.slice(8)) }));

/**
 * Write a fast down, today's or any from the past. The days are a way around: each one opens its fast
 * or proposes the usual hours, and saving leaves the editor open to go on with another day.
 */
export function Fast({ row, entries, data, cfg, api, task, busy, save, setData, editor }) {
  const now = useNow(), today = data.today;
  const done = finished(entries), active = running(entries);
  const fresh = (day) => ({ id: undefined, ...propose(entries, day, Date.now()) });
  const edit = (r) => ({ id: r.id, start: r.start, end: r.end ?? null });
  const begin = () => (active ? edit(active) : { id: undefined, start: since(entries, Date.now()), end: null });
  const [draft, setDraft] = useState(() =>
    row.id ? edit(row) : row.running ? begin() : done[row.day] ? edit(done[row.day].at(-1)) : fresh(row.day || today));
  const [day, setDay] = useState(draft.end ? dayOf(draft.end) : today); // the day it ended, while the hours are moved
  const [touched, touch] = useState(false);
  const { id, start, end } = draft;
  const open = end === null;
  const wrong = problem(entries, draft, now);
  const goal = cfg.fastHours;
  const length = (end ?? now) - start;
  const leave = () => !touched || confirm("¿Dejar los cambios de este ayuno sin guardar?");
  const guard = useRef(leave);
  guard.current = leave;
  useEffect(() => {
    editor.current = () => guard.current();
    return () => { editor.current = null; };
  }, []);
  const load = (next, on) => {
    setDraft(next);
    setDay(on);
    touch(false);
  };
  const ending = !open && active?.id === id && !!id; // it was still going on: only its end is being said
  const pick = (d) => {
    if (ending) {
      change({ end: Math.min(at(d, clock(end)), Math.floor(Date.now() / 60000) * 60000) });
      return true;
    }
    if (d === day && !open) return true;
    if (!leave()) return false;
    load(done[d] ? edit(done[d].at(-1)) : fresh(d), d);
    return true;
  };
  const change = (part) => {
    setDraft({ ...draft, ...part });
    touch(true);
    if (Number.isFinite(part.end)) setDay(dayOf(part.end));
  };
  const mode = (value) => {
    if (value === "open") {
      if (leave()) load(begin(), today);
    } else if (id) {
      // The one going on had already ended: only its end is missing.
      const stop = Math.floor(Date.now() / 60000) * 60000;
      setDraft({ ...draft, end: stop });
      setDay(dayOf(stop));
      touch(true);
    } else if (leave()) load(done[today] ? edit(done[today].at(-1)) : fresh(today), today);
  };
  const store = () =>
    task(
      () => api("save", { row: { kind: "fast", ...(id && { id }), start, end } }),
      (d) => {
        setData(d);
        const saved = d.entries.find((r) => r.kind === "fast" && (id ? r.id === id : r.start === start));
        if (saved) load(edit(saved), saved.end ? dayOf(saved.end) : today);
        toast(open ? "Ayuno en marcha" : "Ayuno guardado · " + duration(end - start));
      },
    );
  const startDay = Number.isFinite(start) ? dayOf(start) : day;
  const last = open ? today : day;
  const names = open ? ["Hoy", "Ayer", "Anteayer"] : ["Mismo día", "Día antes", "2 días antes"];
  const choices = names.map((label, i) => [shift(last, -i), label]);
  if (!choices.some(([d]) => d === startDay)) choices.push([startDay, dateLabel(startDay)]);
  const list = done[day] || [];
  return html`<div class="nu-stack nu-fast">
    <${Pills} className="nu-fast-mode" label="Tipo de ayuno" value=${open ? "open" : "done"} onChange=${mode}
      options=${[{ value: "done", label: "Ya terminado", icon: "check" }, { value: "open", label: "En marcha", icon: "play" }]}/>
    ${!open && html`<${Week} done=${done} day=${day} today=${today} goal=${goal} pick=${pick}/>`}
    ${!open && (list.length > 1 || (list.length === 1 && !id)) && html`<${Pills} wrap label="Ayunos de ese día" value=${id || ""}
      options=${[...list.map((r) => ({ value: r.id, label: span(r) })), ...(id ? [] : [{ value: "", label: "Nuevo" }])]}
      onChange=${(key) => key && leave() && load(edit(list.find((r) => r.id === key)), day)}/>`}
    <div class="nu-fast-total" aria-live="polite">
      <small>${open ? "Llevas en ayunas" : (ending ? "Terminó el " : id ? "Ayuno del " : "Nuevo · ") + weekday(day, "long") + ", " + dateLabel(day)}</small>
      <strong class="nu-big">${!Number.isFinite(length) || length <= 0 ? "—" : duration(length)}</strong>
      ${goal && length > 0 && html`<progress aria-label="Horas de ayuno" value=${Math.min(goal, length / HOUR)} max=${goal}/>
        <small>${length >= goal * HOUR ? "Meta de " + goal + " h cumplida" : "Faltan " + duration(goal * HOUR - length) + " para la meta de " + goal + " h"}</small>`}
    </div>
    <${Moment} icon="moon" title="Última comida" value=${start} day=${startDay} days=${past(choices)} onChange=${(ms) => change({ start: ms })}/>
    ${!open && html`<${Moment} icon="sun" title="Volví a comer" value=${end} day=${day} onChange=${(ms) => change({ end: ms })}/>`}
    <div class="nu-fast-foot">${wrong && html`<div class="nu-error" role="alert">${wrong.text}${wrong.other && html`: ${dateLabel(dayOf(wrong.other.start))}, ${span(wrong.other)}.
      <button type="button" class="nu-link" onClick=${() => leave() && load(edit(wrong.other), wrong.other.end ? dayOf(wrong.other.end) : today)}>Abrir ese ayuno</button>`}</div>`}
    <button type="button" class="nu-btn primary" disabled=${busy || !!wrong || (id && !touched)} onClick=${store}>
      ${ico("check")}${id && !touched ? "Guardado" : open ? (id ? "Guardar cambios" : "Empezar desde las " + clock(start)) : id ? "Guardar cambios" : "Guardar ayuno"}</button></div>
    ${id && !open && !touched && html`<small>Para apuntar más, toca otro día.${list.length ? html` <button type="button" class="nu-link" onClick=${() => load({ ...fresh(day), start: at(day, "14:00"), end: Math.min(at(day, "20:00"), Date.now()) }, day)}>Añadir otro este día</button>` : ""}</small>`}
    <${Remove} row=${{ ...draft, kind: "fast", name: "este ayuno" }} save=${save} busy=${busy}/>
  </div>`;
}
