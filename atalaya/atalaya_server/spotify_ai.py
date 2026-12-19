"""The assistant composes playlists: from a few words, by changing a draft, or with more songs for a list.

The model names songs (a title and an artist), and each one is looked up in Spotify (Music.find):
only those found make the draft, so nothing invented gets in. The draft goes back to the page,
which keeps it, changes it or throws it away; nothing is saved until the house saves it. It runs
on the owner's OpenAI key (ai.py), the main model with a little thought, since it takes taste.
The demo, with no key, picks from its own catalog by the words asked.
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from . import card_design
from .spotify import DEMO, DEMO_TAGS, Music, fold, hue_of
from .spotify_api import MusicError

MIN_SONGS, MAX_SONGS = 5, 40

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string"},
        "note": {"type": "string"},
        "hue": {"type": "integer"},
        "songs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"title": {"type": "string"}, "artist": {"type": "string"}},
                "required": ["title", "artist"],
            },
        },
    },
    "required": ["name", "note", "hue", "songs"],
}

INSTRUCTIONS = """You are the music curator of a home in Spain: you build playlists for its living room speakers
from what the people of the house ask, with songs that are on Spotify.

- Only real, released songs. Write each title and its main artist exactly as Spotify lists them
  (no "feat." unless it is part of the title, no years, no version notes).
- No song twice, and at most two songs by one artist unless the request is about that artist.
- Order them so the list flows well (energy, tempo, mood), as a good DJ would.
- Prefer songs people know over obscure ones, unless asked otherwise. Mix eras and artists when the request allows.
- Give a few more songs than asked: some may not be found on Spotify.
- name: a short, evocative title for the list (at most 36 characters), in {language}, with no quotes and no emoji.
- note: one sentence (at most 100 characters), in {language}, about the mood, for the list's card.
- hue: the hue (0-359) of a colour that matches the mood: 15 warm and lively, 45 sunny, 130 fresh, 200 calm,
  230 dreamy, 275 night, 330 romantic.
When you are asked to change a draft, answer with the whole new list. When you are asked for more songs for a list,
answer only with new songs that fit it, none it already has, and repeat its name and note."""


def _lines(songs: list[dict], limit: int = 60) -> str:
    return "\n".join(f"- {s['name']} — {s['artist']}" for s in songs[:limit])


def _ask(mode: str, prompt: str, count: int, base: dict) -> str:
    wanted = count + max(4, count // 4)
    if mode == "more":
        extra = f"\nAlso: {prompt}" if prompt else ""
        return (
            f"The list «{base.get('name', '')}»: {base.get('note', '')}\n"
            f"It has these songs:\n{_lines(base['tracks'])}\n"
            f"Suggest {wanted} new songs that fit it.{extra}"
        )
    if mode == "refine":
        return (
            f"The request was: {base.get('prompt') or base.get('name', '')}\nThe draft has:\n{_lines(base['tracks'])}\n"
            f"Change it like this: {prompt}\nAnswer with the whole new list, {wanted} songs."
        )
    return f"Request: {prompt}\nSongs: {wanted}"


def _demo(mode: str, prompt: str, count: int, base: dict) -> dict:
    """The demo's composer: the catalog's songs by how much their words match the request's."""
    words = set(fold(prompt).split())
    if mode == "more":
        for song in base["tracks"]:
            words |= set(DEMO_TAGS.get(song["uri"], "").split())
    seed = prompt + mode

    def rank(song: dict) -> tuple[int, str]:
        tags = set(f"{DEMO_TAGS.get(song['uri'], '')} {fold(song['artist'])} {fold(song.get('album', ''))}".split())
        return -len(words & tags), hashlib.sha1((seed + song["uri"]).encode(), usedforsecurity=False).hexdigest()

    picks = sorted(DEMO, key=rank)
    name = prompt.strip()[:36].capitalize() or base.get("name", "Demo")
    return {
        "name": base.get("name", name) if mode == "more" else name,
        "note": base.get("note", "") if mode == "more" else "Demo: elegida del catálogo de prueba.",
        "hue": base.get("hue", hue_of(prompt)) if mode == "more" else hue_of(prompt),
        "songs": [{"title": s["name"], "artist": s["artist"]} for s in picks[: count + 3]],
    }


async def compose(
    music: Music,
    assistant: Any,
    *,
    prompt: str,
    count: int,
    lang: str,
    mode: str = "new",
    base: dict | None = None,
) -> dict:
    """A draft list: {name, note, hue, tracks, missing}. `base` is the draft to change or the list to extend."""
    prompt = " ".join(str(prompt or "").split())[:400]
    count = min(MAX_SONGS, max(MIN_SONGS, int(count) if isinstance(count, int) else 20))
    base = base or {}
    if (
        mode not in ("new", "refine", "more")
        or mode != "new"
        and not base.get("tracks")
        or mode != "more"
        and not prompt
    ):
        raise MusicError("changed")
    if assistant is not None and assistant.enabled:
        language = "English" if lang == "en" else "Spanish (Spain)"
        answer = await assistant.structured(
            INSTRUCTIONS.replace("{language}", language),
            _ask(mode, prompt, count, base),
            SCHEMA,
            card=True,
            model=assistant.model,
            effort="low",
            seconds=90,
        )
    elif music.demo:
        answer = _demo(mode, prompt, count, base)
    else:
        raise MusicError("ai")

    ideas = [s for s in answer.get("songs") or [] if isinstance(s, dict) and s.get("title") and s.get("artist")]
    ideas = ideas[: count + max(4, count // 4)]
    skip = {s["uri"] for s in base.get("tracks") or []} if mode == "more" else set()
    gate = asyncio.Semaphore(4)
    failed: list[str] = []

    async def look(idea: dict) -> dict | None:
        async with gate:
            try:
                return await music.find(str(idea["title"])[:120], str(idea["artist"])[:120])
            except MusicError as error:
                failed.append(str(error))
                return None

    found = await asyncio.gather(*(look(idea) for idea in ideas))
    songs: list[dict] = []
    for song in found:
        if song and song["uri"] not in skip and all(s["uri"] != song["uri"] for s in songs):
            songs.append(song)
    if not songs:
        raise MusicError(failed[0] if failed else "nothing")
    songs = songs[:count]
    music.remember(songs)
    hue = answer.get("hue")
    return {
        **card_design.fields(answer),
        "name": " ".join(str(answer.get("name") or "").split())[:48] or prompt[:36],
        "note": " ".join(str(answer.get("note") or "").split())[:200],
        "hue": hue % 360 if isinstance(hue, int) and not isinstance(hue, bool) else hue_of(prompt),
        "tracks": songs,
        "missing": max(0, min(count, len(ideas)) - len(songs)),
        # What was asked, so that a later change knows it: the request and each change made since.
        "prompt": "; ".join(x for x in (base.get("prompt", ""), prompt) if x)[:400] if mode == "refine" else prompt,
    }
