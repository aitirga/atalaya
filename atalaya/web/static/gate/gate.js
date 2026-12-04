// The page a device sees when it arrives from outside without a key: it asks to be let in, shows
// the code somebody at home has to type in Settings, and waits for the answer (access.py).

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
  },
};

const WAIT_MS = 2500;
const text = TEXT[(navigator.language || "es").toLowerCase().startsWith("es") ? "es" : "en"];
const $ = (id) => document.getElementById(id);
const [lead, code, hint, ask, note] = ["lead", "code", "hint", "ask", "note"].map($);

document.documentElement.lang = text === TEXT.es ? "es" : "en";
lead.textContent = text.lead;
hint.textContent = text.hint;
ask.textContent = text.ask;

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
    location.replace("/");
  } else if (state === "waiting") timer = setTimeout(() => wait(request), WAIT_MS);
  else stop(answer.status === 429 ? text.busy : text.gone);
}

ask.addEventListener("click", async () => {
  ask.disabled = true;
  say("");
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
