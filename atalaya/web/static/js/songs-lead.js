// The piano leads the band: its tempo, bar by bar, and the part it is in. Only with the keys themselves: by the
// microphone the band would be heard too, and would follow itself.

import { useEffect, useRef } from "../vendor/preact-htm.js";
import { Conductor } from "./songs-conductor.js";
import { findBar } from "./songs-cues.js";

/** `band` is what useBand gives, `links` where each part of the arrangement is in the sheet. */
export function useLead({ ear, band, links }) {
  const conductor = useRef(null);
  conductor.current ??= new Conductor();
  const leads = ear?.source === "midi";
  useEffect(() => (leads ? ear.onStrike((hit) => conductor.current.strike(hit)) : undefined), [leads]);
  band.leader.current = leads ? (bar, usual) => conductor.current.next(bar, usual) : null;
  const playing = band.playing && !band.cursor?.count;
  const at = band.cursor?.section;
  useEffect(() => {
    if (!leads || !playing || ear.section === null || band.repeat || at == null) return;
    if (!links?.[at] || links[at].cue.section === ear.section) return;
    const there = findBar(links, at, ear.section, ear.line ?? 0);
    if (there) band.jump(there.section, there.bar);
  }, [leads, playing, ear?.section]);
  return leads;
}
