"""What Alexa asks through Home Assistant (the event atalaya_alexa): done, and said aloud on the right Echo."""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from atalaya_server import alexa_bridge
from atalaya_server.alexa_bridge import (
    DEFAULT_ECHO,
    Bridge,
    automatic_text,
    checkup_text,
    news_text,
    resumed_text,
    spending_text,
    wanted_text,
)
from atalaya_server.demo import DemoHub
from atalaya_server.esports import Esports
from atalaya_server.esports_brief import Briefing
from atalaya_server.tools import Toolbox
from atalaya_server.watching import Show

BEDROOM = "notify.echo_dot_dormitorio_speak"


@pytest.fixture
def hub(monkeypatch):
    hub = DemoHub()
    hub.said = []

    async def call_service(domain, service, target, data):
        if (domain, service) == ("notify", "send_message"):
            hub.said.append((target["entity_id"][0], data["message"]))

    monkeypatch.setattr(hub, "call_service", call_service)
    hub.states[BEDROOM] = {"s": "unknown", "a": {}}
    hub.states[DEFAULT_ECHO] = {"s": "unknown", "a": {}}
    return hub


@pytest.fixture
async def bridge(hub):
    toolbox = Toolbox(hub)
    bridge = Bridge(hub, toolbox)
    yield bridge
    await toolbox.sleep.stop()


async def ask(hub, data):
    """As Home Assistant does it: the event, then what was said."""
    hub.said.clear()
    hub.on_alexa(data)
    for _ in range(50):
        if hub.said:
            break
        await asyncio.sleep(0.01)
    return hub.said


async def test_the_event_is_answered_on_the_echo_that_was_spoken_to(hub, bridge):
    assert await ask(hub, {"accion": "mi_lista", "echo": BEDROOM}) == [(BEDROOM, "Tu lista está vacía.")]


async def test_an_unknown_echo_falls_back_to_the_living_room(hub, bridge):
    said = await ask(hub, {"accion": "mi_lista", "echo": "notify.no_existe"})
    assert said[0][0] == DEFAULT_ECHO
    said = await ask(hub, {"accion": "mi_lista"})
    assert said[0][0] == DEFAULT_ECHO


async def test_an_unknown_action_is_said_not_ignored(hub, bridge):
    assert await ask(hub, {"accion": "bailar"}) == [(DEFAULT_ECHO, "No sé hacer eso todavía.")]


async def test_a_failure_is_said_too(hub, bridge, monkeypatch):
    async def broken(_data):
        raise RuntimeError("boom")

    bridge.actions["mi_lista"] = broken
    said = await ask(hub, {"accion": "mi_lista"})
    assert said == [(DEFAULT_ECHO, "No he podido hacerlo: algo ha fallado en Atalaya.")]


async def test_the_list_is_read_newest_first(hub, bridge):
    for i, title in enumerate(["Severance", "Andor", "Dark", "Fargo", "Shogun", "Slow Horses", "Blue Eye Samurai"]):
        bridge.toolbox.watching.want({"title": title}, now=1000.0 + i)
    said = await ask(hub, {"accion": "mi_lista"})
    assert said[0][1] == "En tu lista hay 7 títulos: Blue Eye Samurai, Slow Horses, Shogun, Fargo y Dark, y 2 más."


async def test_the_sleep_timer_is_set_and_cancelled(hub, bridge):
    assert (await ask(hub, {"accion": "tele_dormir", "minutos": 30}))[0][1] == "La tele ya está apagada."
    hub.states["media_player.tv_salon"]["s"] = "on"
    said = await ask(hub, {"accion": "tele_dormir", "minutos": 30})
    assert said[0][1].startswith("La tele se apagará a las ")
    assert len(bridge.toolbox.sleep.timers) == 1
    assert (await ask(hub, {"accion": "tele_dormir_cancelar"}))[0][1].startswith("Quito el temporizador")
    assert bridge.toolbox.sleep.timers == {}
    assert (await ask(hub, {"accion": "tele_dormir_cancelar"}))[0][1] == "La tele no tenía temporizador."


async def test_the_sleep_timer_needs_its_minutes(hub, bridge):
    assert (await ask(hub, {"accion": "tele_dormir"}))[0][1] == "Dime en cuántos minutos apago la tele."
    assert (await ask(hub, {"accion": "tele_dormir", "minutos": 999}))[0][1].startswith("El temporizador va de 1")


async def test_nothing_to_resume_is_said(hub, bridge):
    bridge.toolbox.watching.shows.clear()
    assert (await ask(hub, {"accion": "seguir_viendo"}))[0][1] == "No tengo nada en Seguir viendo."


async def test_what_is_not_there_says_so(hub, bridge):
    assert (await ask(hub, {"accion": "revisar_casa"}))[0][1] == "La revisión de la casa no está disponible."
    assert (await ask(hub, {"accion": "esports"}))[0][1] == "No hay ningún PC conectado a la tele."
    assert (await ask(hub, {"accion": "pc_volver"}))[0][1] == "No hay ningún PC conectado a la tele."


async def test_the_checkup_runs_fresh(hub, bridge):
    class Checkup:
        async def run(self, fresh=False):
            assert fresh
            return {"areas": []}

    bridge.checkup = Checkup()
    assert (await ask(hub, {"accion": "revisar_casa"}))[0][1] == "Todo en orden en casa: no hay nada que arreglar."


async def test_automatic_mode_hands_the_house_back(hub, bridge):
    assert (await ask(hub, {"accion": "modo_automatico"}))[0][1] == "El modo automático no está disponible."

    class Autopilot:
        actors: list[str] = []

        async def resume(self, actor):
            self.actors.append(actor)
            return {"resumed": ["climate_manual", "climate_pause", "lights"], "auto": True, "items": []}

    bridge.autopilot = Autopilot()
    said = (await ask(hub, {"accion": "modo_automatico"}))[0][1]
    assert said == "Vuelven a automático el clima y las luces."
    assert bridge.autopilot.actors == ["Alexa"]


class FakePcs:
    paired = {"pc1": object()}

    def __init__(self):
        self.watched = []

    async def watch(self, pc_id, url, actor, *, shield):
        assert shield is True
        self.watched.append((pc_id, url))


class FakeEsports(Esports):
    async def past(self, key):
        if key != "sc2":
            return {"items": []}
        return {
            "items": [
                {"name": "ESL SC2", "title": "Semifinales", "start": 20, "url": "https://twitch.tv/videos/2"},
                {"name": "WardiTV", "title": "Clasificatorio", "start": 10, "url": "https://youtube.com/watch?v=x"},
            ]
        }

    async def live(self, key):
        if key != "lol":
            return {"items": []}
        return {
            "name": "League of Legends",
            "items": [
                {"name": "lec", "url": "https://twitch.tv/lec", "live": True},
                {"name": "caedrel", "url": "https://twitch.tv/caedrel", "live": None},
            ],
        }


async def test_esports_puts_the_first_live_stream_on_the_pc(hub, bridge):
    bridge.pcs, bridge.esports = FakePcs(), FakeEsports()
    said = await ask(hub, {"accion": "esports"})
    assert said[0][1] == "Pongo en la tele el directo de lec."
    assert bridge.pcs.watched == [("pc1", "https://twitch.tv/lec")]
    assert (await ask(hub, {"accion": "esports", "juego": "ajedrez"}))[0][
        1
    ] == "Ahora no hay nada de Ajedrez en directo."


async def test_the_last_broadcast_is_put_on_without_saying_what_happened(hub, bridge):
    bridge.pcs, bridge.esports = FakePcs(), FakeEsports()
    said = await ask(hub, {"accion": "esports_repeticion"})
    assert said[0][1] == "Pongo en la tele la última emisión de ESL SC2."
    assert bridge.pcs.watched == [("pc1", "https://twitch.tv/videos/2")]
    none = await ask(hub, {"accion": "esports_repeticion", "juego": "lol"})
    assert none[0][1] == "No encuentro emisiones anteriores de League of Legends."


async def test_esports_are_briefed_and_the_match_on_air_is_put_on(hub, bridge, tmp_path):
    madrid = ZoneInfo("Europe/Madrid")
    now = datetime(2026, 12, 12, 18, 30, tzinfo=madrid).timestamp()
    briefing = Briefing(None, tmp_path, lambda: madrid, clock=lambda: now)
    bridge.briefing = briefing
    assert (await ask(hub, {"accion": "esports_briefing"}))[0][1] == "Todavía no tengo el resumen de esports de hoy."
    start = int(now - 1800)
    briefing.briefs["lol"] = {
        "at": int(now - 3600),
        "spoken": "Hoy se juega la final de la Superliga.",
        "matches": [
            {
                "start": start,
                "until": start + 4 * 3600,
                "a": "Movistar KOI",
                "b": "Team Heretics",
                "title": None,
                "event": "Superliga",
                "stage": "Final",
                "channel": "https://twitch.tv/lvpes",
                "big": True,
                "followed": True,
            }
        ],
        "results": [{"date": "2026-12-11", "a": "G2 Esports", "b": "Fnatic", "score": "2-1", "winner": "a"}],
    }
    assert (await ask(hub, {"accion": "esports_briefing"}))[0][1] == (
        "League of Legends: Hoy se juega la final de la Superliga."
    )
    assert (await ask(hub, {"accion": "esports_hoy", "juego": "lol"}))[0][1] == (
        "De League of Legends, hoy a las 18:00, Movistar KOI contra Team Heretics, final de Superliga."
    )
    assert (await ask(hub, {"accion": "esports_resultados"}))[0][1] == (
        "De League of Legends: G2 Esports ganó a Fnatic por 2 a 1."
    )
    assert (await ask(hub, {"accion": "esports_hoy", "juego": "ajedrez"}))[0][1] == (
        "Todavía no tengo el resumen de Ajedrez."
    )
    bridge.pcs, bridge.esports = FakePcs(), FakeEsports()
    assert (await ask(hub, {"accion": "esports"}))[0][1] == "Pongo en la tele Movistar KOI contra Team Heretics."
    assert bridge.pcs.watched == [("pc1", "https://twitch.tv/lvpes")]


# -- the sentences ---------------------------------------------------------------------------------


def test_what_was_resumed_is_said_like_the_card():
    show = Show(id="x", app="Disney+", name="The Bear", season=2, episode=3)
    assert resumed_text(show, "episode") == "Pongo The Bear, temporada 2, episodio 3."
    show.position, show.duration = 1790.0, 1800.0
    assert resumed_text(show, "episode") == "Pongo The Bear, lo que sigue al episodio 3 de la temporada 2."
    assert resumed_text(show, "app") == "Abro Disney+ con The Bear; elige el episodio en la tele."
    assert resumed_text(show, None) == "No sé abrir The Bear en el Apple TV."


def test_what_automatic_mode_gave_back_is_said():
    assert automatic_text({"resumed": [], "auto": True}) == "Ya estaba todo en automático."
    assert automatic_text({"resumed": ["blind"], "auto": True}) == "Vuelve a automático la persiana."
    said = automatic_text({"resumed": ["boost", "aircon", "cinema"], "auto": False})
    assert said == (
        "Vuelven a automático los empujones de clima, el aire y el modo cine. Algo sigue en manual; míralo en Atalaya."
    )


def test_the_list_sentences():
    assert wanted_text([]) == "Tu lista está vacía."
    assert wanted_text([{"title": "Dark"}]) == "En tu lista solo hay Dark."
    assert wanted_text([{"title": "Dark"}, {"title": "Andor"}]) == "En tu lista hay 2 títulos: Dark y Andor."


def test_the_news_of_followed_series():
    assert news_text([]) == "No sigues ninguna serie todavía."
    assert news_text([{"title": "Andor", "fresh": False}]) == "No hay episodios nuevos de las series que sigues."
    fresh = {"title": "Andor", "fresh": True, "latest": {"season": 2, "episode": 4}}
    assert news_text([fresh]) == "Hay episodio nuevo de Andor (temporada 2, episodio 4)."
    others = [{"title": t, "fresh": True} for t in ("Dark", "Fargo", "Shogun")]
    assert (
        news_text([fresh, *others])
        == "Hay episodios nuevos de Andor (temporada 2, episodio 4), Dark y Fargo, y de 1 más."
    )


def test_the_checkup_says_the_worst_first():
    report = {
        "areas": [
            {"findings": [{"code": "updates", "level": "info", "n": 3}]},
            {"findings": [{"code": "battery_low", "level": "warn", "n": 1, "items": [{"name": "Sensor entrada"}]}]},
            {
                "findings": [
                    {
                        "code": "device_offline",
                        "level": "bad",
                        "n": 2,
                        "items": [{"name": "Echo"}, {"name": "Persiana"}],
                    }
                ]
            },
        ]
    }
    assert checkup_text(report) == (
        "La revisión encuentra 2 cosas: 2 dispositivos que no responden (Echo y Persiana) "
        "y una pila baja (Sensor entrada). Lo primero es urgente."
    )
    one = {"areas": [{"findings": [{"code": "automation_off", "level": "warn", "n": 4}]}]}
    assert checkup_text(one) == "La revisión encuentra una cosa: 4 automatizaciones desactivadas."


NOW = datetime(2026, 12, 11, 12, 0, tzinfo=ZoneInfo("Europe/Madrid"))  # day 11: 10.5 days done of 31


def report_of(per_day, terms=None):
    days = [f"2026-11-{d:02d}" for d in range(1, 31)] + [f"2026-12-{d:02d}" for d in range(1, 12)]
    return {"days": days, "price_per_kwh": 0.2, "power_terms": terms, "consumers": [{"kwh": [per_day] * len(days)}]}


def test_the_spending_measured_only():
    # 11 days at 2 kWh = 22 kWh at 0.20 = 4.40 €; heading: 22 + 2 × 20.5 = 63 kWh = 12.60 €.
    assert spending_text(report_of(2.0), None, NOW) == (
        "Este mes, lo que mide Atalaya va por unos 4 euros de luz, camino de 13 euros."
    )


def test_the_spending_of_the_whole_house_from_the_bill():
    terms = {"price": 0.2, "kwh_per_day": 10.0, "fixed_per_day": 0.5}
    # base 8 kWh a day unmeasured: (8 × 10.5 + 22) × 0.2 + 0.5 × 10.5 = 26.45; (8 × 31 + 22 + 41) × 0.2 + 15.5 = 77.7
    report = report_of(2.0, terms)
    report["house"] = {"power": {"rest": [8.0] * (len(report["days"]) - 1), "rest_day": 8.0, "day": 10.0}}
    text = spending_text(report, None, NOW)
    assert text == "Este mes llevas unos 26 euros de luz; a este ritmo, unos 78 euros a fin de mes."


def test_the_spending_adds_the_gas_when_it_is_known():
    report = report_of(2.0)
    gas = {"price_per_kwh": 0.1, "fixed_per_day": 0.0, "rate": 1.0, "kwh": [10.0] * len(report["days"])}
    assert spending_text(report, gas, NOW).endswith("De gas, unos 11 euros, camino de 32 euros.")


def test_no_spending_yet():
    assert spending_text({"days": []}, None, NOW) == "Todavía no tengo datos de gasto."
    assert spending_text(report_of(0.0), None, NOW) == "Todavía no tengo datos de gasto de este mes."


def test_every_checkup_code_has_words():
    from atalaya_server import checkup

    source = checkup.__file__
    import re
    from pathlib import Path

    codes = set(re.findall(r'Finding\("[a-z_]+", "([a-z_]+)"', Path(source).read_text()))
    assert codes <= set(alexa_bridge.FINDINGS)


async def test_scene_activity_has_a_delivery_outcome_without_echo_or_text(hub, bridge, monkeypatch):
    await ask(hub, {"accion": "mi_lista", "echo": BEDROOM})
    trace = bridge.recent[-1]
    assert set(trace) == {"at", "status", "delivery", "ms"}
    assert trace["status"] == "answered" and trace["delivery"] == "notify"

    async def offline(*_args):
        raise RuntimeError("offline")

    monkeypatch.setattr(hub, "call_service", offline)
    await bridge.handle({"accion": "mi_lista", "echo": BEDROOM})
    assert bridge.recent[-1]["delivery"] == "failed"
    await bridge.stop()
    assert hub.on_alexa is None
