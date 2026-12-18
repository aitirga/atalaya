// The page a device sees when it arrives from outside without a key: it asks to be let in, shows
// the code somebody at home has to type in Settings, and waits for the answer (access.py).
// A device that arrives with an invitation (the link somebody inside made for it) comes in with a tap.

const TEXT = {
  es: {
    lead: "Este dispositivo todavía no puede entrar en la casa desde fuera.",
    ask: "Pedir acceso",
    again: "Pedir otro código",
    hint: "Escribe este código en Atalaya desde un dispositivo que ya esté dentro: Ajustes → Acceso desde fuera.",
    waiting: "Esperando a que lo escriban…",
    gone: "El código ha caducado.",
    busy: "Demasiadas peticiones. Prueba dentro de unos minutos.",
    offline: "No hay conexión con la casa.",
    done: "¡Dentro!",
    invited: "Te han invitado a entrar en la casa con este dispositivo.",
    enter: "Entrar",
    spent: "La invitación ya se ha usado o ha caducado. Pide otra, o pide acceso con un código.",
  },
  en: {
    lead: "This device cannot come into the house from outside yet.",
    ask: "Ask to come in",
    again: "Ask for another code",
    hint: "Type this code in Atalaya on a device that is already in: Settings → Access from outside.",
    waiting: "Waiting for it to be typed…",
    gone: "The code has expired.",
    busy: "Too many requests. Try again in a few minutes.",
    offline: "The house cannot be reached.",
    done: "You are in!",
    invited: "You have been invited to come into the house with this device.",
    enter: "Come in",
    spent: "The invitation has been used or has expired. Ask for another, or ask to come in with a code.",
  },
};

const WAIT_MS = 2500;
const text = TEXT[(navigator.language || "es").toLowerCase().startsWith("es") ? "es" : "en"];
const $ = (id) => document.getElementById(id);
const [lead, code, hint, ask, note] = ["lead", "code", "hint", "ask", "note"].map($);

// The invitation travels after the #, which the browser never sends: it is used only on a tap.
let invite = /^#entrar=([\w-]{16,200})$/.exec(location.hash)?.[1] || null;

document.documentElement.lang = text === TEXT.es ? "es" : "en";
lead.textContent = invite ? text.invited : text.lead;
hint.textContent = text.hint;
ask.textContent = invite ? text.enter : text.ask;

let timer = null;

function say(message, waiting = false) {
  note.textContent = message;
  note.classList.toggle("wait", waiting);
}

async function post(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
    credentials: "same-origin",
  });
  return { status: response.status, payload: await response.json().catch(() => ({})) };
}

function show(digits) {
  code.replaceChildren(...[...digits].map((digit) => Object.assign(document.createElement("span"), { textContent: digit })));
  code.setAttribute("aria-label", digits.split("").join(" "));
  code.hidden = hint.hidden = !digits;
}

function stop(message) {
  clearTimeout(timer);
  show("");
  ask.textContent = text.again;
  ask.hidden = false;
  ask.disabled = false;
  say(message);
}

const landing = ["/gastos", "/foto-comida"].includes(location.pathname) ? location.pathname : "/";

async function wait(request) {
  let answer;
  try {
    answer = await post("/api/access/wait", { request });
  } catch {
    timer = setTimeout(() => wait(request), WAIT_MS * 2); // a tunnel, a lift: the code is still good
    return;
  }
  const state = answer.payload.state;
  if (state === "approved") {
    say(text.done);
    location.replace(landing);
  } else if (state === "waiting") timer = setTimeout(() => wait(request), WAIT_MS);
  else stop(answer.status === 429 ? text.busy : text.gone);
}

async function enter() {
  let answer;
  try {
    answer = await post("/api/access/join", { invite });
  } catch {
    ask.disabled = false;
    say(text.offline);
    return;
  }
  if (answer.payload.ok) {
    say(text.done);
    location.replace(landing);
    return;
  }
  ask.disabled = false;
  if (answer.status === 429) {
    say(text.busy);
    return;
  }
  // It is good once: from here this device asks as any other does.
  invite = null;
  history.replaceState(null, "", landing);
  lead.textContent = text.lead;
  ask.textContent = text.ask;
  say(text.spent);
}

ask.addEventListener("click", async () => {
  ask.disabled = true;
  say("");
  if (invite) {
    await enter();
    return;
  }
  let answer;
  try {
    answer = await post("/api/access/request");
  } catch {
    stop(text.offline);
    ask.textContent = text.ask;
    return;
  }
  if (!answer.payload.ok) {
    stop(answer.status === 429 ? text.busy : text.offline);
    return;
  }
  show(answer.payload.code);
  ask.hidden = true;
  say(text.waiting, true);
  timer = setTimeout(() => wait(answer.payload.request), WAIT_MS);
});
