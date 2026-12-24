// What became of a song somebody asked for, as they are told on their phone.

/** "now", "sung", "queue" with its place, "making", "no", or "waiting" for whoever leads to say. */
export function wishOf(live, id) {
  if (live.song === id) return { is: "now" };
  const place = live.queue.indexOf(id);
  if (place >= 0) return { is: "queue", place: place + 1 };
  if (live.no.includes(id)) return { is: "no" };
  if (live.sung.includes(id)) return { is: "sung" };
  return { is: live.making.includes(id) ? "making" : "waiting" };
}

const SAID = { now: "Orain abesten", sung: "Abestuta", making: "Akordeak prestatzen…", no: "Oraingoz ez", waiting: "Gidariaren zain" };
export const wishSaid = ({ is, place }) => (is === "queue" ? (place === 1 ? "Hurrengoa da" : `Ilaran, ${place}.a`) : SAID[is]);
