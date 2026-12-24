"""The songbook: nothing somebody has done in it is lost, by mistake, by another device or by the server."""

import asyncio
import datetime
import json
from types import SimpleNamespace

from atalaya_server.ai import AssistantError
from atalaya_server.songs.live import MAX_ADDED, Live
from atalaya_server.songs.store import COPIES, MAX_TRASH, TRASH_SECONDS, Songs
from test_songs import OTHER_PHONE, PHONE, SHEET, api, outside, photo, settled, singing  # noqa: F401

BRIEF = {"title": "Una", "sections": [{"kind": "verse", "lines": [{"text": "La la la", "chords": []}]}]}


async def test_an_editor_does_not_take_a_song_read_again_for_its_own_change(api):  # noqa: F811
    """What an editor sends has a name (`save`), kept with the song, to know its own change if the answer is lost.
    After anybody else's change it must not be there: the editor would write its old words over the new ones."""
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    song = (await settled(api))["songs"][0]
    edited = await api.call(
        "PUT", f"/api/songs/{song['id']}", song={**song, "title": "Otra"}, rev=song["rev"], save="x"
    )
    await api.call("POST", f"/api/songs/{song['id']}/read")
    await settled(api)
    late = {"song": {**song, "title": "Tarde"}, "rev": edited["rev"], "save": "y"}
    answer = await api.call("PUT", f"/api/songs/{song['id']}", status=409, **late)
    assert answer["stale"] and answer["song"]["title"] == SHEET["title"] and "save" not in answer["song"]

    song = api.store.songs[0]
    api.store.change(song, song, song["rev"], "z")
    api.store.play(song, {"key": "C", "sections": song["sections"], "source": {"name": "Hoja"}})
    assert "save" not in song


async def test_a_song_read_again_can_go_back_to_what_somebody_had_put_right(api):  # noqa: F811
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    song = (await settled(api))["songs"][0]
    assert not (await api.call("GET", "/api/songs"))["before"]
    await api.call("POST", f"/api/songs/{song['id']}/before", status=409)
    mine = {**song, "title": "Mía", "doubts": []}
    await api.call("PUT", f"/api/songs/{song['id']}", song=mine, rev=song["rev"], save="x")
    await api.call("POST", f"/api/songs/{song['id']}/read")
    state = await settled(api)
    assert state["songs"][0]["title"] == SHEET["title"] and list(state["before"]) == [song["id"]]
    back = (await api.call("POST", f"/api/songs/{song['id']}/before"))["songs"][0]
    assert back["title"] == "Mía" and not back["doubts"] and back["rev"] > state["songs"][0]["rev"]
    assert back["photos"] == song["photos"] and back["sections"] == song["sections"]
    again = (await api.call("POST", f"/api/songs/{song['id']}/before"))["songs"][0]
    assert again["title"] == SHEET["title"] and again["doubts"], "and to what was read"
    assert Songs(api.folder).before


def test_a_song_deleted_while_it_was_read_is_not_waited_for_ever(tmp_path):
    store = Songs(tmp_path)
    ident = store.add(BRIEF, photos=["a.jpg"], pending=True)["id"]
    store.remove(store.songs[0])
    song = Songs(tmp_path).bring_back(ident)
    assert "pending" not in song and song["failed"]


async def test_a_song_deleted_comes_back_as_it_was(api):  # noqa: F811
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    await settled(api)
    await api.call("POST", "/api/songs", title="Primera", text="La")
    before = await api.call("GET", "/api/songs")
    ident = before["songs"][1]["id"]
    gone = await api.call("DELETE", f"/api/songs/{ident}")
    assert [song["id"] for song in gone["songs"]] != [song["id"] for song in before["songs"]]
    assert [(one["id"], one["title"]) for one in gone["trash"]] == [(ident, SHEET["title"])]
    assert (api.folder / "photos" / name).exists(), "its photo waits with it"
    assert Songs(api.folder).trash[0]["song"]["id"] == ident
    back = await api.call("POST", f"/api/songs/{ident}/back")
    assert back["songs"] == before["songs"] and back["book"]["songs"] == before["book"]["songs"] and not back["trash"]
    await api.call("POST", f"/api/songs/{ident}/back", status=404)


def test_what_was_deleted_long_ago_goes_for_good(tmp_path):
    now = [1_800_000_000]
    store = Songs(tmp_path, clock=lambda: now[0])
    old = store.add(BRIEF, photos=["old.jpg"])
    assert store.remove(old) == []
    now[0] += TRASH_SECONDS + 1
    assert store.remove(store.add(BRIEF, photos=["new.jpg"])) == ["old.jpg"]
    assert [one["song"]["photos"] for one in store.trash] == [["new.jpg"]]
    for _ in range(MAX_TRASH + 3):
        store.remove(store.add(BRIEF))
    assert len(store.trash) == MAX_TRASH


def test_every_day_is_copied_before_its_first_change_and_a_broken_file_does_not_stop_the_house(tmp_path):
    now = [datetime.datetime(2026, 12, 1, 12).timestamp()]
    store = Songs(tmp_path, clock=lambda: now[0])
    for day in range(COPIES + 3):
        now[0] = datetime.datetime(2026, 12, 1 + day, 12).timestamp()
        store.add({**BRIEF, "title": f"Día {day}"})
        store.add({**BRIEF, "title": "Y otra"})
    copies = sorted((tmp_path / "copies").iterdir())
    assert len(copies) == COPIES and copies[-1].name == "songs-2026-12-13.json"
    assert json.loads(copies[-1].read_text())["songs"] == store.songs[2:]
    (tmp_path / "songs.json").write_text('{"songs": [{"id"')
    found = Songs(tmp_path)
    assert found.songs == store.songs[2:] and (tmp_path / "songs.broken").exists()


async def test_the_page_is_told_only_of_what_is_new(api):  # noqa: F811
    await api.call("POST", "/api/songs", title="Una", text="La")
    first = await api.call("GET", "/api/songs")
    assert await api.call("GET", f"/api/songs?seen={first['seen']}") == {"ok": True, "same": True}
    changed = await api.call("PUT", "/api/songs/book", title="Kantuak")
    assert changed["seen"] != first["seen"]
    assert (await api.call("GET", f"/api/songs?seen={first['seen']}"))["book"]["title"] == "Kantuak"


async def test_several_songs_leave_the_book_at_once(api):  # noqa: F811
    ids = [(await api.call("POST", "/api/songs", title=title, text="La"))["id"] for title in "ABC"]
    assert (await api.call("PUT", "/api/songs/book", drop=ids[:2]))["book"]["songs"] == ids[2:]


async def test_the_link_is_open_for_longer_with_the_same_qr(api):  # noqa: F811
    _, token = await singing(api)
    share = (await api.call("GET", "/api/songs"))["share"]
    api.store.share["end"] -= 5000
    longer = (await api.call("POST", "/api/songs/share", open=True, chords=False, same=True))["share"]
    assert longer["url"] == share["url"] and longer["end"] >= share["end"] and longer["chords"] is False
    assert (await api.call("POST", "/api/songbook", token=token))["live"], "and whoever leads still leads"
    other = (await api.call("POST", "/api/songs/share", open=True))["share"]
    assert other["url"] != share["url"]


async def test_what_the_phones_asked_for_outlives_a_restart(api):  # noqa: F811
    ids, token = await singing(api)
    for device in (PHONE, OTHER_PHONE):
        await api.call("POST", "/api/songbook/ask", token=token, device=device, song=ids[1], on=True)
    api.live.close()
    again = Live(Songs(api.folder))
    assert again.own("person.somebody")["asks"] == {ids[1]: 2} and again.own("person.somebody")["wanted"] == [ids[1]]
    again.ask(PHONE, ids[1], False)
    again.ask(OTHER_PHONE, ids[1], False)
    assert not again.own("person.somebody")["wanted"], "and each can still take theirs back"


async def test_the_tone_of_each_song_is_known_before_it_is_sung_again(api):  # noqa: F811
    ids, _ = await singing(api)
    await api.call("POST", "/api/songs/live", song=ids[0])
    await api.call("POST", "/api/songs/live", steps=3)
    assert (await api.call("POST", "/api/songs/live", song=ids[1]))["live"]["tones"] == {ids[0]: 3}


async def test_a_search_that_fails_is_not_counted_and_a_full_phone_does_not_pay_for_one(outside):  # noqa: F811
    _, token = await singing(outside)
    outside.assistant.structured.side_effect = AssistantError("no")
    sent = {"token": token, "device": PHONE, "words": "hegoak"}
    for _ in range(6):
        await outside.call("POST", "/api/songbook/seek", status=503, **sent)
    more = [(await outside.call("POST", "/api/songs", title=f"T{i}", text="La"))["id"] for i in range(MAX_ADDED)]
    await outside.call("PUT", "/api/songs/book", drop=more)
    for ident in more:
        await outside.call("POST", "/api/songbook/add", token=token, device=PHONE, song=ident)
    asked = outside.assistant.structured.await_count
    assert "kantu gehitu" in (await outside.call("POST", "/api/songbook/seek", status=409, **sent)).decode()
    await asyncio.sleep(0)
    assert outside.assistant.structured.await_count == asked


def test_a_restart_with_nobody_leading_keeps_nothing(tmp_path):
    store = SimpleNamespace(songs=Songs(tmp_path))
    store.songs.add(BRIEF)
    store.songs.open_share(True)
    Live(store.songs).close()
    assert "party" not in Songs(tmp_path).share


async def test_a_page_left_open_is_told_of_a_new_version(api):  # noqa: F811
    _, token = await singing(api)
    page = (await api.call("GET", "/cancionero")).decode()
    build = (await api.call("POST", "/api/songbook", token=token))["build"]
    assert f'<meta name="songbook-build" content="{build}" />' in page
    for path, sent in (
        ("/api/songbook/live", {"token": token}),
        ("/api/songs/screen", {}),
        ("/api/songs/screen/live", {}),
    ):
        assert (await api.call("POST", path, **sent, seen=""))["build"] == build
