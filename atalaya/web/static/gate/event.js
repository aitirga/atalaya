// The page a party's QR opens (guests.py): it hands in the token from its link, which the browser
// never sends by itself, gets the pass for the party's hours and goes into Atalaya. Before the party
// it says when it starts and waits; after, that the QR is over.

const TEXT = {
  es: {
    entering: "Entrando en la fiesta…",
    early: "La fiesta empieza el {when}. Esta página entrará sola a esa hora.",
    closed: "Este QR ya no está activo. Pide el nuevo a quien te invitó.",
    offline: "No hay conexión con la casa.",
    again: "Reintentar",
  },
  en: {
    entering: "Joining the party…",
    early: "The party starts on {when}. This page will join by itself then.",
    closed: "This QR code is no longer active. Ask your host for the new one.",
    offline: "The house cannot be reached.",
    again: "Try again",
  },
};

const spanish = (navigator.language || "es").toLowerCase().startsWith("es");
const text = TEXT[spanish ? "es" : "en"];
const [lead, again, note] = ["lead", "again", "note"].map((id) => document.getElementById(id));
document.documentElement.lang = spanish ? "es" : "en";
again.textContent = text.again;

// The token travels after the #: keep it out of the address bar and the history once read.
const token = /^#([\w-]{20,200})$/.exec(location.hash)?.[1] || sessionStorage.getItem("atalaya.party") || "";
if (token) sessionStorage.setItem("atalaya.party", token);
history.replaceState(null, "", "/evento");

const when = (seconds) =>
  new Date(seconds * 1000).toLocaleString(spanish ? "es" : "en", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

async function join() {
  again.hidden = true;
  note.textContent = "";
  if (!token) {
    lead.textContent = text.closed;
    return;
  }
  lead.textContent = text.entering;
  let answer;
  try {
    const response = await fetch("/api/event/join", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
      credentials: "same-origin",
      cache: "no-store",
    });
    answer = await response.json();
  } catch {
    lead.textContent = text.offline;
    again.hidden = false;
    return;
  }
  if (answer.state === "open") {
    sessionStorage.removeItem("atalaya.party");
    location.replace("/#/");
  } else if (answer.state === "early" && answer.start) {
    lead.textContent = text.early.replace("{when}", when(answer.start));
    // The server's clock decides; this one only says when to ask again (at most every minute).
    setTimeout(join, Math.min(60000, Math.max(5000, answer.start * 1000 - Date.now())));
  } else {
    sessionStorage.removeItem("atalaya.party");
    lead.textContent = text.closed;
  }
}

again.addEventListener("click", join);
join();
