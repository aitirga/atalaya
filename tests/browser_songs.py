"""Opt-in browser checks for Ensayo (just probar-ensayo). Use simulated inputs and silent output."""

import asyncio
import json
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from atalaya_server import songs
from atalaya_server.agents.accounts import Agents
from atalaya_server.agents.clients import Answer, Status
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.assistant_routes import ASSISTANT, TOOLBOX
from atalaya_server.demo import DemoHub
from atalaya_server.tools import Toolbox
from playwright.async_api import async_playwright, expect

WEB = Path(__file__).resolve().parents[1] / "atalaya" / "web"
STUDIO = """
window.contexts = [];
window.streams = [];
const connect = AudioNode.prototype.connect;
AudioNode.prototype.connect = function(target, ...args) {
  if (target instanceof AudioDestinationNode) {
    const mute = this.context.createGain();
    mute.gain.value = 0;
    connect.call(mute, target);
    window.contexts.push(this.context);
    return connect.call(this, mute, ...args);
  }
  return connect.call(this, target, ...args);
};
Object.defineProperty(MediaDevices.prototype, "getUserMedia", {value: async () => {
  const c = new AudioContext(), out = c.createMediaStreamDestination(), gain = c.createGain();
  const t = c.currentTime + 0.1;
  gain.gain.value = 0;
  for (let i = 0; i < 48; i++) {
    const at = t + i * 0.5;
    gain.gain.setValueAtTime(i % 4 ? 0.04 : 0.09, at);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.43);
  }
  const tone = c.createOscillator();
  tone.frequency.value = 220;
  tone.connect(gain);
  tone.start();
  gain.connect(out);
  window.streams.push(out.stream);
  return out.stream;
}});
"""


KEYBOARD = """
window.midi = new EventTarget();
midi.inputs = new Map();
midi.requests = [];
class Keyboard extends EventTarget {
  constructor(id, name) {
    super();
    this.id = id;
    this.name = name;
    this.opens = this.closes = 0;
    this.plug(true);
  }
  plug(connected) {
    this.state = connected ? "connected" : "disconnected";
    if (connected) midi.inputs.set(this.id, this);
    else midi.inputs.delete(this.id);
    midi.dispatchEvent(new Event("statechange"));
  }
  async open() {
    this.opens++;
    if (this.busy) throw new Error("busy");
    midi.dispatchEvent(new Event("statechange"));
    return this;
  }
  async close() {
    this.closes++;
    midi.dispatchEvent(new Event("statechange"));
    return this;
  }
  key(note, velocity, ms=0) {
    const event = new Event("midimessage");
    Object.defineProperty(event, "data", {value: new Uint8Array([0x90, note, velocity])});
    Object.defineProperty(event, "timeStamp", {value: ms});
    this.dispatchEvent(event);
  }
  chord(...notes) {
    for (const n of notes) this.key(n, 90);
    for (const n of notes) this.key(n, 0);
  }
}
window.other = new Keyboard("other", "Otro controlador");
window.roland = new Keyboard("go", "GO:PIANO MIDI");
Object.defineProperty(navigator, "requestMIDIAccess", {configurable: true, value: async options => {
  midi.requests.push(options);
  if (midi.blocked) throw new DOMException("Permission denied", "NotAllowedError");
  if (midi.slow) await new Promise(resolve => midi.grant = resolve);
  return midi;
}});
"""


async def expect_closed(page, count):
    # AudioContext.close() resolves asynchronously in WebKit. Give the OS a chance to release it.
    states = await page.evaluate(
        """async () => {
          for (let i=0; i<60 && contexts.some(c=>c.state !== "closed"); i++)
            await new Promise(resolve=>setTimeout(resolve, 25));
          return contexts.map(c=>c.state);
        }"""
    )
    assert states == ["closed"] * count


@pytest.fixture
async def house(aiohttp_client, tmp_path):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    release = SimpleNamespace(old=None, new="second-release")

    @web.middleware
    async def next_build(request, handler):
        # A test can change the served shell and worker together on the same origin.
        response = await handler(request)
        if release.old and request.path in {"/", "/sw.js"}:
            response.text = response.text.replace(release.old, release.new)
            if request.path == "/":
                response.headers["X-App-Build"] = release.new
        return response

    app.middlewares.append(next_build)
    data = {
        "a": {"guitar": "20101011", "strings": "10000000", "stroke": "pick"},
        "b": {"guitar": "20010101", "strings": "10001000", "stroke": "strum"},
    }
    # Exercise the actual budget, task routing and structured adapter. Only the external client is a stub.
    model = AsyncMock(return_value=Answer(json.dumps(data)))
    app[TOOLBOX] = Toolbox(hub)
    app[ASSISTANT] = assistant = Assistant(app[TOOLBOX], None)
    assistant.agents = Agents(None, {"claude": SimpleNamespace(folder=tmp_path / "model", run=model)})
    assistant.agents.status["claude"] = Status("ready")
    assistant.agents.owner["claude"] = "person.ana"
    store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB)
    song = store.add(
        {
            "title": "Ejercicio privado",
            "sections": [{"kind": "verse", "lines": [{"text": "línea privada", "chords": [{"name": "C", "at": 0}]}]}],
        }
    )
    client = await aiohttp_client(app)
    url = f"{client.make_url('/')}#/casa/tools/canciones/{song['id']}"
    yield SimpleNamespace(url=url, model=model, store=store, song=song, assistant=assistant, release=release)
    await assistant.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 1140), ("webkit", 390)])
async def test_rehearsal_in_browser(house, tmp_path, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(viewport={"width": width, "height": 850}, service_workers="block")
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        def radio(name):
            return page.get_by_role("radio", name=name, exact=True)

        async def edit(name, text):
            field = page.get_by_label(name, exact=True)
            await field.fill(text)
            await field.press("Enter")

        def kept():
            return house.store.rehearsal(house.song["id"])

        try:
            await page.goto(house.url)
            await page.locator(".sa-score").wait_for()
            assert page.url == house.url
            await expect(radio("Ensayo")).to_have_count(0)
            # Manual mode remains available for trying out an arrangement privately.
            await page.get_by_text("Opciones del arreglo", exact=True).click()
            automatic = page.get_by_label("Guardar automáticamente en Atalaya")
            await expect(automatic).to_be_checked()
            await automatic.uncheck()
            await edit("Compases de la parte", "4")
            await edit("Acordes del compás 2", "Rem Sol7")
            await button("Cuerdas").click()
            await button("Guitarra").click()
            await button("Patrón de guitarra").click()
            await radio("Arpegio").click()
            await button("Variación").click()
            await button("Mover antes").click()
            await button("Deshacer arreglo").click()
            await button("Rehacer arreglo").click()
            await button("Añadir parte").click()
            await edit("Nombre de la parte", "Salida")
            await edit("Acordes del compás 1", "C/E")
            await page.get_by_role("link", name="Volver a las canciones").click()
            await page.locator("a.sc-open").first.click()
            await expect(page.locator(".sa-sequence button")).to_have_count(3)
            await expect(page.get_by_label("Nombre de la parte")).to_have_value("Salida")
            await page.locator(".sa-sequence button").first.click()
            assert kept()["rev"] == 0
            await button("Generar").click()
            dialog = page.get_by_role("dialog", name="Generar acompañamiento")
            await dialog.locator("textarea").fill("Rasgueo ligero, cuerdas suaves")
            await button("Generar con IA").click()
            await button("Escuchar A").click()
            await button("Parar A").wait_for()
            await button("Escuchar B").click()
            await button("Parar B").wait_for()
            await expect(dialog.locator(".sa-audition [role=status]")).to_have_text("Propuesta B")
            assert await page.evaluate("contexts.length === 1 && contexts[0].state === 'running'")
            assert kept()["rev"] == 0
            ask = house.model.await_args.args[0]
            assert "music" in house.assistant.agents.last
            assert not ask.web and ask.tools is None and ask.schema["additionalProperties"] is False
            sent = json.loads(ask.parts[0]["text"])
            assert sent["tracks"] == ["guitar", "strings"] and sent["bars"] == 4
            assert set(sent) == {"bpm", "meter", "bars", "kind", "tracks", "style", "pattern"}
            await button("Añadir variación B").click()
            await expect(page.locator(".sa-sequence button")).to_have_count(4)
            await button("Guardar").click()
            await expect(page.locator(".sa-rehearsal .se-head small")).to_have_text("Guardado")
            saved = kept()["arrangement"]["parts"]
            assert saved[0]["bars"][1] == ["Dm", "G7"] and saved[0]["guitar"] == "pick"
            assert saved[1]["guitar"] == "strum" and saved[1]["rows"][5] == "10001000"
            assert house.song["sections"][0]["lines"][0]["text"] == "línea privada"
            await expect_closed(page, 1)
            await page.reload()
            await expect(page.locator(".sa-sequence button")).to_have_count(4)
            await expect(automatic).not_to_be_checked()
            await button("Generar").click()
            await radio("Local").click()
            await button("Generar dos propuestas").click()
            await button("Aplicar A").click()
            assert house.model.await_count == 1
            await page.get_by_label("Compás del arreglo").select_option("6/8")
            await button("Detectar").click()
            await button("Pasar los acentos del micro al charles").click()
            bpm = int((await page.locator(".sa-tempo-value output").inner_text()).split()[0])
            assert abs(bpm - 120) <= 3
            assert await page.evaluate("streams.length===1 && !streams[0].active")
            await page.get_by_label("Entrada de un compás").uncheck()
            await button("Tocar").click()
            await page.locator(".sa-mark button").last.click()
            await expect(page.locator(".sa-sequence button")).to_have_count(5)
            await button("Tocar").wait_for()
            async with page.expect_download() as downloading:
                await button("WAV").click()
            download = await downloading.value
            target = tmp_path / "mix.wav"
            await download.save_as(target)
            with wave.open(str(target), "rb") as wav:
                assert wav.getframerate() == 24000 and wav.getnchannels() == 1
                assert wav.getnframes() == 16 * round(24000 * 120 / bpm)
                assert len(set(wav.readframes(wav.getnframes()))) > 100
            await radio("Canción").click()
            await button("Tocar").click()
            await page.locator(".sa-mark").wait_for()
            await button("Editar canción").click()
            await expect(button("Parar")).to_be_visible()
            await button("Ritmo").wait_for()
            await button("Cerrar herramientas").click()
            await page.get_by_role("link", name="Volver a las canciones").click()
            await expect_closed(page, 3)
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width", "height"), [("chromium", 1180, 820), ("webkit", 820, 1180)])
async def test_integrated_stand_edit_while_playing_and_seek_without_overwriting_the_arrangement(
    house, engine, width, height
):
    song = house.store.add(
        {
            "title": "Leer y tocar",
            "sections": [
                {
                    "kind": "verse",
                    "lines": [
                        {"text": "Uno dos", "chords": [{"name": "C", "at": 0}, {"name": "C/E", "at": 4}]},
                        {"text": "Tres", "chords": [{"name": "C/G", "at": 0}]},
                    ],
                },
                {
                    "kind": "chorus",
                    "lines": [{"text": f"Fila {i}", "chords": [{"name": "C", "at": 0}]} for i in range(24)],
                },
            ],
        }
    )
    url = house.url.replace(house.song["id"], song["id"]) + "/ensayo"
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": height}, is_mobile=True, has_touch=True, service_workers="block"
        )
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)

        def radio(name):
            return page.get_by_role("radio", name=name, exact=True)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        paper = page.locator(".sa-score .sv-paper")
        try:
            await page.goto(url)
            await expect(radio("Atril")).to_have_count(0)
            await expect(paper).to_contain_text("Tres")
            await page.evaluate("document.fonts.ready")
            assert await page.evaluate(
                """() => {
                    const left = document.querySelector('.sa-score').getBoundingClientRect();
                    const right = document.querySelector('.sa-controls').getBoundingClientRect();
                    return left.right <= right.left && left.bottom <= innerHeight && right.right <= innerWidth;
                }"""
            )
            assert house.store.rehearsal(song["id"])["rev"] == 0
            await page.get_by_label("Entrada de un compás").uncheck()
            await button("Tocar").click()
            await page.locator(".sa-beats [data-active=true]").first.wait_for()
            line = paper.locator(".sb-line").nth(1).locator("[data-from]").first
            rect = await line.bounding_box()
            await page.mouse.move(rect["x"] + 6, rect["y"] + rect["height"] - 4)
            await page.mouse.down()
            await page.locator(".sa-lyric textarea").wait_for()
            await page.mouse.up()
            await page.locator(".sa-lyric textarea").fill("Tres más")
            await button("Listo").click()
            await expect(page.locator(".se-sheet .sb-line[aria-current]")).to_have_count(1)
            await page.locator(".se-chip").first.click()
            tray = page.get_by_role("toolbar", name="Acorde", exact=True)
            await expect(tray).to_be_in_viewport()
            assert await tray.evaluate(
                "(el) => el.getBoundingClientRect().left >= document.querySelector('.sa-score').getBoundingClientRect().right"
            )
            await tray.locator(".roots button").nth(1).click()
            await tray.get_by_role("button", name="Cerrar", exact=True).click()
            await expect(page.get_by_label("Acordes del compás 1", exact=True)).to_have_value("D")
            await button("Ampliar atril").click()
            await expect(paper).to_contain_text("Tres más")
            await expect(paper.locator(".sb-chord").first).to_have_text("D")
            assert page.url == url
            assert await page.evaluate("contexts.length === 1 && contexts[0].state === 'running'")
            await button("Parar").click()
            await paper.locator(".sb-chord").nth(1).click()
            await button("Reducir atril").click()
            await expect(radio("Desde aquí")).to_be_checked()
            await expect(paper.locator(".sb-chord[aria-current]")).to_have_text("C/E")
            await expect(page.locator(".sa-chord-line strong")).to_have_text("C/E")
            await expect(page.locator(".sa-rehearsal .se-head small")).to_have_text("Guardado")
            await page.reload()
            await expect(page.locator(".sa-chord-line strong")).to_have_text("C/E")
            await button("Tocar").click()
            await expect(page.locator(".sa-chord-line strong")).to_have_text("C/G", timeout=7500)
            await expect(paper.locator(".sb-line[aria-current]")).to_contain_text("Tres más")
            await button("Ampliar atril").click()
            await expect(page.locator(".sa-controls")).to_be_hidden()
            await expect(button("Parar")).to_be_in_viewport()
            await paper.locator(".sb-line").nth(18).click()
            await expect(page.locator(".sa-chord small")).to_contain_text("17/24")
            await expect(paper.locator(".sb-line[aria-current]")).to_contain_text("Fila 16")
            await expect(paper.locator(".sb-line[aria-current]")).to_be_in_viewport()
            await button("Seguir el compás").click()
            await expect(button("Seguir el compás")).to_have_attribute("aria-pressed", "false")
            await page.keyboard.press("Escape")
            await expect(page.locator(".sa-controls")).to_be_visible()
            await button("Parar").click()
            await button("Seguir el compás").click()
            await expect(paper.locator(".sb-line[aria-current]")).to_be_in_viewport()
            await page.locator(".sa-sequence button").first.click()
            field = page.get_by_label("Acordes del compás 1", exact=True)
            await field.fill("C/G")
            await field.press("Enter")
            await expect(button("Usar acordes de la hoja")).to_be_visible()
            await page.locator(".se-chip").first.click()
            await tray.locator(".roots button").first.click()
            await tray.get_by_role("button", name="Cerrar", exact=True).click()
            await expect(field).to_have_value("C/G")
            await button("Usar acordes de la hoja").click()
            await expect(field).to_have_value("C")
            await button("Deshacer arreglo").click()
            await expect(field).to_have_value("C/G")
            await expect(page.locator(".sa-rehearsal .se-head small")).to_have_text("Guardado")
            await page.reload()
            await expect(paper).to_contain_text("Tres más")
            await expect(field).to_have_value("C/G")
            assert "Tres más" not in json.dumps(house.store.rehearsal(song["id"]), ensure_ascii=False)
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
async def test_drag_a_chord_to_a_word_cancel_and_keep_neighbouring_chords(house, engine):
    song = house.store.add(
        {
            "title": "Arrastre",
            "sections": [
                {
                    "kind": "verse",
                    "lines": [
                        {"text": "Ahora mueve esto", "chords": [{"name": "C", "at": 0}, {"name": "C/E", "at": 12}]}
                    ],
                }
            ],
        }
    )
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(viewport={"width": 1180, "height": 820}, has_touch=True, service_workers="block")
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        line = page.locator(".se-sheet .sb-line").first
        tray = page.get_by_role("toolbar", name="Acorde", exact=True)

        async def drag(at):
            chip = await line.locator(".se-chip").first.bounding_box()
            x = await line.evaluate(
                """(el, at) => {
                    const span = [...el.querySelectorAll('[data-from]')].reverse().find(s => Number(s.dataset.from) <= at);
                    const range = document.createRange();
                    range.setStart(span.firstChild, at - span.dataset.from);
                    range.setEnd(span.firstChild, at - span.dataset.from + 1);
                    return range.getBoundingClientRect().left;
                }""",
                at,
            )
            y = chip["y"] + chip["height"] / 2
            await page.mouse.move(chip["x"] + 7, y)
            await page.mouse.down()
            await page.mouse.move(x + 4, y, steps=7)
            await expect(page.locator(".se-mark")).to_be_visible()

        try:
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            await line.wait_for()
            await page.evaluate("document.fonts.ready")
            await line.locator(".se-chip").last.tap()
            await expect(tray).to_be_visible()
            await expect(line.locator(".se-chip.on")).to_have_text("C/E")
            await tray.get_by_role("button", name="Cerrar", exact=True).tap()
            await drag(6)
            await expect(page.locator(".se-bubble mark")).to_have_text("m")
            await page.keyboard.press("Escape")
            await page.mouse.up()
            await expect(page.locator(".se-mark")).to_have_count(0)
            await expect(tray).to_have_count(0)
            await expect(line.locator(".se-chip").first.locator("+ [data-from]")).to_have_attribute("data-from", "0")
            # A final pointerup can carry coordinates not yet reported by pointermove.
            await page.evaluate("addEventListener('pointerdown', e => window.lastDrag = e.pointerId, {once:true})")
            await drag(6)
            await line.locator(".se-chip").first.evaluate(
                """el => el.dispatchEvent(new PointerEvent("pointerup", {
                    pointerId: window.lastDrag, clientX: 2, clientY: 2, bubbles: true,
                }))"""
            )
            await page.mouse.up()
            await expect(page.locator(".se-bubble")).to_have_count(0)
            await expect(tray).to_have_count(0)
            await drag(6)
            await page.set_viewport_size({"width": 820, "height": 1180})
            await expect(page.locator(".se-mark")).to_have_count(0)
            await page.mouse.up()
            await expect(tray).to_have_count(0)
            await expect(line.locator(".se-chip").first.locator("+ [data-from]")).to_have_attribute("data-from", "0")
            await drag(6)
            await page.mouse.up()
            await expect(tray).to_be_visible()
            await expect(line.locator(".se-chip").first.locator("+ [data-from]")).to_have_attribute("data-from", "6")
            await tray.get_by_role("button", name="Cerrar", exact=True).tap()
            await drag(12)
            await page.mouse.up()
            await expect(line.locator(".se-chip")).to_have_count(2)
            await expect(line.locator(".se-chip:not(.on)")).to_have_text("C/E")
            await expect(line.locator(".se-chip:not(.on) + [data-from]")).to_have_attribute("data-from", "12")
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
async def test_drag_scroll_measures_only_visible_lyrics_and_can_drop_on_a_new_line(house, engine):
    song = house.store.add(
        {
            "title": "Desplazamiento",
            "sections": [
                {
                    "kind": "verse",
                    "lines": [
                        {"text": f"Fila {i} del ejercicio con suficientes palabras", "chords": [{"name": "C", "at": 0}]}
                        for i in range(60)
                    ],
                }
            ],
        }
    )
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(viewport={"width": 1180, "height": 820}, has_touch=True, service_workers="block")
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            chips = page.locator(".se-sheet .se-chip")
            await expect(chips).to_have_count(60)
            await page.evaluate("document.fonts.ready")
            await page.evaluate(
                """() => {
                    window.measured = new Set();
                    const rect = Range.prototype.getBoundingClientRect;
                    Range.prototype.getBoundingClientRect = function() {
                      const line = this.startContainer.parentElement?.closest('.se-sheet .sb-line');
                      if (line) measured.add(line.dataset.l);
                      return rect.call(this);
                    }
                }"""
            )
            area = await page.locator(".sv-paper:has(.se-sheet)").bounding_box()
            chip = await chips.first.bounding_box()
            x = chip["x"] + 75
            await page.mouse.move(chip["x"] + 6, chip["y"] + 8)
            await page.mouse.down()
            await page.mouse.move(x, area["y"] + 175)
            await expect(page.locator(".se-mark")).to_be_visible()
            assert 0 < await page.evaluate("measured.size") < 12
            await page.mouse.move(x, area["y"] + area["height"] - 16)
            await page.wait_for_function("() => document.querySelector('.sv-paper:has(.se-sheet)').scrollTop > 590")
            await page.mouse.move(x, area["y"] + 180)
            target = await page.evaluate(
                """() => {
                  const mark = document.querySelector('.se-mark').getBoundingClientRect();
                  return document.elementFromPoint(mark.left+1, mark.top+5).closest('.sb-line').dataset.l;
                }"""
            )
            assert int(target) >= 8
            await page.mouse.up()
            await expect(page.locator(f'.sb-line[data-l="{target}"] .se-chip.on')).to_have_count(1)
            await expect(chips).to_have_count(60)
            await expect(page.locator(".se-bubble")).to_have_count(0)
            assert not errors
        finally:
            await browser.close()


async def test_pasting_too_many_chords_keeps_the_input_for_correction(house):
    song = house.store.add(
        {
            "title": "Límite",
            "sections": [{"kind": "intro", "lines": [{"text": "", "chords": [{"name": "C", "at": 0}]}]}],
        }
    )
    async with async_playwright() as pw:
        browser = await pw.webkit.launch()
        page = await browser.new_page(viewport={"width": 820, "height": 1180}, has_touch=True, service_workers="block")
        page.set_default_timeout(10000)
        try:
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            chips = page.locator(".se-sheet .se-chip")
            await chips.first.tap()
            await page.get_by_label("Escribir el acorde", exact=True).tap()
            field = page.get_by_label("Escribe uno o varios acordes")
            too_many = " ".join(["C"] * 41)
            await field.fill(too_many)
            await field.press("Enter")
            await expect(page.get_by_text("Caben 40 acordes", exact=False)).to_be_visible()
            await expect(field).to_have_value(too_many)
            await expect(chips).to_have_count(1)
            await field.fill(" ".join(["C"] * 40))
            await field.press("Enter")
            await expect(chips).to_have_count(40)
        finally:
            await browser.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
async def test_listening_gain_on_a_quiet_test_signal_with_real_web_audio(house, engine):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(service_workers="block")
        try:
            await page.goto(house.url)
            samples = await page.evaluate(
                """async () => {
                    const {monitor} = await import('/static/js/songs-volume.js');
                    const render = async (value, volume) => {
                        const audio = new OfflineAudioContext(1, 2048, 44100);
                        const source = audio.createBufferSource();
                        source.buffer = audio.createBuffer(1, 2048, audio.sampleRate);
                        source.buffer.getChannelData(0).fill(value);
                        source.connect(monitor(audio, volume).input);
                        source.start(0);
                        return (await audio.startRendering()).getChannelData(0)[1024];
                    };
                    return Promise.all([render(0.05, 0), render(0.05, 1), render(0.05, 6), render(1, 6)]);
                }"""
            )
            mute, normal, louder, peak = samples
            assert mute == 0
            assert normal == pytest.approx(0.05, abs=1e-5)
            assert louder / normal == pytest.approx(6, abs=0.01)
            assert 0.97 < peak < 1
        finally:
            await browser.close()


async def open_stage(page, house, song, *others):
    await page.evaluate(
        """async ([id, ...others]) => {
            for (const [path, method, data] of [
                ["book", "PUT", {songs: [id, ...others]}], ["live", "POST", {on: true}],
                ["live", "POST", {song: id}], ["live", "POST", {steps: 2}],
            ]) {
                const res = await fetch('/api/songs/' + path, { method,
                    headers: {"Content-Type": "application/json"}, body: JSON.stringify(data) });
                if (!res.ok) throw new Error(await res.text());
            }
        }""",
        [song["id"], *(other["id"] for other in others)],
    )
    await page.goto(house.url.rsplit("/", 1)[0] + "/directo")
    await page.locator(".sa-performance").wait_for()


async def test_live_backing_stays_with_its_song_and_ignores_a_late_response(house):
    other = house.store.add({"title": "Sin base", "sections": house.song["sections"]})
    async with async_playwright() as pw:
        browser = await pw.webkit.launch()
        page = await browser.new_page(
            viewport={"width": 1180, "height": 820}, has_touch=True, is_mobile=True, service_workers="block"
        )
        await page.add_init_script(STUDIO)
        requests = []
        release = asyncio.Event()
        requested = asyncio.Event()

        async def late(route):
            requests.append(route.request.url)
            requested.set()
            await release.wait()
            await route.continue_()

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url)
            await button("Tocar").tap()
            await expect(page.locator(".sa-chord-line strong")).to_have_text("Entrada")
            await button("Parar").tap()
            await expect(page.get_by_label("Acompañamiento en directo")).not_to_be_checked()
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            await open_stage(page, house, house.song, other)
            await page.route("**/arrangement", late)
            toggle = button("Acompañamiento")
            await expect(toggle).to_have_attribute("aria-pressed", "false")
            await toggle.tap()
            await asyncio.wait_for(requested.wait(), 10)
            await toggle.tap()
            async with page.expect_response("**/arrangement"):
                release.set()
            await expect(page.locator(".sa-transport")).to_have_count(0)
            await toggle.tap()
            await button("Tocar").tap()
            await page.locator(".sa-beats [data-active=true]").first.wait_for()
            await page.locator(".sv-after").tap()
            await expect(page.locator(".sv-title h2")).to_contain_text("Sin base")
            await expect(toggle).to_have_attribute("aria-pressed", "false")
            await expect(page.locator(".sa-transport")).to_have_count(0)
            await expect_closed(page, 2)
            await button("Canción anterior").tap()
            await expect(toggle).to_have_attribute("aria-pressed", "true")
            await expect(button("Tocar")).to_be_visible()
            await expect_closed(page, 2)
            assert all(other["id"] not in url for url in requests)
        finally:
            release.set()
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 1180), ("webkit", 390)])
async def test_style_audition_does_not_save_or_enable_the_stage(house, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 850}, has_touch=True, is_mobile=True, service_workers="block"
        )
        page.set_default_timeout(16000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        def saved():
            return house.store.rehearsal(house.song["id"])

        try:
            await page.goto(house.url)
            live = page.get_by_label("Acompañamiento en directo")
            await expect(live).not_to_be_checked()
            dialog = page.get_by_role("dialog", name="Estilos de acompañamiento")

            def option(name):
                return dialog.get_by_role("radio", name=name, exact=True)

            await button("Estilos de acompañamiento").tap()
            await button("Funk").tap()
            await button("Escuchar estilo").tap()
            await button("Parar prueba").wait_for()
            await dialog.get_by_label("Volumen de la prueba").fill("130")
            await button("Swing").tap()
            cue = dialog.locator(".sa-audition [role=status]")
            await expect(cue).to_have_text("Swing")
            await button("Comparar con mi arreglo").tap()
            await expect(cue).to_have_text("Mi arreglo")
            await button("Volver a Swing").tap()
            await option("3/4").tap()
            await expect(cue).to_have_text("Vals")
            await expect(dialog.locator(".sa-pulse i")).to_have_count(3)
            assert await page.evaluate("contexts.length === 1 && contexts[0].state === 'running'")
            await expect(dialog.get_by_label("Volumen de la prueba")).to_have_value("130")
            await button("Cerrar sin cambios").tap()
            await expect_closed(page, 1)
            await expect(live).not_to_be_checked()
            assert saved()["rev"] == 0
            await button("Estilos de acompañamiento").tap()
            await button("Swing").tap()
            await option("Grupo").tap()
            await option("Octavas").tap()
            assert await dialog.locator(".panel-body").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            await button("Aplicar a esta parte").tap()
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            arrangement = saved()["arrangement"]
            part = arrangement["parts"][0]
            assert part["bars"] == [["C"]] and arrangement["bpm"] == 100
            assert part["style"] == "swing" and part["swing"] == 66 and part["bass"] == "octave"
            assert part["on"] == [True, True, True, True, False]
            await button("Deshacer arreglo").tap()
            await expect(page.locator(".sa-browse")).to_contain_text("4/4")
            await button("Rehacer arreglo").tap()
            await expect(page.locator(".sa-browse")).to_contain_text("Swing")
            await button("Estilos de acompañamiento").tap()
            await button("Variaciones").tap()
            await expect(page.get_by_label("Estilo de partida")).to_have_value("swing")
            await button("Generar dos propuestas").tap()
            await expect(page.locator(".sa-take")).to_have_count(2)
            await button("Otra pareja").tap()
            await expect(page.locator(".sa-take")).to_have_count(2)
            await button("Cerrar sin cambios").tap()
            await button("Estilos de acompañamiento").tap()
            await option("6/8").tap()
            await button("Blues").tap()
            await dialog.get_by_label("Usar 84 BPM en toda la canción").check()
            await button("Aplicar a toda la canción").tap()
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            await page.reload()
            await expect(page.locator(".sa-browse")).to_contain_text("Blues")
            await expect(live).not_to_be_checked()
            change = saved()["arrangement"]
            assert change["meter"] == "6/8" and change["bpm"] == 84
            assert change["parts"][0]["bars"] == part["bars"]
            await button("Patrón de bajo").tap()
            await page.get_by_role("radio", name="Quintas", exact=True).tap()
            await button("Patrón de batería").tap()
            await page.get_by_label("Ritmo de batería").select_option("Folk")
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            assert saved()["arrangement"]["parts"][0]["bass"] == "fifth"
            assert not errors and not house.model.await_count
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 1180), ("webkit", 390)])
async def test_personal_pattern_keeps_the_destination_chords_tempo_and_gain_by_default(house, engine, width):
    song = house.store.add(
        {
            "title": "Segunda ficha",
            "sections": [
                {"kind": "verse", "lines": [{"text": str(i), "chords": [{"name": "C/E", "at": 0}]} for i in range(4)]}
            ],
        }
    )
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 850}, has_touch=True, is_mobile=True, service_workers="block"
        )
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        async def bases():
            await button("Estilos de acompañamiento").tap()
            await page.get_by_role("radio", name="Mis bases", exact=True).tap()

        try:
            await page.goto(house.url)
            await button("Estilos de acompañamiento").tap()
            await button("Rumba").tap()
            await page.get_by_label("Usar 106 BPM en toda la canción").check()
            vary = page.get_by_label("Variar batería, bajo y guitarra en los compases pares")
            await vary.check()
            await button("Aplicar a esta parte").tap()
            await page.get_by_label("Volumen de bajo").fill("84")
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            first = house.store.rehearsal(house.song["id"])
            await bases()
            field = page.get_by_label("Nombre de la base")
            await field.fill("  Rumba  suave  ")
            await button("Guardar base").tap()
            await expect(button("Rumba suave")).to_have_attribute("aria-pressed", "true")
            await field.fill("rumba suave")
            await button("Guardar base").tap()
            await expect(page.locator(".sa-bases [role=alert]")).to_contain_text("Ya tienes")
            value = await page.evaluate("localStorage.getItem('atalaya.songs.bases')")
            assert house.song["id"] not in value and "privada" not in value and "bars" not in value
            assert len(json.loads(value)) == 1
            await button("Cerrar sin cambios").tap()
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            await bases()
            await button("Rumba suave").tap()
            await expect(vary).to_be_checked()
            await expect(page.get_by_label("Usar también los volúmenes de la base")).not_to_be_checked()
            await button("Escuchar estilo").tap()
            await expect(page.locator(".sa-audition strong")).to_have_text("C/E")
            assert house.store.rehearsal(song["id"])["rev"] == 0
            await button("Aplicar a esta parte").tap()
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            saved = house.store.rehearsal(song["id"])["arrangement"]
            part = saved["parts"][0]
            assert saved["bpm"] == 100 and part["levels"][1] == 65 and part["bars"] == [["C/E"]] * 4
            assert (
                part["style"] == "rumba" and part["vary"] and part["rows"] == first["arrangement"]["parts"][0]["rows"]
            )
            await expect(page.get_by_label("Acompañamiento en directo")).not_to_be_checked()
            await page.reload()
            await bases()
            await button("Rumba suave").tap()
            await page.get_by_label("Usar también los volúmenes de la base").check()
            await page.get_by_label("Usar 106 BPM en toda la canción").check()
            await button("Aplicar a esta parte").tap()
            await expect(page.get_by_label("Volumen de bajo")).to_have_value("84")
            await expect(page.get_by_label("Tempo en BPM", exact=True)).to_have_value("106")
            await button("Deshacer arreglo").tap()
            await expect(page.get_by_label("Volumen de bajo")).to_have_value("65")
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            await open_stage(page, house, song)
            await button("Acompañamiento").tap()
            await button("Mezclador").tap()
            mixer = page.locator(".sa-floating")
            picker = mixer.get_by_label("Estilo en directo")
            await picker.select_option("pop")
            await mixer.get_by_label("Volumen de bajo").fill("32")
            await picker.select_option(label="Rumba suave")
            await expect(picker).to_have_value("base/Rumba suave")
            await expect(mixer.get_by_label("Volumen de bajo")).to_have_value("32")
            await expect(mixer.locator(".sa-tempo-pad output")).to_have_text("100 BPM")
            await button("Restaurar mezcla").tap()
            await expect(picker).to_have_value("rumba")
            await button("Apagar acompañamiento").tap()
            assert house.store.rehearsal(song["id"])["arrangement"] == saved
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            await bases()
            await button("Quitar base Rumba suave").tap()
            await button("Confirmar quitar Rumba suave").tap()
            await expect(button("Rumba suave")).to_have_count(0)
            assert await page.evaluate("localStorage.getItem('atalaya.songs.bases') === null")
            assert house.store.rehearsal(house.song["id"]) == first
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 1180), ("webkit", 390)])
async def test_live_backing_remembers_real_rehearsal_but_respects_explicit_off(house, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 850}, has_touch=True, is_mobile=True, service_workers="block"
        )
        page.set_default_timeout(16000)
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url)
            live = page.get_by_label("Acompañamiento en directo")
            toggle = button("Acompañamiento")
            await page.get_by_label("Entrada de un compás").uncheck()
            await button("Silenciar escucha").tap()
            await button("Tocar").tap()
            await page.locator(".sa-beats [data-active=true]").first.wait_for()
            await expect(live).not_to_be_checked()
            await button("Recuperar volumen").tap()
            await expect(live).to_be_checked()
            await button("Parar").tap()
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            await open_stage(page, house, house.song)
            await expect(toggle).to_have_attribute("aria-pressed", "true")
            await expect(button("Tocar")).to_be_visible()
            await expect_closed(page, 1)  # Hash navigation leaves the closed rehearsal context in the log.
            await button("Tocar").tap()
            await page.locator(".sa-beats [data-active=true]").first.wait_for()
            await button("Mezclador").tap()
            if width > 800:
                await toggle.tap()
            else:
                await button("Apagar acompañamiento").tap()
            await expect(page.locator(".sa-transport,.sa-floating")).to_have_count(0)
            await expect(button("Ritmo")).to_have_count(0)
            await expect(page.locator(".sb-chord").first).to_be_visible()
            await expect_closed(page, 2)
            await page.goto(house.url)
            await expect(live).not_to_be_checked()
            await button("Tocar").tap()
            await page.locator(".sa-beats [data-active=true]").first.wait_for()
            await button("Parar").tap()
            await expect(live).not_to_be_checked()
            await open_stage(page, house, house.song)
            await expect(toggle).to_have_attribute("aria-pressed", "false")
            await expect(button("Tocar")).to_have_count(0)
            await toggle.tap()
            await button("Ritmo").tap()
            await page.get_by_role("radio", name="3/4", exact=True).tap()
            await button("Jazz en tres").tap()
            await button("Tocar en bucle").tap()
            await page.keyboard.press("Escape")
            await expect(page.get_by_role("dialog", name="Ritmo")).to_have_count(0)
            await expect(button("Parar base")).to_be_visible()
            await toggle.tap()
            await expect_closed(page, 4)
            await page.reload()
            await expect(toggle).to_have_attribute("aria-pressed", "false")
            await expect(page.locator(".sa-transport,.sa-floating")).to_have_count(0)
            assert await page.evaluate("contexts.length") == 0
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 390), ("webkit", 1180)])
async def test_hold_the_last_bar_and_change_tempo_on_the_same_clock(house, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 820}, has_touch=True, is_mobile=True, service_workers="block"
        )
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url)
            await page.get_by_label("Entrada de un compás").uncheck()
            await button("Tocar").tap()
            await button("Mezclador").tap()
            mixer = page.locator(".sa-floating")
            tempo = mixer.locator(".sa-tempo-pad output")
            await button("Un BPM más").tap()
            await expect(tempo).to_contain_text("101 BPM")
            await mixer.get_by_label("Estilo de ensayo").select_option("funk")
            await expect(tempo).to_have_text("101 BPM")
            await expect(mixer.locator(".sa-mix-pending")).to_have_count(0)
            await button("Cerrar mezclador").tap()
            await button("Parar").tap()
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            saved = house.store.rehearsal(house.song["id"])
            assert saved["arrangement"]["bpm"] == 101 and saved["arrangement"]["parts"][0]["style"] == "funk"
            await open_stage(page, house, house.song)
            hold = button("Repetir parte")
            await expect(hold).to_have_attribute("aria-pressed", "false")
            await hold.tap()
            await expect(page.locator(".sa-chord-line b")).to_have_text("D")
            await button("Tocar").tap()
            await button("Mezclador").tap()
            await expect(mixer.get_by_label("Estilo en directo")).to_have_value("funk")
            await button("Un BPM menos").tap()
            await expect(tempo).to_have_text("100 BPM")
            await page.wait_for_function("() => contexts.at(-1).currentTime > 3")
            requests = []
            page.on("request", lambda r: requests.append(r) if r.url.endswith("/arrangement") else None)
            await page.evaluate("window.originalPaper = document.querySelector('.sa-performance')")
            for w, h in [(844, 390), (390, 844), (1024, 768), (820, 1180), (1180, 820)]:
                await page.set_viewport_size({"width": w, "height": h})
                layout = ".sv-song" if w >= 700 else ".sl-now"
                await expect(page.locator(f"{layout} .sa-performance")).to_have_count(1)
                await expect(hold).to_have_attribute("aria-pressed", "true")
                await expect(tempo).to_have_text("100 BPM")
                await expect(mixer).to_be_in_viewport(ratio=0.98)
                await page.wait_for_function("""() => {
                    const stop = document.querySelector('.sa-play');
                    const box = stop.getBoundingClientRect();
                    return stop.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
                }""")
                await button("Parar").tap(trial=True)
                assert await page.evaluate("document.querySelector('.sa-performance') === originalPaper")
                if w == 844:
                    assert (await page.locator(".sa-score .sv-paper").bounding_box())["height"] >= 75
            assert not requests
            assert await page.evaluate("contexts.length === 2 && contexts[1].state === 'running'")
            await button("Restaurar mezcla").tap()
            await expect(tempo).to_contain_text("101 BPM")
            await button("Cerrar mezclador").tap()
            await hold.tap()
            await expect(page.locator(".sa-chord-line")).to_contain_text("Final")
            await button("Tocar").wait_for()
            await expect_closed(page, 2)
            assert house.store.rehearsal(house.song["id"]) == saved
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize("engine", ["webkit", "chromium"])
async def test_mixer_finishes_a_drag_in_the_part_where_it_started(house, engine):
    song = house.store.add(
        {
            "title": "Cambio de parte",
            "sections": [
                {
                    "kind": kind,
                    "name": name,
                    "lines": [{"text": str(i), "chords": [{"name": "C", "at": 0}]} for i in range(n)],
                }
                for kind, name, n in [("verse", "Salida", 1), ("chorus", "Llegada", 8)]
            ],
        }
    )
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": 1180, "height": 820}, has_touch=True, is_mobile=True, service_workers="block"
        )
        page.set_default_timeout(12000)
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            await page.get_by_label("Entrada de un compás").uncheck()
            await open_stage(page, house, song)
            await button("Acompañamiento").tap()
            await button("Mezclador").tap()
            mixer = page.locator(".sa-floating")
            bass = mixer.get_by_label("Volumen de bajo")
            label = mixer.locator(".sa-grab")
            box = await bass.bounding_box()
            y = box["y"] + box["height"] / 2
            await button("Tocar").tap()
            await page.mouse.move(box["x"] + box["width"] * 0.4, y)
            await page.mouse.down()
            await expect(label).to_contain_text("Salida")
            await expect(page.locator(".sa-chord small b")).to_contain_text("Llegada", timeout=10000)
            await page.mouse.move(box["x"] + box["width"] * 0.2, y)
            await expect(label).to_contain_text("Salida")
            assert int(await bass.input_value()) < 30
            await page.mouse.up()
            await expect(label).to_contain_text("Llegada")
            await expect(bass).to_have_value("65")
            await button("Parar").tap()
            await expect(label).to_contain_text("Salida")
            assert int(await bass.input_value()) < 30
            assert house.store.rehearsal(song["id"])["rev"] == 0
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 1180), ("webkit", 820)])
async def test_live_mixer_uses_the_rehearsal_but_never_writes_back(house, engine, width):
    song = house.store.add(
        {
            "title": "Prueba de sonido",
            "sections": [
                {"kind": kind, "lines": [{"text": str(i), "chords": [{"name": "C", "at": 0}]} for i in range(12)]}
                for kind in ("verse", "chorus")
            ],
        }
    )
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 900}, has_touch=True, is_mobile=True, service_workers="block"
        )
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url.replace(house.song["id"], song["id"]))
            await page.get_by_label("Entrada de un compás").uncheck()
            await button("Mezclador").click()
            mixer = page.locator(".sa-floating")
            bass = mixer.get_by_label("Volumen de bajo")
            await mixer.get_by_role("button", name="Bajo", exact=True).click()
            await bass.fill("81")
            await button("Cerrar mezclador").click()
            await expect(page.get_by_label("Volumen de bajo")).to_have_value("81")
            await expect(page.locator(".sa-status small")).to_have_text("Guardado")
            saved = house.store.rehearsal(song["id"])
            volume = page.get_by_label("Volumen de escucha", exact=True)
            await volume.fill("600")
            await expect(button("Subir volumen")).to_be_disabled()
            await button("Bajar volumen").click()
            await button("Silenciar escucha").click()
            await expect(volume).to_have_value("0")
            await button("Recuperar volumen").click()
            await expect(volume).to_have_value("575")
            requests = []
            page.on("request", lambda r: requests.append(r) if r.url.endswith("/arrangement") else None)
            await open_stage(page, house, song)
            assert not requests
            await expect(button("Acompañamiento")).to_have_attribute("aria-pressed", "false")
            await expect(page.locator(".sa-transport, .sr-open")).to_have_count(0)
            await button("Acompañamiento").tap()
            await expect(volume).to_have_value("575")
            assert len(requests) == 1
            await button("Tocar").click()
            await page.locator(".sa-beats [data-active=true]").first.wait_for()
            await expect(page.locator(".sa-chord-line strong")).to_have_text("D")
            await expect(page.locator(".sb-chord[aria-current]")).to_have_text("D")
            await button("Volver al 100 % de volumen").click()
            await expect(volume).to_have_value("100")
            await button("Mezclador").tap()
            await expect(bass).to_have_value("81")
            bounds = await button("Parar").bounding_box()
            assert (await mixer.bounding_box())["y"] >= bounds["y"] + bounds["height"]
            await bass.fill("28")
            await page.get_by_label("Aplicar cambios a toda la canción").check()
            style = mixer.get_by_label("Estilo en directo")
            await style.select_option("funk")
            await expect(style).to_have_value("funk")
            await expect(bass).to_have_value("28")
            await mixer.get_by_label("Volumen de guitarra").fill("41")
            await mixer.get_by_role("button", name="Guitarra", exact=True).tap()
            grip = button("Mover mezclador")
            start = await grip.bounding_box()
            await page.mouse.move(start["x"] + 20, start["y"] + 15)
            await page.mouse.down()
            await page.mouse.move(start["x"] - 87, start["y"] + 60, steps=4)
            await page.mouse.up()
            assert (await grip.bounding_box())["x"] < start["x"] - 85
            # Dropping over Stop moves the panel clear of the transport, even before a resize.
            moved = await grip.bounding_box()
            await page.mouse.move(moved["x"] + 20, moved["y"] + 15)
            await page.mouse.down()
            await page.mouse.move(bounds["x"], bounds["y"] + 10, steps=4)
            await page.mouse.up()
            await button("Parar").tap(trial=True)
            await page.set_viewport_size({"width": 760, "height": 720})
            await expect(mixer).to_be_in_viewport(ratio=0.99)
            await expect(button("Parar")).to_be_in_viewport()
            assert await page.evaluate("contexts.length === 1 && contexts[0].state === 'running'")
            await button("Cerrar mezclador").tap()
            await button("Parar").tap()
            await page.locator(".sb-section").last.locator(".sb-chord").first.tap()
            await button("Ampliar atril").tap()
            await button("Mezclador").tap()
            await expect(bass).to_have_value("65")
            await expect(mixer.get_by_label("Volumen de guitarra")).to_have_value("41")
            await expect(mixer.get_by_role("button", name="Guitarra", exact=True)).to_have_attribute(
                "aria-pressed", "true"
            )
            await expect(style).to_have_value("funk")
            await button("Restaurar mezcla").tap()
            await expect(style).to_have_value("")
            await expect(mixer.get_by_label("Volumen de guitarra")).to_have_value("66")
            await page.keyboard.press("Escape")
            await expect(mixer).to_have_count(0)
            await expect(button("Reducir atril")).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(button("Ampliar atril")).to_be_visible()
            # The standalone rhythm and the arrangement must never compete for the speaker.
            await button("Ritmo").click()
            await button("Tocar en bucle").click()
            await page.keyboard.press("Escape")
            await expect(page.get_by_role("dialog", name="Ritmo")).to_have_count(0)
            await expect(button("Parar base")).to_be_visible()
            await button("Tocar").click()
            await expect(button("Ritmo")).to_be_visible()
            await button("Parar").click()
            await expect_closed(page, 3)
            assert house.store.rehearsal(song["id"]) == saved
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 320), ("webkit", 390)])
async def test_switch_from_rehearsal_to_words_and_rotate_without_clipping(house, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        # With the editor in a side column, the window has to be wide enough
        # for that column to be wider than the full-width mobile editor.
        page = await browser.new_page(viewport={"width": 1440, "height": 820}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        if engine == "chromium":
            await page.add_init_script("""const supports = CSS.supports.bind(CSS);
                CSS.supports = (...args) => args[0] !== "field-sizing" && supports(...args);""")
        try:
            await page.goto(house.url + "/ensayo")
            await page.locator(".sa-desk").wait_for()
            if engine == "chromium":
                await page.add_style_tag(content=".se-block textarea {field-sizing: fixed}")
            await page.get_by_role("button", name="Editar canción", exact=True).click()
            await page.get_by_role("button", name="Duplicar sección", exact=True).click()
            field = page.locator(".se-block textarea").first
            line = "Una línea de prueba que ocupa varias líneas en una pantalla estrecha."
            text = f"{line} {line}\n{line} {line}"
            await field.fill(text)
            await page.evaluate("document.fonts.ready")
            wide = await field.evaluate("node => node.clientHeight")
            await page.set_viewport_size({"width": width, "height": 840})
            await page.wait_for_function(
                """wide => {
                    const area = document.querySelector('.se-block textarea');
                    return area.clientHeight > wide && area.clientHeight + 1 >= area.scrollHeight;
                }""",
                arg=wide,
            )
            await page.wait_for_function("() => document.documentElement.scrollWidth <= innerWidth", timeout=2500)
            assert await page.locator(".se-block-foot").last.evaluate("node => node.scrollWidth <= node.clientWidth")
            await expect(field).to_have_value(text)
            await page.set_viewport_size({"width": 1440, "height": 820})
            await page.wait_for_function(
                "wide => document.querySelector('.se-block textarea').clientHeight <= wide + 1", arg=wide
            )
            await page.get_by_role("button", name="Cerrar herramientas", exact=True).click()
            await page.locator(".sa-desk").wait_for()
            assert house.store.rehearsal(house.song["id"])["rev"] == 0
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 320), ("webkit", 390)])
async def test_practice_range_tempo_and_wav_are_independent(house, tmp_path, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 740}, is_mobile=True, has_touch=True, service_workers="block"
        )
        page.set_default_timeout(7000)
        await page.add_init_script(STUDIO + KEYBOARD)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url + "/ensayo")
            for label, value in [
                ("Compases de la parte", "4"),
                ("Acordes del compás 2", "C/E"),
                ("Acordes del compás 3", "C/G"),
            ]:
                field = page.get_by_label(label, exact=True)
                await field.fill(value)
                await field.press("Enter")
            await page.get_by_label("Compás del arreglo").select_option("6/8")
            await button("Doble de tempo").click()
            await button("Guardar").click()
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            saved = house.store.rehearsal(house.song["id"])
            await page.get_by_label("Entrada de un compás").uncheck()
            await button("Ajustar bucle").click()
            first = page.get_by_label("Primer compás del bucle")
            last = page.get_by_label("Último compás del bucle")
            await first.select_option("1")
            await last.select_option("2")
            await page.get_by_label("Subir el tempo en cada vuelta").check()
            speed = page.get_by_label("Tempo inicial en BPM")
            await expect(speed).to_have_value("160")
            await speed.fill("194")
            cue = page.locator(".sa-loop-cue")
            await expect(cue).to_contain_text("Compases 2–3")
            await expect(cue.locator("b")).to_have_text("194 → 200 BPM")
            await expect(page.locator(".sa-bars [data-loop]")).to_have_count(2)
            await expect(page.locator(".sa-chord-line strong")).to_have_text("C/E")
            await expect(page.locator(".sa-chord-line b")).to_have_text("C/G")
            await expect(button("Guardar")).to_be_disabled()
            assert await page.evaluate(
                """() => document.documentElement.scrollWidth <= innerWidth &&
                    [...document.querySelectorAll('.sa-loop-row, .sa-loop-cue, .sa-live, .sa-loop label')]
                    .every(el => el.scrollWidth <= el.clientWidth + 1)"""
            )
            await button("Tocar").click()
            await expect(first).to_be_disabled()
            await expect(page.locator(".sa-chord-line b")).to_have_text("C/E")
            await expect(cue).to_contain_text("Vuelta 2")
            await expect(cue.locator("b")).to_have_text("198 → 200 BPM")
            await expect(cue).to_contain_text("Vuelta 3")
            await expect(cue.locator("b")).to_have_text("200 BPM")
            await expect(page.locator(".sa-mark button")).to_have_count(0)
            await button("Parar").click()
            await expect(cue.locator("b")).to_have_text("194 → 200 BPM")
            await page.reload()
            await expect(cue.locator("b")).to_have_text("194 → 200 BPM")
            await expect(page.locator(".sa-chord-line strong")).to_have_text("C/E")
            await button("Ajustar bucle").click()
            async with page.expect_download() as downloading:
                await button("WAV").click()
            target = tmp_path / "practice.wav"
            await (await downloading.value).save_as(target)
            with wave.open(str(target), "rb") as wav:
                assert wav.getnframes() == 4 * round(wav.getframerate() * 120 / 200)
            await page.get_by_role("radio", name="Canción", exact=True).click()
            await expect(cue).to_have_count(0)
            await expect(page.locator(".sa-chord-line strong")).to_have_text("C")
            await page.get_by_role("radio", name="En bucle", exact=True).click()
            await first.select_option("3")
            await expect(last).to_have_value("3")
            await last.select_option("1")
            await expect(first).to_have_value("1")
            await expect(cue).to_contain_text("Compás 2")
            await expect(page.locator(".sa-chord-line b")).to_have_text("C/E")
            await button("Restablecer bucle").click()
            await expect(cue).to_have_count(0)
            await expect(first).to_have_value("0")
            await expect(last).to_have_value("3")
            await expect(button("Guardar")).to_be_disabled()
            assert house.store.rehearsal(house.song["id"]) == saved
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 320), ("webkit", 390)])
async def test_mobile_chord_display_and_comparison(house, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(
            viewport={"width": width, "height": 740},
            is_mobile=True,
            has_touch=True,
            color_scheme="dark" if width == 320 else "light",
            service_workers="block",
        )
        page.set_default_timeout(7000)
        await page.add_init_script(STUDIO)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url + "/ensayo")
            field = page.get_by_label("Acordes del compás 1", exact=True)
            await field.fill("F#m7/C# G#m7/B Dmaj7/F# Asus4")
            await field.press("Enter")
            await expect(page.locator(".sa-voicing b")).to_have_count(4)
            await expect(page.locator(".sa-chord-line strong")).to_have_text("F#m7/C#")
            await expect(page.locator(".sa-chord-line b")).to_have_text("G#m7/B")
            await button("Patrón de guitarra").click()
            await page.locator(".sa-steps .sr-grid button").first.click()
            await page.get_by_label("Entrada de un compás").uncheck()
            await expect(button("Tocar")).to_be_in_viewport()
            await button("Tocar").click()
            await expect(page.locator(".sa-voicing [data-current=true]")).to_have_text("G#m7/B")
            await expect(page.locator(".sa-chord-line strong")).to_have_text("G#m7/B")
            await button("Parar").click()
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            before_preview = house.store.rehearsal(house.song["id"])
            await button("Generar").click()
            dialog = page.get_by_role("dialog", name="Generar acompañamiento")
            await dialog.locator("textarea").fill("Guitarra y cuerdas")
            await button("Generar con IA").click()
            await expect(button("Escuchar A")).to_be_in_viewport()
            await expect(button("Escuchar B")).to_be_in_viewport()
            assert await page.evaluate(
                """() => document.documentElement.scrollWidth <= innerWidth &&
                    [...document.querySelectorAll('.sa-chord-line, .sa-voicing, .sa-take, .sa-steps')]
                    .every(el => el.scrollWidth <= el.clientWidth + 1)"""
            )
            await button("Ajustar").click()
            await expect(dialog.locator("textarea")).to_have_value("Guitarra y cuerdas")
            await button("Cerrar sin cambios").click()
            await expect(dialog).to_have_count(0)
            assert house.store.rehearsal(house.song["id"]) == before_preview
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize(("engine", "width"), [("chromium", 1140), ("webkit", 320)])
async def test_midi_chords_pulse_and_disconnect_are_local_until_accepted(house, engine, width):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(viewport={"width": width, "height": 800}, service_workers="block")
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script(STUDIO)
        await page.add_init_script(KEYBOARD)
        dialog = page.get_by_role("dialog", name="Piano MIDI")
        status = dialog.locator("[data-listening]")
        bars = dialog.get_by_role("listitem")

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        async def open_piano():
            await button("Piano MIDI").click()
            await expect(status).to_have_text("Escuchando las teclas")

        try:
            await page.goto(house.url + "/ensayo")
            await button("Guitarra").click()
            assert await page.evaluate("midi.requests") == []
            await open_piano()
            assert await page.evaluate("midi.requests") == [{"sysex": False}]
            await expect(dialog.get_by_label("Entrada MIDI")).to_have_value("go")
            await page.evaluate("other.chord(60,64,67); roland.key(60,95); roland.key(64,95); roland.key(67,95)")
            await expect(dialog.locator(".sa-midi-keys [data-on=true]")).to_have_count(3)
            await expect(bars).to_have_count(0)
            await page.evaluate("roland.plug(false); other.chord(60,64,67)")
            await expect(status).to_contain_text("desconectado")
            assert await page.evaluate("[roland.closes,other.opens]") == [1, 0]
            await page.evaluate("roland.plug(true)")
            await expect(status).to_have_text("Escuchando las teclas")
            await page.evaluate("roland.key(60,0); roland.key(64,0); roland.key(67,0); roland.chord(60,64)")
            await expect(dialog.locator(".sg-warn")).to_contain_text("No se ha añadido")
            await expect(bars).to_have_count(0)
            await page.evaluate("roland.chord(52,60,67); roland.chord(60,64,67,71); roland.chord(60,64,67)")
            await expect(bars).to_have_count(3)
            await button("Quitar último").click()
            await expect(bars).to_have_count(2)
            await page.keyboard.press("Control+z")
            await expect(dialog).to_be_visible()
            assert await page.evaluate(
                """() => document.documentElement.scrollWidth <= innerWidth &&
                    [...document.querySelectorAll('.sa-midi, .sa-midi-read, .sa-midi-bars, .sa-midi button')]
                    .every(el => el.scrollWidth <= el.clientWidth + 2)"""
            )
            await button("Añadir variación").click()
            await expect(dialog).to_have_count(0)
            await expect(page.locator(".sa-sequence button")).to_have_count(2)
            await expect(page.get_by_label("Acordes del compás 1", exact=True)).to_have_value("C/E")
            await expect(page.get_by_label("Acordes del compás 2", exact=True)).to_have_value("CΔ")
            await expect(button("Guitarra")).to_have_attribute("aria-pressed", "true")
            await expect(page.get_by_label("Nombre de la parte")).to_have_value("Estrofa 1 · MIDI")
            assert await page.evaluate("[roland.opens,roland.closes,other.opens]") == [2, 2, 0]
            await button("Deshacer arreglo").click()
            await expect(page.locator(".sa-sequence button")).to_have_count(1)
            await button("Rehacer arreglo").click()
            await open_piano()
            await dialog.get_by_role("radio", name="Pulso").click()
            await page.evaluate("""() => {
              for (let i=0; i<10; i++) {
                roland.key(60, i%4 ? 61 : 118, i*500);
                roland.key(64, 46, i*500+15);
                roland.key(60, 0, i*500+210);
                roland.key(64, 0, i*500+212);
              }
            }""")
            await expect(dialog.locator(".sa-midi-read")).to_contain_text("10 pulsos")
            await dialog.get_by_role("checkbox").check()
            await button("Usar 120 BPM").click()
            await expect(page.get_by_label("Tempo en BPM")).to_have_value("120")
            await expect(page.locator(".sa-rehearsal .se-head small")).to_have_text("Guardado")
            saved = house.store.rehearsal(house.song["id"])["arrangement"]
            original, variation = saved["parts"]
            assert saved["bpm"] == 120
            assert original["bars"] == [["C"]]
            assert variation["bars"] == [["C/E"], ["Cmaj7"]]
            assert variation["rows"][2] == "20101010"
            assert variation["on"] == original["on"] and original["on"][2]
            assert await page.evaluate("[roland.opens,roland.closes,streams.length,contexts.length]") == [3, 3, 0, 0]
            house.model.assert_not_awaited()
            assert not errors
        finally:
            await browser.close()


async def test_midi_denied_late_permission_hidden_tab_and_cancel(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(service_workers="block")
        page.set_default_timeout(7000)
        await page.add_init_script(KEYBOARD)
        dialog = page.get_by_role("dialog", name="Piano MIDI")
        status = dialog.locator("[data-listening]")
        piano = page.get_by_role("button", name="Piano MIDI")
        try:
            await page.goto(house.url + "/ensayo")
            await page.evaluate("midi.blocked = true")
            await piano.click()
            await expect(dialog.get_by_role("alert")).to_contain_text("permiso MIDI")
            await page.keyboard.press("Escape")
            await page.evaluate("midi.blocked = false; midi.slow = true")
            await piano.click()
            await expect(status).to_contain_text("Esperando permiso")
            await dialog.get_by_text("Cerrar sin cambios").click()
            await page.evaluate("midi.grant(); midi.slow = false")
            await page.evaluate("roland.plug(false); other.plug(false)")
            await piano.click()
            await expect(status).to_contain_text("Conecta el piano")
            await page.evaluate("roland.plug(true)")
            await expect(status).to_contain_text("Escuchando")
            await page.evaluate("roland.chord(60,64,67); window.dispatchEvent(new Event('pagehide'))")
            assert await page.evaluate("[roland.opens,roland.closes]") == [1, 1]
            await page.evaluate("roland.chord(60,64,67); window.dispatchEvent(new Event('pageshow'))")
            await expect(status).to_contain_text("Escuchando")
            await page.evaluate(
                """Object.defineProperty(document, 'hidden', {configurable: true, value: true});
                document.dispatchEvent(new Event('visibilitychange')); roland.chord(60,64,67)"""
            )
            assert await page.evaluate("[roland.opens,roland.closes]") == [2, 2]
            await page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
            await expect(status).to_contain_text("Escuchando")
            await page.evaluate("other.plug(true)")
            await dialog.get_by_label("Entrada MIDI").select_option("other")
            await expect(status).to_contain_text("Escuchando")
            await page.evaluate("roland.chord(60,64,67); other.chord(60,64,67)")
            await expect(dialog.get_by_role("listitem")).to_have_count(2)
            await dialog.get_by_text("Cerrar sin cambios").click()
            await expect(page.get_by_label("Compases de la parte")).to_have_value("1")
            await expect(page.get_by_role("button", name="Deshacer arreglo")).to_be_disabled()
            assert await page.evaluate("[roland.opens,roland.closes,other.opens,other.closes]") == [3, 3, 1, 1]
            await piano.click()
            await expect(status).to_contain_text("Escuchando")
            await page.evaluate("roland.chord(60,63,67)")
            await dialog.get_by_text("Sustituir los compases de la parte").click()
            await expect(page.get_by_label("Acordes del compás 1", exact=True)).to_have_value("Cm")
            await page.get_by_role("button", name="Deshacer arreglo").click()
            await expect(page.get_by_label("Acordes del compás 1", exact=True)).to_have_value("C")
            assert house.store.rehearsal(house.song["id"])["rev"] == 0
        finally:
            await browser.close()


async def test_midi_unsupported_keeps_manual_tempo_and_microphone(house):
    async with async_playwright() as pw:
        browser = await pw.webkit.launch()
        page = await browser.new_page(service_workers="block")
        await page.add_init_script('Object.defineProperty(navigator, "requestMIDIAccess", {value: undefined})')
        await page.add_init_script(STUDIO)
        try:
            await page.goto(house.url + "/ensayo")
            await page.locator(".sa-output summary").click()
            await expect(page.locator(".sa-output")).to_contain_text("compatible con Web MIDI")
            await expect(page.get_by_role("button", name="Piano MIDI")).to_have_count(0)
            await expect(page.get_by_role("button", name="Detectar", exact=True)).to_be_enabled()
            await page.get_by_role("button", name="Marcar", exact=True).click()
            await expect(page.locator(".sa-live")).to_contain_text("Sigue marcando")
            assert await page.evaluate("streams.length") == 0
        finally:
            await browser.close()


IPAD = """
Object.defineProperties(navigator, {
  platform: {value: "MacIntel"}, maxTouchPoints: {value: 5},
  requestMIDIAccess: {value: undefined, configurable: true},
  clipboard: {value: {writeText: async url => window.copied = url}}
});
"""


async def test_ipad_opens_only_the_ensayo_url_and_waits_for_the_latest_save(house):
    async with async_playwright() as pw:
        browser = await pw.webkit.launch()
        page = await browser.new_page(viewport={"width": 820, "height": 1180}, has_touch=True, service_workers="block")
        page.set_default_timeout(8000)
        await page.add_init_script(IPAD)
        await page.add_init_script("localStorage.setItem('atalaya.songs.rehearsalAuto','off')")
        piano = page.get_by_role("button", name="Piano MIDI")
        dialog = page.get_by_role("dialog", name="Piano MIDI")
        launch = dialog.get_by_role("link", name="Abrir ensayo en MIDIWeb")
        try:
            await page.goto(house.url.replace("#/", "?prueba=descartar#/") + "/ensayo")
            await piano.click()
            href = urlsplit(await launch.get_attribute("href"))
            assert (href.scheme, href.netloc) == ("midiweb", "open-url")
            assert parse_qs(href.query) == {"url": [house.url + "/ensayo"], "fullscreen": ["1"]}
            await dialog.get_by_text("Copiar enlace").click()
            assert await page.evaluate("window.copied") == house.url + "/ensayo"
            assert house.store.rehearsal(house.song["id"])["rev"] == 0
            await dialog.get_by_text("Volver al ensayo").click()
            await page.get_by_role("button", name="Añadir compás", exact=True).click()
            await piano.click()
            await expect(launch).to_have_count(0)
            await dialog.get_by_text("Guardar en Atalaya", exact=True).click()
            await expect(launch).to_be_visible()
            assert len(house.store.rehearsal(house.song["id"])["arrangement"]["parts"][0]["bars"]) == 2
            await page.evaluate("window.dispatchEvent(new Event('offline'))")
            await expect(launch).to_have_count(0)
            await expect(dialog).to_contain_text("Vuelve a conectarte")
            await page.evaluate("window.dispatchEvent(new Event('online'))")
            await expect(launch).to_be_visible()
            await page.set_viewport_size({"width": 320, "height": 760})
            assert await dialog.evaluate("node => node.scrollWidth <= node.clientWidth")
            await page.keyboard.press("Escape")
            await expect(piano).to_be_focused()
        finally:
            await browser.close()


async def test_ipad_bluetooth_setup_requires_a_tap_and_a_real_input_before_listening(house):
    async with async_playwright() as pw:
        browser = await pw.webkit.launch()
        page = await browser.new_page(viewport={"width": 820, "height": 1180}, has_touch=True, service_workers="block")
        page.set_default_timeout(8000)
        await page.add_init_script(
            IPAD
            + KEYBOARD
            + """
            roland.plug(false); other.name = "MIDIWeb In";
            window.midiweb = {bluetoothMIDIAvailable:true, calls:0, openBluetoothMIDI() {
                if (!navigator.userActivation.isActive) throw Error("missing user gesture");
                return ++this.calls > 1;
            }};
        """
        )
        dialog = page.get_by_role("dialog", name="Piano MIDI")
        pair = dialog.get_by_role("button", name="Conectar por Bluetooth")
        status = dialog.locator("[data-listening]")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            await page.goto(house.url + "/ensayo")
            await page.evaluate("midi.slow = true")
            await page.get_by_role("button", name="Piano MIDI").click()
            await expect(status).to_contain_text("Esperando permiso")
            await expect(pair).to_have_count(0)
            await page.evaluate("midi.grant()")
            await expect(pair).to_be_enabled()
            assert await page.evaluate("midiweb.calls") == 0
            await pair.click()
            await expect(dialog.get_by_role("alert")).to_contain_text("barra de MIDIWeb")
            await pair.click()
            await expect(dialog.get_by_role("alert")).to_have_count(0)
            await expect(status).to_have_attribute("data-listening", "false")
            assert await page.evaluate("other.opens") == 0
            await page.evaluate("roland.plug(true)")
            await expect(status).to_have_text("Escuchando las teclas")
            await expect(pair).to_have_count(0)
            await page.evaluate("roland.chord(60,64,67); roland.plug(false)")
            await expect(dialog.get_by_role("listitem")).to_have_count(1)
            await expect(status).to_contain_text("desconectado")
            await expect(pair).to_be_enabled()
            await dialog.get_by_text("Cerrar sin cambios").click()
            assert await page.evaluate("[midiweb.calls,roland.closes]") == [2, 1]
            assert house.store.rehearsal(house.song["id"])["rev"] == 0
            assert not errors
        finally:
            await browser.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
async def test_first_play_saves_the_proposed_arrangement_once_and_remembers_practice(house, engine):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(service_workers="block")
        page.set_default_timeout(7500)
        await page.add_init_script(STUDIO)
        writes = []
        page.on("request", lambda r: writes.append(r) if r.method == "PUT" and r.url.endswith("/arrangement") else None)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url + "/ensayo")
            status = page.locator(".sa-rehearsal header small")
            await expect(status).to_have_text("Se guardará al tocar o editar")
            await button("Generar").click()
            await page.get_by_role("radio", name="Local").click()
            await button("Generar dos propuestas").click()
            await button("Escuchar A").click()
            await expect(button("Parar A")).to_be_visible()
            await button("Cerrar sin cambios").click()
            assert not writes
            await button("Tocar").click()
            await expect(status).to_have_text("Guardado")
            await button("Parar").click()
            saved = house.store.rehearsal(house.song["id"])
            assert saved["rev"] == 1
            assert saved["arrangement"]["parts"][0]["bars"] == [["C"]]
            await page.reload()
            await expect(status).to_have_text("Guardado")
            await button("Tocar").click()
            await button("Parar").click()
            await expect(button("Guardar")).to_be_disabled()
            assert len(writes) == 1

            await button("Variación").click()
            await button("Añadir compás").click()
            await page.get_by_label("Nombre de la parte").fill("Pasaje")
            await page.get_by_label("Nombre de la parte").press("Enter")
            await button("Ajustar bucle").click()
            await page.get_by_label("Primer compás del bucle").select_option("1")
            await page.get_by_label("Subir el tempo en cada vuelta").check()
            await page.get_by_label("Incremento por vuelta").select_option("6")
            await expect(status).to_have_text("Guardado")
            await page.get_by_role("link", name="Volver a las canciones").click()
            await page.locator("a.sc-open").first.click()
            await expect(page.get_by_label("Nombre de la parte")).to_have_value("Pasaje")
            await expect(page.locator(".sa-loop-cue")).to_contain_text("Compás 2")
            await button("Ajustar bucle").click()
            await expect(page.get_by_label("Incremento por vuelta")).to_have_value("6")
            await button("Quitar compás").click()
            await expect(page.locator(".sa-loop-cue")).to_have_count(0)
            await expect(status).to_have_text("Guardado")
            # A different browser gets the same arrangement, without the local loop.
            other = await browser.new_page(service_workers="block")
            await other.goto(house.url + "/ensayo")
            await expect(other.locator(".sa-sequence button")).to_have_count(2)
            await expect(other.locator(".sa-part-name b").last).to_have_text("Pasaje")
            await expect(other.locator(".sa-loop-cue")).to_have_count(0)
            assert set(writes[-1].post_data_json) == {"rev", "arrangement"}
            assert "línea privada" not in writes[-1].post_data
            house.model.assert_not_awaited()
        finally:
            await browser.close()


async def test_autosave_serializes_edits_and_an_undo_during_a_slow_write(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(service_workers="block")
        page.set_default_timeout(7500)
        started = asyncio.Event()
        release = asyncio.Event()
        revisions = []

        async def hold_first(route):
            if route.request.method != "PUT":
                return await route.continue_()
            revisions.append(route.request.post_data_json["rev"])
            response = await route.fetch()
            if len(revisions) == 1:
                started.set()
                await release.wait()
            await route.fulfill(response=response)

        try:
            await page.goto(house.url + "/ensayo")
            status = page.locator(".sa-rehearsal header small")
            await page.get_by_role("button", name="Guardar", exact=True).click()
            await expect(status).to_have_text("Guardado")
            await page.route("**/arrangement", hold_first)
            add = page.get_by_role("button", name="Añadir compás")
            await add.click()
            await asyncio.wait_for(started.wait(), 5)
            await page.get_by_role("button", name="Deshacer arreglo").click()
            await expect(page.get_by_label("Compases de la parte")).to_have_value("1")
            await page.get_by_role("link", name="Volver a las canciones").click()
            assert revisions == [1]
            release.set()
            await page.locator("a.sc-open").first.click()
            await expect(status).to_have_text("Guardado")
            await expect(page.get_by_label("Compases de la parte")).to_have_value("1")
            assert revisions == [1, 2]
            assert house.store.rehearsal(house.song["id"])["rev"] == 3
            # A burst of changes needs a single PUT with the final value.
            await add.click()
            await add.click()
            await add.click()
            await expect(status).to_have_text("Guardado")
            assert revisions == [1, 2, 3]
            saved = house.store.rehearsal(house.song["id"])["arrangement"]
            assert len(saved["parts"][0]["bars"]) == 4
            await expect(page.get_by_role("alert")).to_have_count(0)
        finally:
            release.set()
            await browser.close()


async def test_autosave_after_leaving_while_offline_only_resumes_queued_edits(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(service_workers="block")
        page.set_default_timeout(7000)
        try:
            await page.goto(house.url + "/ensayo")
            await page.locator(".sa-desk").wait_for()
            await page.context.set_offline(True)
            await page.get_by_role("button", name="Añadir compás").click()
            await page.get_by_role("link", name="Volver a las canciones").click()
            assert house.store.rehearsal(house.song["id"])["rev"] == 0
            async with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/arrangement")):
                await page.context.set_offline(False)
            await page.locator("a.sc-open").first.click()
            status = page.locator(".sa-rehearsal header small")
            await expect(status).to_have_text("Guardado")
            await expect(page.get_by_label("Compases de la parte")).to_have_value("2")
            assert house.store.rehearsal(house.song["id"])["rev"] == 1
            await page.get_by_text("Opciones del arreglo", exact=True).click()
            await page.get_by_label("Guardar automáticamente en Atalaya").uncheck()
            await page.context.set_offline(True)
            await page.get_by_role("button", name="Añadir compás").click()
            await page.get_by_role("link", name="Volver a las canciones").click()
            await page.context.set_offline(False)
            await page.reload()
            await page.locator("a.sc-open").first.click()
            await expect(status).to_have_text("Borrador en este dispositivo")
            await expect(page.get_by_label("Compases de la parte")).to_have_value("3")
            assert house.store.rehearsal(house.song["id"])["rev"] == 1
        finally:
            await browser.close()


async def test_a_silent_loop_explains_the_selected_bars_and_zero_monitor_volume(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 320, "height": 720}, service_workers="block")
        await page.add_init_script(STUDIO)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            await page.goto(house.url + "/ensayo")
            await button("Añadir compás").click()
            field = page.get_by_label("Acordes del compás 2", exact=True)
            await field.fill("")
            await field.press("Enter")
            await button("Bajo").click()
            await button("Batería").click()
            await expect(button("Tocar")).to_be_enabled()
            await button("Ajustar bucle").click()
            await page.get_by_label("Primer compás del bucle").select_option("1")
            await expect(button("Tocar")).to_be_disabled()
            await expect(page.locator(".sa-desk .sg-warn")).to_contain_text("compases seleccionados")
            await button("Restablecer bucle").click()
            await expect(button("Tocar")).to_be_enabled()
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            saved = house.store.rehearsal(house.song["id"])
            volume = page.get_by_label("Volumen de escucha", exact=True)
            await volume.fill("0")
            await button("Tocar").click()
            await expect(volume).to_have_value("0")
            await button("Subir al 30 %").click()
            await expect(volume).to_have_value("30")
            await button("Parar").click()
            await expect(button("Guardar")).to_be_disabled()
            assert house.store.rehearsal(house.song["id"]) == saved
        finally:
            await browser.close()


async def test_offline_draft_preserves_the_other_edit_and_waits_for_a_decision(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        first, second = [await browser.new_page(service_workers="block") for _ in range(2)]
        try:
            for page in [first, second]:
                await page.goto(house.url + "/ensayo")
                await page.locator(".sa-desk").wait_for()
            await second.context.set_offline(True)
            await second.get_by_role("button", name="Añadir compás").click()
            await second.get_by_role("button", name="Guardar", exact=True).click()
            await expect(second.get_by_role("alert")).to_contain_text("Sin conexión")
            await first.get_by_role("button", name="Variación", exact=True).click()
            await first.get_by_role("button", name="Guardar", exact=True).click()
            await expect(first.locator(".sa-rehearsal .se-head small")).to_have_text("Guardado")
            await first.context.set_offline(True)
            await first.get_by_role("link", name="Volver a las canciones").click()
            await first.locator("a.sc-open").first.click()
            await expect(first.locator(".sa-sequence button")).to_have_count(2)
            await expect(first.locator(".sa-rehearsal .se-head small")).to_contain_text("Sin conexión")
            await second.context.set_offline(False)
            await second.evaluate("window.dispatchEvent(new Event('online'))")
            await expect(second.get_by_role("alert")).to_contain_text("otro dispositivo")
            await expect(second.get_by_label("Compases de la parte")).to_have_value("2")
            await second.get_by_role("button", name="Añadir compás").click()
            await second.reload()
            await expect(second.get_by_role("alert")).to_contain_text("otro dispositivo")
            await second.get_by_role("button", name="Abrir la guardada").click()
            await expect(second.locator(".sa-sequence button")).to_have_count(2)
            await second.get_by_role("button", name="Deshacer arreglo").click()
            await expect(second.get_by_label("Compases de la parte")).to_have_value("3")
            await expect(second.get_by_text("Guardado automático en pausa.", exact=False)).to_be_visible()
            await second.reload()
            await expect(second.get_by_text("Guardado automático en pausa.", exact=False)).to_be_visible()
            await expect(second.get_by_label("Compases de la parte")).to_have_value("3")
            assert house.store.rehearsal(house.song["id"])["rev"] == 1
        finally:
            await browser.close()


@pytest.mark.parametrize("suffix", ["", "/ensayo"])
async def test_offline_start_from_draft_and_saved_tab_survives_reconnecting_while_playing(house, suffix):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context()
        context.set_default_timeout(12000)
        await context.add_init_script(STUDIO)
        url = house.url + suffix
        try:
            page = await context.new_page()
            await page.goto(url)
            await page.locator(".sa-desk").wait_for()
            assert await page.evaluate(
                """async () => {
                    if (navigator.serviceWorker.controller) return true;
                    return new Promise(resolve => {
                      navigator.serviceWorker.addEventListener("controllerchange", () => resolve(true), { once: true });
                      setTimeout(() => resolve(false), 40000);
                    });
                }"""
            )
            await context.set_offline(True)
            await page.get_by_role("button", name="Añadir compás").click()
            await page.get_by_role("button", name="Cuerdas", exact=True).click()
            await page.close()
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(url)
            status = page.locator(".sa-rehearsal header small")
            await expect(status).to_contain_text("Sin conexión")
            await expect(page.get_by_label("Compases de la parte")).to_have_value("2")
            await expect(page.get_by_role("button", name="Cuerdas", exact=True)).to_have_attribute(
                "aria-pressed", "true"
            )
            await expect(page.get_by_text("Volver a importar las partes de la hoja")).to_have_count(0)
            await page.get_by_role("button", name="Añadir compás").click()
            await page.get_by_role("button", name="Tocar", exact=True).click()
            await expect(page.locator(".sa-beats [data-active=true]")).to_have_count(1)
            await context.set_offline(False)
            await expect(status).to_have_text("Guardado")
            await expect(page.get_by_role("link", name="Abrir la canción")).to_be_visible()
            await expect(page.get_by_role("button", name="Parar", exact=True)).to_be_visible()
            assert await page.evaluate("contexts.length === 1 && contexts[0].state === 'running'")
            assert house.store.rehearsal(house.song["id"])["rev"] == 1
            await page.get_by_role("button", name="Parar", exact=True).click()
            await expect(status).to_have_text("Guardado")
            assert await page.evaluate(
                """id => localStorage.getItem('atalaya.songs.rehearsal.' + id) === null &&
                   !sessionStorage.getItem('atalaya.songs.lastRehearsal').includes('línea privada')""",
                house.song["id"],
            )
            await context.set_offline(True)
            if not suffix:
                # HTTP can finish the save before the socket delivers the first house snapshot.
                await page.add_init_script("""{
                    const pending = [];
                    let hold = true;
                    window.WebSocket = class extends WebSocket {
                      constructor(...args) {
                        super(...args);
                        this.addEventListener("message", e => {
                          if (!hold) return;
                          e.stopImmediatePropagation();
                          pending.push([this, e.data]);
                        });
                      }
                    };
                    window.allowSnapshot = () => {
                      hold = false;
                      for (const [ws, data] of pending) ws.dispatchEvent(new MessageEvent("message", { data }));
                    };
                }""")
            await page.reload()
            await expect(status).to_have_text("Guardado · Sin conexión")
            await expect(page.get_by_label("Compases de la parte")).to_have_value("3")
            await context.set_offline(False)
            await expect(status).to_have_text("Guardado")
            if not suffix:
                await expect(page.get_by_text("Recuperando la hoja…", exact=False)).to_be_visible()
                await expect(page.get_by_role("link", name="Abrir la canción")).to_have_count(0)
                await expect(page.locator(".sa-desk")).to_be_visible()
                await page.evaluate("allowSnapshot()")
            await page.get_by_role("link", name="Abrir la canción").click()
            await expect(page.locator(".sa-score")).to_be_visible()
            assert not errors
        finally:
            await browser.close()


async def test_rehearsal_stages_an_update_and_reloads_once_when_safe(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page()
        page.set_default_timeout(12000)
        await page.add_init_script(STUDIO)
        await page.add_init_script("sessionStorage.opens = Number(sessionStorage.opens || 0) + 1")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        build = page.locator('meta[name="app-build"]')
        url = house.url + "/ensayo"
        try:
            await page.goto(url)
            await page.locator(".sa-desk").wait_for()
            await page.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=40000)
            original = await build.get_attribute("content")
            await page.get_by_role("button", name="Añadir compás").click()
            await page.get_by_label("Entrada de un compás").uncheck()
            await page.get_by_role("button", name="Tocar", exact=True).click()
            await expect(page.locator(".sa-beats [data-active=true]")).to_have_count(1)
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            before_offline = house.store.rehearsal(house.song["id"])["rev"]
            await page.context.set_offline(True)
            await page.get_by_role("button", name="Cuerdas", exact=True).click()
            await page.evaluate("""() => {
                window.swaps = 0;
                navigator.serviceWorker.addEventListener("controllerchange", () => window.swaps++);
                window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
            }""")
            house.release.old = original
            await page.context.set_offline(False)
            # The worker caches the entire app before it can take control.
            await page.wait_for_function("() => window.swaps === 1", timeout=45000)
            await expect(build).to_have_attribute("content", original)
            await expect(page.get_by_role("button", name="Parar", exact=True)).to_be_visible()
            assert await page.evaluate("contexts.length === 1 && contexts[0].state === 'running'")
            await page.get_by_role("button", name="Parar", exact=True).click()
            # A stopped rehearsal is still an editor. Let the deferred update try again.
            await page.wait_for_timeout(1200)
            await expect(build).to_have_attribute("content", original)
            await page.get_by_role("link", name="Volver a las canciones").click()
            await expect(build).to_have_attribute("content", house.release.new, timeout=10000)
            # The new document can have its meta tag before the app has bound the hash route.
            await page.locator("a.sc-open").first.wait_for()
            await page.goto(url)
            await expect(page.get_by_label("Compases de la parte")).to_have_value("2")
            await expect(page.get_by_role("button", name="Cuerdas", exact=True)).to_have_attribute(
                "aria-pressed", "true"
            )
            await page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            assert await page.evaluate("sessionStorage.opens") == "2"
            assert house.store.rehearsal(house.song["id"])["rev"] == before_offline + 1
            assert not errors
        finally:
            await browser.close()


async def test_generator_stays_local_after_going_offline_mid_prompt(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(service_workers="block")
        try:
            await page.goto(house.url + "/ensayo")
            await page.get_by_role("button", name="Generar", exact=True).click()
            dialog = page.get_by_role("dialog", name="Generar acompañamiento")
            await dialog.locator("textarea").fill("Cuerdas y guitarra")
            await page.context.set_offline(True)
            await expect(dialog.get_by_text("Intensidad", exact=True)).to_be_visible()
            await page.context.set_offline(False)
            await expect(dialog.get_by_role("radio", name="Local")).to_be_checked()
            await dialog.get_by_role("button", name="Generar dos propuestas").click()
            await dialog.get_by_role("button", name="Ajustar", exact=True).click()
            await dialog.get_by_role("radio", name="IA de Atalaya").click()
            await expect(dialog.locator("textarea")).to_have_value("Cuerdas y guitarra")
            house.model.assert_not_awaited()
        finally:
            await browser.close()


async def test_lost_save_reply_does_not_create_a_conflict_or_erase_another_tab(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(service_workers="block")
        page = await context.new_page()
        key = f"atalaya.songs.rehearsal.{house.song['id']}"
        path = f"**/api/songs/{house.song['id']}/arrangement"

        async def drop_answer(route):
            assert route.request.method == "PUT"
            assert (await route.fetch()).ok
            await route.abort()

        try:
            await page.goto(house.url + "/ensayo")
            await page.get_by_role("button", name="Añadir compás").click()
            await page.route(path, drop_answer, times=1)
            await page.get_by_role("button", name="Guardar", exact=True).click()
            await expect(page.get_by_role("alert")).to_contain_text("Sin conexión")
            assert house.store.rehearsal(house.song["id"])["rev"] == 1
            await page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            await expect(page.get_by_role("alert")).to_have_count(0)
            assert await page.evaluate("key => localStorage.getItem(key)", key) is None

            other = await context.new_page()
            await other.goto(house.url + "/ensayo")
            await other.locator(".sa-desk").wait_for()
            await page.get_by_role("button", name="Añadir compás").click()
            await other.get_by_role("button", name="Variación", exact=True).click()
            latest = await other.evaluate("key => localStorage.getItem(key)", key)
            await page.get_by_role("button", name="Guardar", exact=True).click()
            await expect(page.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            assert await other.evaluate("key => localStorage.getItem(key)", key) == latest
            await other.reload()
            await expect(other.get_by_role("alert")).to_contain_text("otro dispositivo")
            await other.get_by_role("button", name="Conservar mi borrador").click()
            await expect(other.locator(".sa-sequence button")).to_have_count(2)
            assert house.store.rehearsal(house.song["id"])["rev"] == 2
            await other.get_by_role("button", name="Guardar", exact=True).click()
            await expect(other.locator(".sa-rehearsal header small")).to_have_text("Guardado")
            assert house.store.rehearsal(house.song["id"])["rev"] == 3
        finally:
            await browser.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
async def test_edit_before_blur_can_save_and_survives_leaving_the_page(house, engine):
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        page = await browser.new_page(service_workers="block")
        page.set_default_timeout(7000)
        try:
            await page.goto(house.url + "/ensayo")
            save = page.get_by_role("button", name="Guardar", exact=True)
            status = page.locator(".sa-rehearsal .se-head small")
            await save.click()
            await expect(status).to_have_text("Guardado")
            field = page.get_by_label("Acordes del compás 1", exact=True)
            await field.fill("C/E")
            await expect(status).to_have_text("Editando…")
            await expect(save).to_be_enabled()
            await save.click()
            await expect(status).to_have_text("Guardado")
            assert house.store.rehearsal(house.song["id"])["arrangement"]["parts"][0]["bars"] == [["C/E"]]
            await field.fill("C7")
            await field.press("Escape")
            await expect(save).to_be_disabled()
            await expect(field).to_have_value("C/E")
            await page.get_by_label("Compases de la parte").fill("12")
            await page.evaluate("window.dispatchEvent(new Event('pagehide'))")
            await expect(page.locator(".sa-bars label")).to_have_count(12)
            await expect(status).to_have_text("Guardado")
            assert house.store.rehearsal(house.song["id"])["rev"] == 3
            await page.get_by_label("Nombre de la parte").fill("Pasaje")
            await page.reload()
            await expect(page.get_by_label("Nombre de la parte")).to_have_value("Pasaje")
            await expect(page.get_by_label("Compases de la parte")).to_have_value("12")
            await expect(status).to_have_text("Guardado")
            assert house.store.rehearsal(house.song["id"])["rev"] == 4
        finally:
            await browser.close()


async def test_roland_selection_is_explicit_remembered_and_stops_on_disconnect(house):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(service_workers="block")
        await page.add_init_script(
            STUDIO
            + """
            window.routes = [];
            window.ports = [{deviceId: "test-piano", kind: "audiooutput", label: "GO:PIANO Audio"}];
            MediaDevices.prototype.enumerateDevices = async () => window.ports;
            AudioContext.prototype.setSinkId = async function(id) { window.routes.push(id); };
            """
        )
        try:
            await page.goto(house.url + "/ensayo")
            await page.locator(".sa-output summary").click()
            await page.get_by_label("Salida de audio", exact=True).select_option("test-piano")
            await page.reload()
            await expect(page.locator(".sa-output summary")).to_contain_text("GO:PIANO Audio")
            assert await page.evaluate("routes.length===0 && streams.length===0")
            await page.get_by_role("button", name="Tocar", exact=True).click()
            await expect(page.locator(".sa-beats [data-active=true]")).to_have_count(1)
            assert await page.evaluate("routes") == ["test-piano"]
            # A slow scan when the device vanished must not win over a newer scan after reconnecting.
            await page.evaluate("""async () => {
                const pending = [], devices = navigator.mediaDevices;
                devices.enumerateDevices = () => new Promise(resolve => pending.push(resolve));
                devices.dispatchEvent(new Event('devicechange'));
                delete devices.enumerateDevices;
                devices.dispatchEvent(new Event('devicechange'));
                for (const resolve of pending) resolve([]);
            }""")
            await expect(page.get_by_role("button", name="Parar", exact=True)).to_be_visible()
            await expect(page.get_by_role("alert")).to_have_count(0)
            await page.evaluate("ports=[]; navigator.mediaDevices.dispatchEvent(new Event('devicechange'))")
            await expect(page.get_by_role("button", name="Tocar", exact=True)).to_be_visible()
            await expect(page.get_by_role("alert")).to_contain_text("desconectado")
            await expect_closed(page, 1)
            await page.evaluate(
                """ports=[{deviceId:"test-piano",kind:"audiooutput",label:"GO:PIANO Audio"}];
                window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))"""
            )
            await expect(page.locator(".sa-output summary")).to_contain_text("GO:PIANO Audio")
            await expect(page.get_by_role("alert")).to_have_count(0)
            await page.get_by_role("button", name="Generar", exact=True).click()
            await page.get_by_role("button", name="Generar con IA", exact=True).click()
            await page.get_by_role("button", name="Escuchar A", exact=True).click()
            await page.get_by_role("button", name="Parar A", exact=True).wait_for()
            await page.evaluate("ports=[]; navigator.mediaDevices.dispatchEvent(new Event('devicechange'))")
            await expect(page.get_by_role("button", name="Escuchar A", exact=True)).to_be_visible()
            await expect(page.get_by_role("dialog").get_by_role("alert")).to_contain_text("desconectado")
            await expect_closed(page, 2)
        finally:
            await browser.close()
