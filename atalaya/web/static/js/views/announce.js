// Announcements on the speakers: a sound, a few words or both, in the rooms chosen (see announce.py).

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store, toast } from "../store.js";
import { Sheet } from "../sheet.js";

const MAX_MESSAGE = 300;
const VOLUMES = [
  ["low", 0.3],
  ["normal", 0.5],
  ["high", 0.75],
];
const DEFAULT_SOUND = "aviso";

const url = (path) => new URL(path, document.baseURI);
const soundLabel = (name) => {
  const key = `announce.sound.${name}`;
  const known = t(key);
  return known === key ? name.charAt(0).toUpperCase() + name.slice(1).replace(/[_-]+/g, " ") : known;
};

/** The areas among these that have a speaker. */
export function speakerAreas(areas) {
  const heard = new Set(store.announce.rooms.map((room) => room.area));
  return areas.filter((area) => heard.has(area));
}

/** The sounds in /media/avisos, asked for again each time a composer opens (a new file shows up at once). */
function useSounds() {
  const [sounds, setSounds] = useState(store.announce.sounds);
  useEffect(() => {
    let live = true;
    fetch(url("api/announce"))
      .then((response) => (response.ok ? response.json() : null))
      .then((options) => live && options && setSounds(options.sounds))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);
  return sounds;
}

async function announce(body) {
  const response = await fetch(url("api/announce"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(payload?.error || `HTTP ${response.status}`);
  return payload;
}

/** What to say, where, with which sound and how loud. `areas` fixes the rooms (a room's own panel). */
export function AnnounceComposer({ areas, onSent }) {
  const rooms = store.announce.rooms;
  const [chosen, setChosen] = useState(areas || []);
  const [message, setMessage] = useState("");
  const [picked, setPicked] = useState(undefined); // undefined: the chime, when there is one
  const [volume, setVolume] = useState(0.5);
  const [sending, setSending] = useState(false);
  const sounds = useSounds();
  const sound = picked === undefined ? (sounds.includes(DEFAULT_SOUND) ? DEFAULT_SOUND : null) : picked;
  const speaks = store.announce.speaks;
  const text = message.trim();
  const ready = chosen.length > 0 && (text || sound) && !sending;
  const everywhere = rooms.length > 1 && chosen.length === rooms.length;

  const toggle = (area) => setChosen(chosen.includes(area) ? chosen.filter((item) => item !== area) : [...chosen, area]);
  const send = async (event) => {
    event.preventDefault();
    if (!ready) return;
    setSending(true);
    try {
      const done = await announce({ rooms: chosen, message: text || null, sound, volume });
      toast(t("announce.sent", { rooms: done.rooms.join(", ") }));
      setMessage("");
      onSent?.();
    } catch (error) {
      toast(error.message);
    } finally {
      setSending(false);
    }
  };

  return html`<form class="announce" onSubmit=${send}>
    ${!areas &&
    html`<div class="chips" role="group" aria-label=${t("announce.where")}>
      ${rooms.length > 1 &&
      html`<button type="button" class="chip" aria-pressed=${String(everywhere)} onClick=${() => setChosen(everywhere ? [] : rooms.map((room) => room.area))}>
        ${t("announce.everywhere")}
      </button>`}
      ${rooms.map(
        (room) => html`<button type="button" key=${room.area} class="chip" aria-pressed=${String(chosen.includes(room.area))} onClick=${() => toggle(room.area)}>
          ${room.name}
        </button>`,
      )}
    </div>`}
    ${speaks &&
    html`<div class="ai-input announce-input">
      <input
        type="text"
        enterkeyhint="send"
        maxlength=${MAX_MESSAGE}
        placeholder=${t("announce.placeholder")}
        aria-label=${t("announce.placeholder")}
        value=${message}
        onInput=${(event) => setMessage(event.target.value)}
      />
      <button type="submit" class="send" disabled=${!ready} aria-label=${t("announce.send")}><${Icon} name=${sending ? "clock" : "send"} /></button>
    </div>`}
    ${sounds.length > 0 &&
    html`<div class="chips announce-sounds" role="group" aria-label=${t("announce.sound")}>
      ${speaks && html`<button type="button" class="chip" aria-pressed=${String(sound === null)} onClick=${() => setPicked(null)}>${t("announce.no_sound")}</button>`}
      ${sounds.map(
        (name) => html`<button type="button" key=${name} class="chip" aria-pressed=${String(sound === name)} onClick=${() => setPicked(name)}>
          ${soundLabel(name)}
        </button>`,
      )}
    </div>`}
    <div class="announce-foot">
      <div class="seg" role="group" aria-label=${t("announce.volume")}>
        ${VOLUMES.map(
          ([key, level]) => html`<button type="button" key=${key} aria-pressed=${String(volume === level)} onClick=${() => setVolume(level)}>
            ${t(`announce.volume.${key}`)}
          </button>`,
        )}
      </div>
      <span class="grow"></span>
      ${!speaks &&
      html`<button type="submit" class="btn primary" disabled=${!ready}><${Icon} name="speaker" /><span>${t("announce.play")}</span></button>`}
    </div>
    ${!speaks && sounds.length === 0 && html`<p class="hint"><${Icon} name="alert" />${t("announce.nothing")}</p>`}
  </form>`;
}

/** The composer on its own, from the home page: choose the rooms first. */
export function AnnounceSheet({ onClose }) {
  return html`<${Sheet} label=${t("announce.title")} title=${t("announce.title")} subtitle=${t("announce.subtitle")} onClose=${onClose}>
    <${AnnounceComposer} onSent=${onClose} />
  <//>`;
}
