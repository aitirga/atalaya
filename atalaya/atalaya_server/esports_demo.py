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
                    prize="100.000 $",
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
                    prize="140.000 $",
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
                    prize="150.000 $",
                    channel=esl,
                ),
            ],
            "results": [
                result(on(-1), "Serral", "Maru", "3-1", "a", "ESL Winter Championship", "Semifinal", "p1"),
                result(on(-1), "Clem", "Reynor", "3-2", "a", "ESL Winter Championship", "Semifinal", "p1"),
            ],
            "news": [],
        },
        # Not a videogame: a saio has several bertsolaris, so it is a `title`, never two sides (esports.py).
        "bertso": {
            "headline": "Ocho bertsolaris y una txapela: la final, el domingo en Iruñea",
            "summary": (
                "El Campeonato de Bertsolaris de Euskal Herria llega a su final el domingo en el Nafarroa Arena, "
                "con Maialen Lujanbio defendiendo la txapela ante siete finalistas. ETB1 la da en directo desde "
                "las once. Las siete semifinales se pueden ver enteras en bertsoa.eus."
            ),
            "spoken": "El domingo a las once es la final del Campeonato de Bertsolaris, en Iruñea, en directo en ETB1.",
            "recap": "Nerea Ibarzabal y Amets Arzallus ganaron dos semifinales cada uno y llegan en cabeza a la final.",
            "matches": [
                rounds(
                    at(6, 11),
                    "Finala · Iruñea",
                    "Euskal Herriko Bertsolari Txapelketa",
                    "Finala",
                    "Saioa",
                    "youtube.com/@EitbEus",
                    True,
                ),
            ],
            "events": [
                event(
                    "Euskal Herriko Bertsolari Txapelketa 2026",
                    "Finala",
                    "2026-09-19",
                    "2026-12-20",
                    "Euskal Herria",
                    "top",
                ),
            ],
            "results": [],
            "news": [
                story(
                    "Beñat Vidal: «Queremos una final vistosa»",
                    "El gai-jartzaile habla de cómo prepara los temas para que los bertsolaris luzcan en la final.",
                    "orain.eus",
                ),
            ],
        },
    }


# -- tournaments to explore (esports_tournaments.py) ------------------------------------------------

# The demo's casters are invented; the teams and channels are the ones the rest of the demo uses.
_ES, _EN = ["Marta Ruiz", "Dani Vega"], ["Sam Carter", "Jo Park"]


def _past_events(today: Any) -> list[dict[str, Any]]:
    """Tournaments that ended weeks ago: the list keeps them, so they can still be watched."""

    def on(days: int) -> str:
        return (today + timedelta(days=days)).isoformat()

    return [
        {
            "game": "lol",
            "name": "Worlds 2026",
            "stage": None,
            "start": on(-62),
            "end": on(-38),
            "place": None,
            "tier": "top",
            "prize": "5 M$",
            "channel": "https://www.youtube.com/@lolesports",
            "url": "https://liquipedia.net/leagueoflegends/World_Championship/2026",
            "note": "El campeonato del mundo: dieciséis equipos y un mes de series al mejor de cinco.",
        },
        {
            "game": "lol",
            "name": "Worlds 2025",
            "stage": None,
            "start": on(-426),
            "end": on(-402),
            "place": None,
            "tier": "top",
            "prize": "5 M$",
            "channel": "https://www.youtube.com/@lolesports",
            "url": "https://liquipedia.net/leagueoflegends/World_Championship/2025",
            "note": "La edición anterior del campeonato del mundo.",
            "asked": 1,  # somebody looked for it: it stays on the list however old it is
        },
        {
            "game": "chess",
            "name": "Grand Chess Tour · Final",
            "stage": None,
            "start": on(-30),
            "end": on(-24),
            "place": "São Paulo",
            "tier": "major",
            "prize": "350.000 $",
            "channel": "https://www.youtube.com/@chess",
            "url": "https://grandchesstour.org",
            "note": "Los cuatro mejores del circuito, en rápidas y blitz.",
        },
    ]


def tournaments(today: Any) -> list[dict[str, Any]]:
    from .esports_tournaments import tournament_id  # noqa: PLC0415

    return [{**event, "id": tournament_id(event["game"], event["name"])} for event in _past_events(today)]


def _guide_answers(today: Any) -> dict[tuple[str, str], tuple[dict[str, Any], dict[tuple[str, str], Any]]]:
    """Each demo guide as the model would give it, and what YouTube would say of its videos."""

    def on(days: int) -> str:
        return (today + timedelta(days=days)).isoformat()

    def chapter_list(*rows: tuple[str, str]) -> str:
        return "\n".join(f"{stamp} {title}" for stamp, title in rows)

    def video(vid: str, title: str, channel: str, hours: float, description: str = "") -> Any:
        from .esports_tournaments import chapters  # noqa: PLC0415

        seconds = int(hours * 3600)
        return {
            "platform": "youtube",
            "id": vid,
            "title": title,
            "channel": channel,
            "seconds": seconds,
            "start": None,
            "live": False,
            "chapters": chapters(description, seconds),
            "thumb": "",
        }

    def session(vid: str, title: str, day: str, lang: str, channel: str, casters: list[str], *pairs: Any) -> Any:
        marks = [{"a": a, "b": b, "at": at} for a, b, at in pairs]
        return {
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": title,
            "date": day,
            "language": lang,
            "channel": channel,
            "casters": casters,
            "matches": marks,
        }

    def match(
        stage: str,
        day: str | None,
        a: str,
        b: str,
        spoiler: bool = False,
        score: Any = None,
        winner: str = "none",
        vods: Any = (),
    ) -> Any:
        return {
            "stage": stage,
            "date": day,
            "a": a,
            "b": b,
            "format": "Bo5",
            "spoiler": spoiler,
            "vods": list(vods),
            "score": score,
            "winner": winner,
        }

    lck = {"url": "youtube.com/@lolesports", "name": "LoL Esports", "language": "en", "casters": _EN, "official": True}
    lvp = {"url": "twitch.tv/lvpes", "name": "LVP", "language": "es", "casters": _ES, "official": False}
    kespa = {
        "summary": (
            "La copa de pretemporada de Corea, con las plantillas nuevas de la LCK. "
            "Esta semana se juegan las semifinales y la final."
        ),
        "format": "Eliminación directa al mejor de cinco",
        "broadcasts": [
            lck,
            lvp,
            {
                "url": "twitch.tv/caedrel",
                "name": "Caedrel",
                "language": "en",
                "casters": ["Caedrel"],
                "official": False,
            },
        ],
        "sessions": [
            session("dmKeSPAqf1e", "Cuartos · Día 1", on(-3), "en", "LoL Esports", _EN),
            session(
                "dmKeSPAqf1s",
                "Cuartos · Día 1",
                on(-3),
                "es",
                "LVP",
                _ES,
                ("T1", "DRX", "0:41:10"),
                ("Hanwha Life", "BNK FearX", "3:20:00"),
            ),
            session("dmKeSPAqf2e", "Cuartos · Día 2", on(-2), "en", "LoL Esports", _EN),
            session("dmKeSPAqf2s", "Cuartos · Día 2", on(-2), "es", "LVP", _ES),
        ],
        "matches": [
            match("Cuartos", on(-3), "T1", "DRX", score="3-1", winner="a"),
            match("Cuartos", on(-3), "Hanwha Life", "BNK FearX", score="3-0", winner="a"),
            match("Cuartos", on(-2), "Gen.G", "KT Rolster", score="3-2", winner="a"),
            match("Cuartos", on(-2), "Dplus KIA", "Nongshim", score="3-1", winner="a"),
            match("Semifinal", on(1), "T1", "Gen.G", spoiler=True),
            match("Semifinal", on(1), "Hanwha Life", "Dplus KIA", spoiler=True),
            match("Final", on(3), "Por decidir", "Por decidir"),
        ],
        "sources": ["https://liquipedia.net/leagueoflegends/KeSPA_Cup"],
    }
    kespa_videos = {
        ("youtube", "dmKeSPAqf1e"): video(
            "dmKeSPAqf1e",
            "KeSPA Cup 2026 | Quarterfinals Day 1",
            "LoL Esports",
            7.2,
            chapter_list(
                ("0:00", "Pre-show"),
                ("0:38:20", "T1 vs DRX"),
                ("1:16:05", "Game 2"),
                ("1:58:40", "Game 3"),
                ("2:41:30", "Game 4"),
                ("3:17:45", "Hanwha Life vs BNK FearX"),
                ("4:02:10", "Game 2"),
                ("4:44:00", "Game 3"),
                ("5:30:15", "Post-game interview"),
            ),
        ),
        ("youtube", "dmKeSPAqf1s"): video("dmKeSPAqf1s", "KeSPA Cup · Cuartos · Día 1 con Marta y Dani", "LVP", 7.0),
        ("youtube", "dmKeSPAqf2e"): video(
            "dmKeSPAqf2e",
            "KeSPA Cup 2026 | Quarterfinals Day 2",
            "LoL Esports",
            8.1,
            chapter_list(
                ("0:00", "Pre-show"),
                ("0:35:00", "Gen.G vs KT Rolster"),
                ("4:05:30", "Dplus KIA vs Nongshim"),
                ("7:40:00", "Gen.G wins the reverse sweep"),
            ),
        ),
        ("youtube", "dmKeSPAqf2s"): video(
            "dmKeSPAqf2s",
            "KeSPA Cup · Cuartos · Día 2",
            "LVP",
            8.0,
            chapter_list(
                ("0:00", "Previa"),
                ("0:30:00", "Partida 1: Gen.G vs KT Rolster"),
                ("4:01:00", "Partida 1: Dplus KIA vs Nongshim"),
            ),
        ),
    }

    worlds = {
        "summary": (
            "El campeonato del mundo de League of Legends: cuatro semanas de series hasta la final, al mejor de cinco."
        ),
        "format": "Fase suiza y eliminación directa al mejor de cinco",
        "broadcasts": [lck, {**lvp, "official": True}],
        "sessions": [
            session("dmWorldsQ1e", "Cuartos · Día 1", on(-46), "en", "LoL Esports", _EN),
            session("dmWorldsQ1s", "Cuartos · Día 1", on(-46), "es", "LVP", _ES),
            session("dmWorldsS1e", "Semifinales · Día 1", on(-40), "en", "LoL Esports", _EN),
            session("dmWorldsS1s", "Semifinales · Día 1", on(-40), "es", "LVP", _ES),
            session("dmWorldsFne", "La final", on(-38), "en", "LoL Esports", _EN),
            session("dmWorldsFns", "La final", on(-38), "es", "LVP", _ES),
        ],
        "matches": [
            match("Cuartos", on(-46), "T1", "Bilibili Gaming", score="3-2", winner="a"),
            match("Cuartos", on(-46), "G2 Esports", "Top Esports", score="3-1", winner="a"),
            match("Cuartos", on(-45), "Gen.G", "Hanwha Life", score="3-0", winner="a"),
            match("Cuartos", on(-45), "Anyone's Legend", "Movistar KOI", score="3-2", winner="a"),
            match("Semifinal", on(-40), "T1", "G2 Esports", spoiler=True, score="3-1", winner="a"),
            match("Semifinal", on(-39), "Gen.G", "Anyone's Legend", spoiler=True, score="3-0", winner="a"),
            match("Final", on(-38), "T1", "Gen.G", spoiler=True, score="3-2", winner="a"),
        ],
        "sources": ["https://liquipedia.net/leagueoflegends/World_Championship/2026"],
    }
    worlds_videos = {}
    for vid, title, channel, hours, rows in (
        (
            "dmWorldsQ1e",
            "Worlds 2026 | Quarterfinals Day 1",
            "LoL Esports",
            9.0,
            (("0:00", "Pre-show"), ("0:42:00", "T1 vs Bilibili Gaming"), ("4:50:00", "G2 Esports vs Top Esports")),
        ),
        (
            "dmWorldsQ1s",
            "Worlds 2026 · Cuartos · Día 1",
            "LVP",
            9.1,
            (("0:00", "Previa"), ("0:40:00", "T1 vs Bilibili Gaming"), ("4:48:00", "G2 Esports vs Top Esports")),
        ),
        (
            "dmWorldsS1e",
            "Worlds 2026 | Semifinal 1",
            "LoL Esports",
            5.5,
            (("0:00", "Pre-show"), ("0:45:00", "T1 vs G2 Esports"), ("4:55:00", "T1 advance to the final")),
        ),
        ("dmWorldsS1s", "Worlds 2026 · Semifinal 1", "LVP", 5.4, (("0:00", "Previa"), ("0:44:00", "T1 vs G2 Esports"))),
        (
            "dmWorldsFne",
            "Worlds 2026 | Grand Final",
            "LoL Esports",
            6.5,
            (("0:00", "Opening ceremony"), ("0:52:00", "T1 vs Gen.G"), ("5:58:00", "Trophy lift")),
        ),
        ("dmWorldsFns", "Worlds 2026 · La final", "LVP", 6.4, (("0:00", "Previa"), ("0:50:00", "T1 vs Gen.G"))),
    ):
        worlds_videos[("youtube", vid)] = video(vid, title, channel, hours, chapter_list(*rows))

    fide = {
        "url": "youtube.com/@chess",
        "name": "Chess.com",
        "language": "en",
        "casters": ["Danny Rensch", "Robert Hess"],
        "official": False,
    }
    rapid = {
        "summary": (
            "Los títulos mundiales de partidas rápidas y blitz, en seis días seguidos y con casi todos los mejores."
        ),
        "format": "Rápidas: 13 rondas suizas · Blitz: suizo y eliminatorias",
        "broadcasts": [
            fide,
            {
                "url": "youtube.com/@chesscomes",
                "name": "Chess.com Español",
                "language": "es",
                "casters": ["Pepe Cuenca"],
                "official": False,
            },
        ],
        "sessions": [
            session("dmRapidD1en", "Rápidas · Día 1", on(-2), "en", "Chess.com", ["Danny Rensch", "Robert Hess"]),
            session("dmRapidD1es", "Rápidas · Día 1", on(-2), "es", "Chess.com Español", ["Pepe Cuenca"]),
            session("dmRapidD2en", "Rápidas · Día 2", on(-1), "en", "Chess.com", ["Danny Rensch", "Robert Hess"]),
        ],
        "matches": [],
        "sources": ["https://www.fide.com"],
    }

    def rounds(first: int, last: int, step: int) -> tuple[tuple[str, str], ...]:
        return tuple(
            (f"{(n - first) * step // 60}:{(n - first) * step % 60:02d}:00", f"Ronda {n}")
            for n in range(first, last + 1)
        )

    rapid_videos = {
        ("youtube", "dmRapidD1en"): video(
            "dmRapidD1en", "World Rapid 2026 | Day 1", "Chess.com", 5.5, chapter_list(*rounds(1, 4, 70))
        ),
        ("youtube", "dmRapidD1es"): video(
            "dmRapidD1es", "Mundial de Rápidas · Día 1", "Chess.com Español", 5.4, chapter_list(*rounds(1, 4, 70))
        ),
        ("youtube", "dmRapidD2en"): video(
            "dmRapidD2en",
            "World Rapid 2026 | Day 2",
            "Chess.com",
            6.0,
            chapter_list(*rounds(5, 9, 65), ("5:30:00", "Armageddon")),
        ),
    }
    return {
        ("lol", "KeSPA Cup"): (kespa, kespa_videos),
        ("lol", "Worlds 2026"): (worlds, worlds_videos),
        ("chess", "Mundial de Rápidas y Blitz"): (rapid, rapid_videos),
    }


def guides(today: Any, now: float) -> dict[str, dict[str, Any]]:
    """The demo's guides, made from invented answers by the same code that makes the real ones."""
    from .esports_tournaments import draft_guide, finish_guide, tournament_id  # noqa: PLC0415

    found = {}
    for (game, name), (answer, videos) in _guide_answers(today).items():
        guide = finish_guide(draft_guide(answer), videos, followed=["T1", "G2 Esports", "Magnus Carlsen"])
        key = tournament_id(game, name)
        found[key] = {**guide, "id": key, "game": game, "at": int(now)}
    return found


# (days ago, hour, stage, round, [(a, b, best of, score)]) of the demo's championships, as PandaScore names them.
_WORLDS_DAYS: tuple[tuple[int, int, str, str, tuple[tuple[str, str, int, str], ...]], ...] = (
    (62, 9, "Play-In", "", (("Fnatic", "Team Liquid", 3, "2-1"), ("PSG Talon", "LOUD", 3, "2-0"))),
    (61, 9, "Play-In", "", (("Fnatic", "PSG Talon", 3, "2-0"), ("Team Liquid", "LOUD", 3, "2-1"))),
    (
        57,
        9,
        "Swiss Stage",
        "Round 1",
        (
            ("T1", "FlyQuest", 1, "1-0"),
            ("G2 Esports", "Hanwha Life", 1, "0-1"),
            ("Gen.G", "Fnatic", 1, "1-0"),
            ("Bilibili Gaming", "Movistar KOI", 1, "0-1"),
        ),
    ),
    (
        56,
        9,
        "Swiss Stage",
        "Round 2",
        (
            ("Gen.G", "Hanwha Life", 1, "1-0"),
            ("T1", "Movistar KOI", 1, "0-1"),
            ("G2 Esports", "FlyQuest", 1, "1-0"),
            ("Top Esports", "Anyone's Legend", 1, "1-0"),
        ),
    ),
    (
        55,
        9,
        "Swiss Stage",
        "Round 3",
        (("Movistar KOI", "Gen.G", 3, "1-2"), ("T1", "Top Esports", 3, "2-1"), ("G2 Esports", "Fnatic", 3, "2-0")),
    ),
    (46, 9, "Playoffs", "Quarterfinal", (("T1", "Bilibili Gaming", 5, "3-2"), ("G2 Esports", "Top Esports", 5, "3-1"))),
    (
        45,
        9,
        "Playoffs",
        "Quarterfinal",
        (("Gen.G", "Hanwha Life", 5, "3-0"), ("Anyone's Legend", "Movistar KOI", 5, "3-2")),
    ),
    (40, 9, "Playoffs", "Semifinal", (("T1", "G2 Esports", 5, "3-1"),)),
    (39, 9, "Playoffs", "Semifinal", (("Gen.G", "Anyone's Legend", 5, "3-0"),)),
    (38, 9, "Playoffs", "Grand final", (("T1", "Gen.G", 5, "3-2"),)),
)
_WORLDS_BEFORE = tuple((days + 364, *rest) for days, *rest in _WORLDS_DAYS if days not in (61, 55, 39))
# Whose broadcasts there are, and of which days (None: all): (id ending, channel, handle, language, official, days).
_WORLDS_CASTS: tuple[tuple[str, str, str, str, bool, tuple[int, ...] | None], ...] = (
    ("es", "LVP", "@lvpes", "es", True, None),
    ("en", "LoL Esports", "@lolesports", "en", True, None),
    ("co", "Marta Ruiz", "@martaruizcasts", "es", False, (57, 55, 46, 40, 38)),
)


def archives(today: Any, zone: Any) -> dict[str, dict[str, Any]]:
    """What the archive would have found of the demo's past championships: every match at its hour and the whole
    broadcasts of each day, so that each match has its moment inside them (esports_archive.py)."""
    from .esports_tournaments import tournament_id  # noqa: PLC0415

    def made(year: int, short: str, plan: Any, away: int) -> dict[str, Any]:
        matches: list[dict[str, Any]] = []
        videos: dict[str, dict[str, Any]] = {}
        for n, (days, hour, stage, which, rows) in enumerate(plan, 1):
            day = today - timedelta(days=days)
            opened = int(datetime(day.year, day.month, day.day, hour, 0, tzinfo=zone).timestamp())
            at = opened + 40 * 60
            for a, b, best, score in rows:
                won = [int(points) for points in score.split("-")]
                games = [at + 46 * 60 * game for game in range(sum(won))]
                until = games[-1] + 38 * 60
                matches.append(
                    {
                        "id": f"ps{short}{len(matches) + 1}",
                        "stage": stage,
                        "round": which or None,
                        "begin": at,
                        "until": until,
                        "status": "over",
                        "a": a,
                        "b": b,
                        "names": [[a], [b]],
                        "logos": [None, None],
                        "format": f"Bo{best}",
                        "spoiler": which in ("Semifinal", "Grand final"),
                        "score": score,
                        "winner": "a" if won[0] > won[1] else "b",
                        "games": games,
                        "prev": [],
                        "streams": [],
                    }
                )
                at = until + 15 * 60
            for code, channel, handle, language, official, only in _WORLDS_CASTS:
                if (only is not None and days - away not in only) or (year % 2 and code == "es" and n in (2, 4)):
                    continue
                if not away and official and days in (46, 40, 38):
                    continue  # the guide has these days' own (_guide_answers)
                video = f"dm{short}{n:02d}{code}x"
                videos[f"yt:{video}"] = {
                    "id": f"yt:{video}",
                    "kind": "session",
                    "date": day.isoformat(),
                    "platform": "youtube",
                    "video": video,
                    "url": f"https://www.youtube.com/watch?v={video}",
                    "named": f"WORLDS {year} | {stage} | Day {n}",
                    "label": [stage, f"Day {n}"],
                    "language": language,
                    "channel": channel,
                    "handle": handle,
                    "official": official,
                    "start": opened,
                    "end": at,
                    "seconds": at - opened,
                    "views": {"es": 240_000, "en": 1_300_000}.get(code, 90_000),
                    "thumb": "",
                    "chapters": [],
                    "clock": True,
                    "streamed": True,
                }
        rounds = {
            name: [m for m in matches if m["round"] == name] for name in ("Quarterfinal", "Semifinal", "Grand final")
        }
        for name, rows in rounds.items():
            for n, match in enumerate(rows, 1):
                match["round"] = f"{name} {n}" if len(rows) > 1 else name
        for n, match in enumerate(rounds["Semifinal"]):
            match["prev"] = [[one["id"], "winner"] for one in rounds["Quarterfinal"][2 * n : 2 * n + 2]]
        for match in rounds["Grand final"]:
            match["prev"] = [[one["id"], "winner"] for one in rounds["Semifinal"]]
        return {"official": None, "matches": matches, "videos": videos, "refused": [], "at": int(at)}

    return {
        tournament_id("lol", "Worlds 2026"): made(2026, "Wrl6", _WORLDS_DAYS, 0),
        tournament_id("lol", "Worlds 2025"): made(2025, "Wrl5", _WORLDS_BEFORE, 364),
    }
