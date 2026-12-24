// What the songbook's editor saves, one saver for each song. It outlives the editor: a change made with no
// connection is kept in the browser and sent when it comes back, even if somebody left the editor or the app. If
// meanwhile the song was changed elsewhere, that one stays, and the one from here is kept for the editor to offer.

const SAVE_MS = 700;
const AGAIN_MS = 4000;
const KEPT = "atalaya.songs.unsaved";
const KEEPALIVE = 60_000; // bytes that a page going away may still send

const savers = new Map();
let told = () => {}; // who draws the songs: (song) => void
let call = null; // songsApi of views/songs.js

const read = () => {
  try {
    return JSON.parse(localStorage.getItem(KEPT)) || {};
  } catch {
    return {};
  }
};
const keep = (id, draft) => {
  const all = read();
  if (draft) all[id] = draft;
  else delete all[id];
  try {
    localStorage.setItem(KEPT, JSON.stringify(all));
  } catch {
    // no room, or a private window: it is still sent from here
  }
};
const name = () => Math.random().toString(36).slice(2, 12);

class Saver {
  constructor(id, rev) {
    Object.assign(this, { id, rev, waiting: null, sending: null, save: null, failed: false, refused: "", lost: null, timer: null, listen: null });
  }

  /** The song as it was left here, if the server does not have it yet. */
  get song() {
    return this.waiting || this.sending;
  }

  get status() {
    return this.refused ? "refused" : this.failed ? "error" : this.song ? "saving" : "saved";
  }

  /** What was written here and could not stay, once: whoever asks for it offers it. */
  take() {
    const { lost } = this;
    this.lost = null;
    if (lost && !this.song) keep(this.id, null);
    return lost;
  }

  put(song) {
    this.waiting = song;
    if (this.refused) Object.assign(this, { refused: "", failed: false });
    keep(this.id, { rev: this.rev, song, save: this.save });
    this.later(this.failed ? AGAIN_MS : SAVE_MS);
    this.listen?.();
  }

  later(wait) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.flush(), wait);
  }

  async flush(leaving = false) {
    clearTimeout(this.timer);
    if (!this.waiting || this.sending) return;
    const song = this.waiting;
    this.waiting = null;
    this.sending = song;
    const before = this.save; // the last one sent, whose answer may have been lost
    this.save = name();
    keep(this.id, { rev: this.rev, song, save: this.save });
    const body = { rev: this.rev, song, save: this.save };
    let fresh = null; // changed elsewhere: the song as it is there
    try {
      const { rev, changed } = await call(`/${this.id}`, "PUT", body, leaving && JSON.stringify(body).length < KEEPALIVE);
      this.rev = rev;
      this.failed = false;
      told({ id: this.id, ...song, title: song.title.trim() || "Sin título", rev, changed, guess: false, rough: false });
    } catch (error) {
      const there = error.answer?.stale ? error.answer.song : null;
      if (there && [before, this.save].includes(there.save) && there.save) {
        // It was this one that changed it: only the answer got lost.
        this.rev = there.rev;
        this.waiting ??= song;
      } else if (there || error.gone) {
        if (there) this.lost = this.waiting || song;
        this.waiting = null;
        this.failed = false;
        if (there) {
          this.rev = there.rev;
          fresh = there;
          told(there);
        }
      } else {
        this.waiting ??= song;
        this.failed = true;
        // Not for lack of connection: sending the same again would not help. It waits for the next change.
        if ([400, 413, 422].includes(error.status) && this.waiting === song) this.refused = error.message;
      }
    }
    this.sending = null;
    if (this.waiting) {
      keep(this.id, { rev: this.rev, song: this.waiting, save: this.save });
      if (!this.refused) this.later(this.failed ? AGAIN_MS : 0);
    } else keep(this.id, this.lost && { song: this.lost, lost: true });
    this.listen?.(fresh);
  }
}

/** The saver of a song: the one that still has something to send, or one that starts from `song`. */
export function saverOf(song) {
  let saver = savers.get(song.id);
  if (!saver) savers.set(song.id, (saver = new Saver(song.id, song.rev)));
  if (!saver.song) saver.rev = Math.max(saver.rev, song.rev);
  return saver;
}

/** Nothing of a song deleted or read again is to be sent any more. */
export function forget(id) {
  const saver = savers.get(id);
  if (saver) clearTimeout(saver.timer);
  savers.delete(id);
  keep(id, null);
}

/** Called with the songs each time they come: sends what was left unsaved another day, and draws what is here. */
export function resume(songs, api, onSaved) {
  call = api;
  told = onSaved;
  for (const [id, draft] of Object.entries(read())) {
    if (savers.has(id)) continue;
    const song = songs.find((one) => one.id === id);
    if (!song || song.pending) {
      keep(id, null); // deleted, or its photo is being read again
      continue;
    }
    const saver = saverOf(song);
    if (draft.lost || (song.rev !== draft.rev && song.save !== draft.save)) {
      saver.lost = draft.song; // changed elsewhere since
      keep(id, { song: draft.song, lost: true });
      continue;
    }
    saver.waiting = draft.song;
    saver.save = draft.save;
    saver.later(0);
  }
  return songs.map((song) => {
    const mine = savers.get(song.id)?.song;
    return mine && !song.pending ? { ...song, ...mine } : song;
  });
}

const flushAll = () => savers.forEach((saver) => saver.flush(true));
addEventListener("pagehide", flushAll);
addEventListener("online", () => savers.forEach((saver) => saver.flush()));
document.addEventListener("visibilitychange", () => document.hidden && flushAll());
