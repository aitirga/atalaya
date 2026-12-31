// The private stand shares its paper with En directo, without sending any live cues.
import { html, useEffect, useLayoutEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { useAwake } from "../../songbook/follow.js";
import { shiftChord } from "../../songbook/model.js";
import { SongSheet } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { readPref, writePref } from "../store.js";
import { useSwipeAcross } from "../swipe-across.js";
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

const SPOT = "songs.spot"; // the chord being played, which is only a guess when it comes from what is heard
const HINTS = "songs.sheetHints";

/** How the sheet is seen on this device. It is chosen in the bar, away from the words. */
export function useView() {
  const [size, setSize] = useSize();
  const [follow, setFollow] = useState(true);
  const [wide, setWide] = useState(false);
  const [spot, show] = useState(() => readPref(SPOT) !== "off");
  return { size, setSize, follow, setFollow, wide, setWide, spot, setSpot: (on) => { writePref(SPOT, on ? null : "off"); show(on); } };
}

export function SpotSwitch({ view }) {
  return html`<label class="sr-check" title="Subraya el acorde por el que vas"><input type="checkbox" checked=${view.spot}
    onChange=${(event) => view.setSpot(event.target.checked)} />Punto en vivo (experimental)</label>`;
}

export function ViewMenu({ view, seek, close, expand }) {
  const { size, setSize, follow, setFollow, wide } = view;
  return html`<${StandSize} size=${size} setSize=${setSize} />
    ${seek && html`<button type="button" class="sa-option" aria-pressed=${String(follow)} aria-label="Seguir el compás"
      onClick=${() => setFollow(!follow)}><${Icon} name=${follow ? "eye" : "eyeoff"} /><span>Seguir<small>La hoja baja con el compás</small></span>${follow && html`<${Icon} name="check" />`}</button>`}
    ${!wide && html`<button type="button" class="sa-option" aria-label="Ampliar atril" onClick=${() => { close(); expand(); }}>
      <${Icon} name="expand" /><span>Solo la hoja<small>Sin nada que tocar por error</small></span></button>`}`;
}

/** A line of help for the first times. After them, the room is for the words. */
function useHints(on) {
  const [fresh] = useState(() => on && (Number(readPref(HINTS)) || 0) < 4);
  useEffect(() => { if (fresh) writePref(HINTS, (Number(readPref(HINTS)) || 0) + 1); }, []);
  return fresh;
}

export function PracticeSheet({ song, notation, workspace, desk, view, link, bar, band, seek }) {
  const { size, follow, wide, setWide } = view;
  const localBox = useRef(null);
  const { live, ear, editing, details, words } = workspace;
  const box = workspace.box ?? localBox;
  const read = wide || !!live;
  // The keys are heard over the band, and the microphone hears the band itself. Until it is known where they play,
  // the mark is where the band is, or would begin.
  const follows = ear?.state === "on" && (ear.source === "midi" || !band.playing);
  const byEar = follows && ear.section !== null;
  const point = link?.points.find((one) => one.bar === bar && one.chord === (band.cursor?.chord ?? 0));
  const section = byEar ? ear.section : link?.cue.section ?? null;
  const row = byEar ? ear.line : point?.row ?? null;
  const name = point?.name && live?.steps ? shiftChord(point.name, live.steps) : point?.name;
  const index = !view.spot ? null : byEar ? ear.chord ?? null :
    band.cursor && band.cursor.chords[band.cursor.chord] !== name ? null : point?.index ?? null;
  const moving = band.playing || byEar;
  const fresh = useHints(!live);
  const steps = (song.capo || 0) + (live?.steps || 0);
  const latest = useRef(null);
  latest.current = !follows ? seek : (...at) => {
    ear.stand(...at);
    seek?.(...at);
  };
  useAwake(!live && (band.playing || wide || ear?.state === "on"));
  useWide(desk, wide, setWide, workspace.room);
  const onSection = useMemo(() => (...args) => latest.current(...args), []);
  const interactive = follows || !!seek;
  const paper = useMemo(() => read
    ? html`<${SongSheet} song=${song} mine notation=${notation} steps=${steps}
        now=${section} currentLine=${row} currentChord=${index} onSection=${interactive ? onSection : null} />`
    : workspace.paper(onSection),
    [read, song, notation, steps, read && section, read && row, read && index, interactive, workspace.paper]);
  // An edited song keeps the size it had while it fits: nothing jumps under the finger.
  const shown = read ? song : null;
  const what = useMemo(() => ({ shown, notation, steps, read, details }), [shown, notation, steps, read, details]);
  // «Editar» is one column that scrolls, with the words about as large as they were read.
  const fitted = useMemo(() => details
    && Math.round(Math.min(24, Math.max(18, parseFloat(box.current?.querySelector(".sv-paper.fit:not(.over)")?.style.getPropertyValue("--size")) || 19))), [details]);
  // The editable paper doesn't re-render on a beat. Move only the highlight.
  useLayoutEffect(() => {
    if (read) return;
    const part = box.current?.querySelector(`[data-section="${section}"]`);
    const sheet = part?.closest(".sb-sheet");
    const line = part?.querySelector(`.sb-line[data-row="${row}"]`);
    const chip = line?.querySelector(`.se-chip[data-index="${index}"]`);
    sheet?.classList.add("led");
    part?.classList.add("now");
    line?.setAttribute("aria-current", "step");
    chip?.setAttribute("aria-current", "true");
    return () => {
      sheet?.classList.remove("led");
      part?.classList.remove("now");
      line?.removeAttribute("aria-current");
      chip?.removeAttribute("aria-current");
    };
  }, [paper, section, row, index, size, read]);
  // Only what is followed moves the sheet: another place, or another way of seeing it. Whoever has just edited a part
  // that is not the one being played stays there until the music comes into view, or they ask for it.
  const asked = useRef({}).current;
  if (asked.song !== song || editing) asked.away = !read;
  asked.song = song;
  const place = [section, row, index].join();
  const way = [follow, size, wide, band.playing, byEar, interactive, !!workspace.rolling].join();
  useLayoutEffect(() => {
    if (!interactive || !follow || editing || details || byEar || workspace.rolling) {
      asked.way = way;
      return;
    }
    const pane = box.current?.firstElementChild;
    if (!pane) return;
    if (asked.way !== way) asked.away = false;
    asked.way = way;
    const show = (smooth) => {
      if (document.documentElement.classList.contains("se-carrying")) return;
      const target = pane.querySelector(".sb-chord[aria-current]") ?? pane.querySelector(".sb-line[aria-current]");
      if (asked.away && target) {
        const [line, area] = [target.getBoundingClientRect(), pane.getBoundingClientRect()];
        if (line.bottom < area.top || line.top > area.bottom) return;
        asked.away = false;
        return;
      }
      reveal(pane, target, smooth);
    };
    show(band.playing);
    let width = pane.clientWidth;
    const watch = new ResizeObserver(() => {
      if (pane.clientWidth === width) return;
      width = pane.clientWidth;
      show(false);
    });
    watch.observe(pane);
    return () => watch.disconnect();
  }, [place, way, what, editing, details]);
  const hint = words ? "Toca una línea para escribir. Una línea vacía separa dos estrofas." :
    details ? "Toca la letra donde va el acorde, o un hueco para añadir una frase" :
    !link ? "Esta parte del arreglo no tiene sección en la hoja." :
    !link.exact && !link.split ? "El arreglo tiene compases propios. La posición en la hoja es aproximada." :
    "Toca para situarte · Mantén pulsado para acorde o letra";
  const score = useRef(null);
  useSwipeAcross(score, !live && !wide && !band.playing ? workspace.walk : null); // not while it sounds: going on would stop it
  const refused = ["error", "refused"].includes(workspace.status);
  return html`<section class="sa-score" ref=${score} aria-label=${live ? "Hoja en directo" : "Hoja de ensayo"} data-moving=${moving ? "" : null}>
    ${workspace.above}
    <${StandPaper} size=${details ? size ?? fitted : size} box=${box} what=${what} edited=${read ? null : song} hold=${!read && editing}>${paper}<//>
    ${!read && (fresh || details || refused) && html`<div class="sa-cue sg-note">
      ${refused && html`<span>Hoja · ${workspace.songStatus}</span>`}
      ${song.capo > 0 && `Cejilla ${song.capo} · `}${hint}
    </div>`}
  </section>`;
}
