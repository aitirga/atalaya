// One private loop for a comparison. Only the next measure reads a new take.
// The rehearsal document, its undo history and the live opt-in stay untouched.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { pulses } from "../songs-arrangement.js";
import { audible, playBand } from "../songs-band.js";

export function useAudition(band) {
  const player = useRef(null), next = useRef(null);
  const [picked, pick] = useState(null);
  const [heard, hear] = useState(null);
  const [error, setError] = useState("");
  const stop = () => {
    player.current?.close();
    player.current = next.current = null;
    pick(null);
    hear(null);
    setError("");
  };
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); stop(); };
  }, []);
  useEffect(() => { if (band.output.warning) stop(); }, [band.output.warning]);
  const listen = (plan, part, key, label) => {
    if (!audible(part)) return stop();
    setError("");
    const take = { meter: plan.meter, bpm: plan.bpm, parts: [part], key, label };
    next.current = take;
    pick(take);
    if (player.current) return player.current.refresh();
    const failed = () => { stop(); setError("Comprueba la salida de audio y prueba otra vez."); };
    try {
      band.output.claim();
      player.current = playBand({
        read: () => next.current, startId: part.id, countIn: false, loop: true,
        volume: band.volume, sink: band.output.sink, done: stop, failed,
        position: (at, source) => hear({ at, source }),
      });
    } catch { failed(); }
  };
  const volume = (level) => { band.config({ volume: level }); player.current?.volume(level); };
  return { picked, heard, stop, listen, volume, error };
}

export function AuditionCue({ audition: { picked, heard }, notation }) {
  if (!picked) return null;
  const { at, source } = heard ?? {};
  const pending = heard && picked !== source;
  const chord = at?.chords[at.chord];
  return html`<div class="sa-audition" data-pending=${String(!!pending)}>
    <span role="status">${source?.label ?? "Preparando…"}
      ${pending && html`<small> → ${picked.label === source.label ? "Ajuste" : picked.label} al compás</small>`}
    </span>
    ${source && html`${chord && html`<strong>${showChord(chord, notation)}</strong>`}
    <span class="sa-pulse" aria-hidden="true">
      ${Array.from({ length: pulses(source.meter) }, (_, beat) => html`<i data-on=${String(beat === at.beat)}></i>`)}
    </span><span>${at.bar + 1}/${source.parts[0].bars.length} · ${at.bpm} BPM</span>`}
  </div>`;
}
