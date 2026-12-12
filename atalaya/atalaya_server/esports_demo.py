"""An invented day of esports for the demo house, in the shape the model answers with (esports_brief.py)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def answers(local: datetime) -> dict[str, dict[str, Any]]:
    """One answer per game, around `local` (now, in the house's time): something on, something coming."""

    def at(days: int, hour: int, minute: int = 0) -> str:
        return (local + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()

    def on(days: int) -> str:
        return (local.date() + timedelta(days=days)).isoformat()

    def match(start: str, a: str, b: str, event: str, stage: str, form: str, channel: str, big: bool = False) -> Any:
        versus = {"a": a, "b": b, "title": None}
        return {
            "start": start,
            **versus,
            "event": event,
            "stage": stage,
            "format": form,
            "channel": channel,
            "big": big,
        }

    def rounds(start: str, title: str, event: str, stage: str, form: str, channel: str, big: bool = False) -> Any:
        versus = {"a": None, "b": None, "title": title}
        return {
            "start": start,
            **versus,
            "event": event,
            "stage": stage,
            "format": form,
            "channel": channel,
            "big": big,
        }

    def event(name: str, stage: str | None, start: str, end: str, place: str, tier: str, **more: Any) -> Any:
        base = {"name": name, "stage": stage, "start": start, "end": end, "place": place, "tier": tier}
        return {**base, "prize": None, "channel": None, "url": None, "note": None, **more}

    def result(day: str, a: str, b: str, score: str, winner: str, event: str, stage: str, seen: Any = None) -> Any:
        row = {"date": day, "a": a, "b": b, "score": score, "winner": winner, "event": event, "stage": stage}
        return {**row, "broadcast": seen}  # one of the demo's past broadcasts (esports.DemoEsports), or None

    def story(title: str, text: str, url: str | None = None, spoiler: bool = False) -> Any:
        return {"title": title, "text": text, "url": url, "spoiler": spoiler}

    started = max(0, local.hour - 1)  # a final that began an hour ago: something is on whenever the demo is opened
    later = min(23, local.hour + 2)
    lck, lvp, esl, fide = "youtube.com/@lolesports", "twitch.tv/lvpes", "twitch.tv/esl_sc2", "youtube.com/@chess"
    return {
        "lol": {
            "headline": "Movistar KOI y Heretics se juegan la Superliga a cinco mapas",
            "summary": (
                "Hoy se decide la Superliga: Movistar KOI y Team Heretics juegan la final al mejor de cinco. En "
                "Corea, T1 y Gen.G abren mañana las semifinales de la KeSPA Cup, y el parche 26.24 deja fuera del "
                "meta a los tiradores de escalado."
            ),
            "recap": (
                "Movistar KOI llega invicto a la final tras barrer 3-0 a GIANTX Pride. G2 cerró su pretemporada "
                "ganando 2-1 a Fnatic, y Gen.G necesitó los cinco mapas para eliminar a KT Rolster en la KeSPA Cup."
            ),
            "spoken": (
                "Hoy Movistar KOI juega la final de la Superliga contra Team Heretics, al mejor de cinco. "
                "Además, T1 y Gen.G abren las semifinales de la KeSPA Cup."
            ),
            "matches": [
                match(
                    at(0, started),
                    "Movistar KOI",
                    "Team Heretics",
                    "Superliga",
                    "Final",
                    "Bo5",
                    lvp,
                    True,
                ),
                match(at(1, 9), "T1", "Gen.G", "KeSPA Cup", "Semifinal", "Bo5", lck, True),
                match(at(1, 12), "Hanwha Life", "Dplus KIA", "KeSPA Cup", "Semifinal", "Bo5", lck),
                match(at(3, 9), "T1", "Hanwha Life", "KeSPA Cup", "Final", "Bo5", lck),
                match(at(5, 18), "G2 Esports", "Karmine Corp", "LEC Winter", "Jornada 1", "Bo3", "twitch.tv/lec"),
            ],
            "events": [
                event(
                    "Superliga · Final",
                    "Final",
                    on(-1),
                    on(0),
                    "Madrid",
                    "major",
                    prize="100 k€",
                    channel=lvp,
                    url="lvp.global",
                    note="El último título del año en España, a cinco mapas.",
                ),
                event(
                    "KeSPA Cup",
                    "Semifinales",
                    on(-4),
                    on(3),
                    "Seúl",
                    "major",
                    prize="140 k$",
                    channel=lck,
                    note="La primera copa con las plantillas nuevas de la LCK.",
                ),
                event(
                    "LEC Winter", None, on(5), on(48), "Berlín", "top", channel="twitch.tv/lec", url="lolesports.com"
                ),
            ],
            "results": [
                result(on(-1), "G2 Esports", "Fnatic", "2-1", "a", "Red Bull League of Its Own", "Exhibición"),
                result(on(-1), "Movistar KOI", "GIANTX Pride", "3-0", "a", "Superliga", "Semifinal", "p1"),
                result(on(-2), "Gen.G", "KT Rolster", "3-2", "a", "KeSPA Cup", "Cuartos", "p2"),
            ],
            "news": [
                story(
                    "El parche 26.24 retoca a los tiradores",
                    "Menos escalado para Jinx y Zeri y un Barón que aparece un minuto antes: partidas más cortas.",
                    "leagueoflegends.com",
                ),
                story("Caps renueva con G2 hasta 2029", "El danés seguirá en la calle central tres temporadas más."),
                story(
                    "Gen.G sobrevive a KT en cinco mapas",
                    "Remontó un 1-2 en los cuartos de la KeSPA Cup con un Chovy decisivo en el quinto.",
                    spoiler=True,
                ),
            ],
        },
        "chess": {
            "headline": "El Mundial de Rápidas se decide hoy en Doha",
            "summary": (
                "Tercera y última jornada del Mundial de Rápidas en Doha: hoy se juegan las rondas 10 a 13 y sale "
                "el campeón. Pasado mañana empieza el Blitz, y Carlsen y Nakamura se ven en la final del Speed "
                "Chess Championship."
            ),
            "spoken": (
                "Hoy termina el Mundial de Rápidas, con las rondas diez a trece. Pasado mañana empieza el Blitz."
            ),
            "recap": (
                "Carlsen y Nakamura lideran con 7 de 9 después de hacer tablas con Firouzja. Gukesh se queda a un "
                "punto tras perder con Abdusattorov en la octava ronda."
            ),
            "matches": [
                rounds(at(0, later), "Rondas 10 a 13", "Mundial de Rápidas", "Día 3", "Rápidas", fide, True),
                match(
                    at(2, 13),
                    "Magnus Carlsen",
                    "Hikaru Nakamura",
                    "Speed Chess Championship",
                    "Final",
                    "Blitz",
                    "twitch.tv/chess",
                ),
                rounds(at(2, 16), "Rondas 1 a 12", "Mundial de Blitz", "Día 1", "Blitz", fide),
            ],
            "events": [
                event(
                    "Mundial de Rápidas y Blitz",
                    "Rápidas · día 3 de 3",
                    on(-2),
                    on(3),
                    "Doha",
                    "top",
                    prize="1 M$",
                    channel=fide,
                    url="fide.com",
                    note="Los dos títulos más rápidos del año, en seis días.",
                ),
                event("Tata Steel Chess", None, on(18), on(33), "Wijk aan Zee", "major", url="tatasteelchess.com"),
            ],
            "results": [
                result(on(-1), "Nodirbek Abdusattorov", "Gukesh", "1-0", "a", "Mundial de Rápidas", "Ronda 8", "p1"),
                result(
                    on(-1), "Magnus Carlsen", "Alireza Firouzja", "½-½", "draw", "Mundial de Rápidas", "Ronda 9", "p1"
                ),
            ],
            "news": [
                story(
                    "La FIDE estrena el control de tiempo «Fast Classic»",
                    "Partidas de 45 minutos más 30 segundos que puntuarán para el Elo clásico desde enero.",
                    "fide.com",
                ),
            ],
        },
        "sc2": {
            "headline": "Serral contra Clem en la final del ESL Winter",
            "summary": (
                "Serral y Clem se cruzan mañana en la final del ESL Winter, al mejor de siete. Hoy solo hay "
                "partidos de clasificación para la Copa de Naciones."
            ),
            "recap": "Serral eliminó a Maru por 3-1 y Clem necesitó los cinco mapas contra Reynor en las semifinales.",
            "spoken": "Hoy no hay partidos grandes. Mañana Serral y Clem juegan la final del ESL Winter.",
            "matches": [
                match(at(1, 19), "Serral", "Clem", "ESL Winter Championship", "Final", "Bo7", esl, True),
                match(at(4, 18), "España", "Polonia", "Copa de Naciones", "Grupo B", "Bo5", "twitch.tv/wardiii"),
            ],
            "events": [
                event(
                    "ESL Winter Championship",
                    "Final",
                    on(-3),
                    on(1),
                    "Online",
                    "major",
                    prize="150 k$",
                    channel=esl,
                ),
            ],
            "results": [
                result(on(-1), "Serral", "Maru", "3-1", "a", "ESL Winter Championship", "Semifinal", "p1"),
                result(on(-1), "Clem", "Reynor", "3-2", "a", "ESL Winter Championship", "Semifinal", "p1"),
            ],
            "news": [],
        },
    }
