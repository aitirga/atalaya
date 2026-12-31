"""Opt-in browser checks for Ensayo (just probar-ensayo). Never open a real mic or play through a speaker."""

import json
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from atalaya_server import songs
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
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
    app = create_app(DemoHub(), static_dir=WEB, language="es")
    model = AsyncMock(
        return_value={
            "a": {"guitar": "20101011", "strings": "10000000", "stroke": "pick"},
            "b": {"guitar": "20010101", "strings": "10001000", "stroke": "strum"},
        }
    )
    assistant = SimpleNamespace(enabled=True, structured=model, budget=Mock())
    store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB)
    song = store.add(
        {
            "title": "Ejercicio privado",
            "sections": [{"kind": "verse", "lines": [{"text": "línea privada", "chords": [{"name": "C", "at": 0}]}]}],
        }
    )
    client = await aiohttp_client(app)
    url = f"{client.make_url('/')}#/casa/tools/canciones/{song['id']}"
    return SimpleNamespace(url=url, model=model, store=store, song=song)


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
            await radio("Ensayo").click()
            await page.locator(".sa-desk").wait_for()
            assert page.url.endswith("/ensayo")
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
            await radio("Letra").click()
            await radio("Ensayo").click()
            await expect(page.locator(".sa-sequence button")).to_have_count(3)
            assert kept()["rev"] == 0
            await button("Generar").click()
            dialog = page.get_by_role("dialog", name="Generar acompañamiento")
            await dialog.locator("textarea").fill("Rasgueo ligero, cuerdas suaves")
            await button("Generar con IA").click()
            await button("Escuchar A").click()
            await button("Parar A").wait_for()
            await button("Escuchar B").click()
            await button("Parar B").wait_for()
            assert kept()["rev"] == 0
            sent = json.loads(house.model.await_args.args[1])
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
            await expect_closed(page, 2)
            await page.reload()
            await expect(page.locator(".sa-sequence button")).to_have_count(4)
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
            await radio("Acordes").click()
            await button("Ritmo").wait_for()
            await expect_closed(page, 3)
            assert not errors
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
            await second.context.set_offline(False)
            await second.reload()
            await expect(second.get_by_role("alert")).to_contain_text("otro dispositivo")
            await expect(second.get_by_label("Compases de la parte")).to_have_value("2")
            await second.get_by_role("button", name="Añadir compás").click()
            await second.reload()
            await expect(second.get_by_role("alert")).to_contain_text("otro dispositivo")
            await second.get_by_role("button", name="Abrir la guardada").click()
            await expect(second.locator(".sa-sequence button")).to_have_count(2)
            await second.get_by_role("button", name="Deshacer arreglo").click()
            await expect(second.get_by_label("Compases de la parte")).to_have_value("3")
            assert house.store.rehearsal(house.song["id"])["rev"] == 1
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
            await page.evaluate("ports=[]; navigator.mediaDevices.dispatchEvent(new Event('devicechange'))")
            await expect(page.get_by_role("button", name="Tocar", exact=True)).to_be_visible()
            await expect_closed(page, 1)
        finally:
            await browser.close()
