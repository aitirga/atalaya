// The private stand shares its paper with En directo, without sending any live cues.
import { html, useLayoutEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { useAwake } from "../../songbook/follow.js";
import { shiftChord } from "../../songbook/model.js";
import { SongSheet } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { StandPaper, StandSize, useSize } from "./song-stand.js";

// Keep the band and the editor mounted while the paper takes the whole screen.
function useWide(desk, wide, setWide, room) {
  useLayoutEffect(() => {
    if (!wide) return;
    const hidden = [];
    for (let node = desk.current; node?.parentElement && node !== document.body; node = node.parentElement) {
      for (const other of node.parentElement.children) {
        if (other !== node && !other.inert) {
          other.inert = true;
          hidden.push(other);
        }
      }
    }
    const escape = (event) => { if (event.key === "Escape") setWide(false); };
    addEventListener("keydown", escape);
    return () => {
      removeEventListener("keydown", escape);
      for (const other of hidden) other.inert = false;
    };
  }, [wide, room]);
}

function reveal(pane, target, smooth) {
  if (!pane || !target || pane.scrollHeight <= pane.clientHeight + 1) return;
  const y = target.getBoundingClientRect().top - pane.getBoundingClientRect().top;
  if (y >= 0 && y + target.offsetHeight < pane.clientHeight * 0.8) return;
  const behavior = smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "instant";
  pane.scrollBy({ top: y - pane.clientHeight * 0.25, behavior });
}

export function PracticeSheet({ song, notation, workspace, desk, wide, setWide, link, bar, band, seek, available }) {
  const [size, setSize] = useSize();
  const [follow, setFollow] = useState(true);
  const localBox = useRef(null);
  const { live, ear, editing, details, adding } = workspace;
  const box = workspace.box ?? localBox;
  const read = wide || !!live;
  const byEar = !band.playing && ear?.state === "on";
  const point = link?.points.find((one) => one.bar === bar && one.chord === (band.cursor?.chord ?? 0));
  const section = byEar ? ear.section : link?.cue.section ?? null;
  const row = byEar ? ear.line : point?.row ?? null;
  const name = point?.name && live?.steps ? shiftChord(point.name, live.steps) : point?.name;
  const index = byEar || band.cursor && band.cursor.chords[band.cursor.chord] !== name ? null : point?.index ?? null;
  const steps = (song.capo || 0) + (live?.steps || 0);
  const latest = useRef(null);
  latest.current = byEar ? ear.stand : seek;
  useAwake(!live && (band.playing || wide));
  useWide(desk, wide, setWide, workspace.room);
  const onSection = useMemo(() => (...args) => latest.current(...args), []);
  const interactive = byEar || !!seek;
  const paper = useMemo(() => read
    ? html`<${SongSheet} song=${song} mine notation=${notation} steps=${steps}
        now=${section} currentLine=${row} currentChord=${index} onSection=${interactive ? onSection : null} />`
    : workspace.paper(onSection),
    [read, song, notation, steps, read && section, read && row, read && index, interactive, workspace.paper]);
  const what = useMemo(() => ({ song, notation, steps, read, details }), [song, notation, steps, read, details]);
  // The editable paper doesn't re-render on a beat. Move only the highlight.
  useLayoutEffect(() => {
    if (read) return;
    const part = box.current?.querySelector(`[data-section="${section}"]`);
    const line = part?.querySelector(`.sb-line[data-row="${row}"]`);
    const chip = line?.querySelector(`.se-chip[data-index="${index}"]`);
    part?.classList.add("now");
    line?.setAttribute("aria-current", "step");
    chip?.setAttribute("aria-current", "true");
    return () => {
      part?.classList.remove("now");
      line?.removeAttribute("aria-current");
      chip?.removeAttribute("aria-current");
    };
  }, [paper, section, row, index, size, read]);
  useLayoutEffect(() => {
    if (!interactive || !follow || editing || adding || details || byEar || workspace.rolling) return;
    const pane = box.current?.firstElementChild;
    if (!pane) return;
    const show = (smooth) => {
      if (document.documentElement.classList.contains("se-carrying")) return;
      reveal(pane, pane.querySelector(".sb-chord[aria-current]") ?? pane.querySelector(".sb-line[aria-current]"), smooth);
    };
    show(band.playing);
    const watch = new ResizeObserver(() => show(false));
    watch.observe(pane);
    return () => watch.disconnect();
  }, [section, row, index, follow, size, wide, band.playing, what, editing, adding, details, byEar, interactive, workspace.rolling]);
  const expand = wide ? "Reducir atril" : "Ampliar atril";
  const problem = seek && (wide || live) && (band.output.warning || band.error || (!available ? "Activa una pista con volumen en el mezclador." : ""));
  const hint = adding ? "Toca la letra donde quieres añadir el acorde." : editing ? "Edita la hoja sin parar la música." :
    !link ? "Esta parte del arreglo no tiene sección en la hoja." :
    !link.exact && !link.split ? "El arreglo tiene compases propios. La posición en la hoja es aproximada." :
    "Toca la letra para empezar ahí. Mantenla pulsada para editarla. Toca o arrastra un acorde.";
  return html`<section class="sa-score" aria-label=${live ? "Hoja en directo" : "Hoja de ensayo"}>
    <div class="sa-sheet-bar">
      ${wide && !live ? html`<strong>${song.title || "Sin título"}</strong>` : workspace.tools}
      ${wide && live && html`<strong>${song.title}</strong>`}
      <div class="sa-view">
        <${StandSize} size=${size} setSize=${setSize} />
        ${seek && html`<button type="button" class="btn small sa-follow" aria-pressed=${String(follow)} aria-label="Seguir el compás"
          title="Desplazar la hoja al tocar" onClick=${() => setFollow(!follow)}><${Icon} name=${follow ? "eye" : "eyeoff"} />Seguir</button>`}
        <button type="button" class="round sa-expand" aria-label=${expand} title=${expand} onClick=${() => {
          if (!wide && !live) workspace.close();
          setWide(!wide);
        }}><${Icon} name=${wide ? "shrink" : "expand"} /></button>
      </div>
    </div>
    ${problem && html`<p class="sg-warn" role="alert">${problem}</p>`}
    <${StandPaper} size=${size} box=${box} what=${what}>${paper}<//>
    ${!read && html`<div class="sa-cue sg-note">
      ${workspace.status !== "saved" && html`<span>Hoja · ${workspace.songStatus}</span>`}
      ${song.capo > 0 && `Cejilla ${song.capo} · `}${hint}
    </div>`}
  </section>`;
}
