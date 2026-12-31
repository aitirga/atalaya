"""The workshop only persists the exercise the player saved."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ensayo_preview import EXERCISE, Workshop, preview  # noqa: E402


async def test_reopen_an_isolated_workshop_with_its_rehearsal(aiohttp_client, tmp_path):
    snapshot = tmp_path / "practice" / "test.json"
    path = f"/api/songs/{EXERCISE}/arrangement"
    client = await aiohttp_client(preview(tmp_path, snapshot))
    initial = await (await client.get(path)).json()
    assert initial["rev"] == 1 and not initial["ai"] and not snapshot.exists()
    plan = initial["arrangement"]
    plan["bpm"] = 82
    headers = {"Origin": str(client.make_url("/").origin())}
    response = await client.put(path, json={"rev": 1, "arrangement": plan}, headers=headers)
    assert response.status == 200 and (await response.json())["rev"] == 2
    await client.close()
    assert json.loads(snapshot.read_text()) == {"rev": 2, "arrangement": plan}
    assert snapshot.stat().st_mode & 0o077 == 0

    again = await aiohttp_client(preview(tmp_path, snapshot))
    saved = await (await again.get(path)).json()
    assert saved["rev"] == 2 and saved["arrangement"] == plan and not saved["ai"]
    headers = {"Origin": str(again.make_url("/").origin())}
    stale = await again.put(path, json={"rev": 1, "arrangement": {**plan, "bpm": 120}}, headers=headers)
    assert stale.status == 409
    assert (await again.post(path + "/generate", json={}, headers=headers)).status == 503
    fresh = await aiohttp_client(preview(tmp_path))
    assert (await (await fresh.get(path)).json())["arrangement"]["bpm"] == 96
    assert json.loads(snapshot.read_text())["arrangement"]["bpm"] == 82


def test_workshop_rejects_an_invalid_save_without_replacing_it(tmp_path):
    snapshot = tmp_path / "broken.json"
    snapshot.write_text('{"rev": 2, "arrangement": {}}')
    with pytest.raises(ValueError):
        Workshop.demo().restore(snapshot)
    assert snapshot.read_text() == '{"rev": 2, "arrangement": {}}'
