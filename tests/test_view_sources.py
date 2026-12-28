"""Public data -> durable snapshot -> interactive view, including the chat and MCP boundaries."""

import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from atalaya_server import view_sources as data
from atalaya_server.made import Made, MadeError, permitted
from atalaya_server.tools import VOICE, Context, ToolError
from test_assistant import origin
from test_made import PAGE, house, served

URL = "https://data.example.org/results.json"
ROWS = [
    {"Lugar": "Donostia", "Valor": 2, "Mes": "enero"},
    {"Lugar": "Río", "Valor": 10, "Mes": "enero"},
    {"Lugar": "Donostia", "Valor": 7, "Mes": "junio"},
]


@pytest.fixture
def download(monkeypatch):
    mock = AsyncMock(return_value=(json.dumps({"series": {"2026": ROWS}}), "application/json", URL))
    monkeypatch.setattr(data, "download", mock)
    return mock


@pytest.mark.parametrize(
    "bad",
    [
        "http://example.org/data",
        "https://127.0.0.1/data",
        "https://user:pass@example.org",
        "https://user@site.org",
        "https://[::1]",
        "https://localhost",
        "https://server.home.arpa",
        "https://subdomain.local",
        "https://example.org:8080/a",
        "https://example.org\\@example.net",
        "https://example.org/?%61pi_key=x",
        "https://example.org/?token=z",
        "https://subdomain.ts.net/a",
        "https://example.org/?signature=x",
        "https://example.org/#password",
        "https://youtube.com/watch?v=11",
        "https://liquipedia.net/starcraft2",
        "https://example.org/ space",
        None,
        {},
        5,
    ],
)
def test_only_public_addresses_without_credentials(bad):
    with pytest.raises(data.SourceError):
        data.address(bad)
    assert data.address("HTTPS://ExAmple.Org:443/data.json?year=2026") == "https://example.org/data.json?year=2026"


def test_formats_keep_text_without_running_markup_or_resolving_entities():
    table = (
        "<table><tr><th>One</th></tr></table><table>"
        "<tr><th>Club</th><th>Puntos</th></tr>"
        "<tr><td><a href='https://other.invalid'>A &amp; B</a><script>do()</script></td><td>12</td></tr></table>"
    )
    assert data.parse(table, "text/html", path="2")["rows"] == [{"Club": "A & B", "Puntos": "12"}]
    assert data.parse('equipo;puntos\n"A;B";2\nC;12\n', "text/csv")["rows"][0]["equipo"] == "A;B"
    assert data.parse('{"rows":[{"n":1}]}', "application/json")["path"] == "rows"
    xml = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A</title><link href="https://example.org/one"/></entry></feed>'
    assert data.parse(xml, "application/atom+xml")["rows"] == [{"title": "A", "link": "https://example.org/one"}]
    assert data.parse("<rss><channel><item><title>X</title></item></channel></rss>", "text/xml")["rows"] == [
        {"title": "X"}
    ]
    with pytest.raises(data.SourceError):
        data.parse("<!DOCTYPE rss><rss/>", "application/xml")
    for bad in ("[{}]", '[{"__proto__":42}]', "[]", "[1,2]", json.dumps([{"k": 1}] * 2001)):
        with pytest.raises(data.SourceError):
            data.parse(bad, "application/json")
    assert data.parse(json.dumps([{"a": "z" * 1800}]), "application/json")["clipped"]


async def test_discovery_does_not_visit_candidates_and_handles_relative_links(download):
    html = (
        '<link rel="alternate" type="application/atom+xml" href="/feed.xml">'
        '<a href="stats.csv">CSV</a><a href="bad.json?key=x">bad</a>'
        '<a href="http://127.0.0.1/secret.csv">Private</a><a href="javascript:boom()">X</a>'
        "<table></table><table></table>"
    )
    download.return_value = (html, "text/html", "https://data.example.org/stats/index.html")
    rows = (await data.discover(URL))["candidates"]
    assert [r["format"] for r in rows] == ["rss", "csv", "table", "table"]
    assert rows[-1]["path"] == "2" and rows[1]["url"] == "https://data.example.org/stats/stats.csv"
    assert download.await_count == 1
    download.return_value = ('[{"count":1}]', "application/json", URL)
    one = (await data.discover(URL))["candidates"][0]
    assert one["count"] == 1 and one["fields"] == ["count"] and "rows" not in one


async def test_snapshots_are_searchable_sorted_summarized_and_kept_after_an_error(tmp_path, download):
    now = [1000]
    store = data.Sources(tmp_path, lambda: now[0])
    source = await store.add("Ríos y cauces", URL, path="series.2026")
    key = source["id"]
    assert source["count"] == 3 and "rows" not in source
    assert (await store.add("Otra", URL, path="series.2026"))["id"] == key
    assert (await store.refresh(key))["id"] == key and download.await_count == 1
    assert store.find("rios VALOR") == [source]
    assert store.read(key, "rio enero")["rows"] == [ROWS[1]]
    assert store.read(key, "Donostia", 1, 1)["rows"] == [ROWS[2]]
    assert store.read(key, sort="Valor", descending=True, limit=1)["rows"] == [ROWS[1]]
    assert store.read(key, sort="Valor", limit=1)["next"] == 1
    assert store.summary(key, "Valor", "donostia")["numeric"] == {"min": 2, "max": 7, "sum": 9, "mean": 4.5}
    assert store.summary(key, "Lugar")["frequent"][0] == {"value": "Donostia", "count": 2}
    with pytest.raises(data.SourceError):
        store.read(key, offset=-1)
    with pytest.raises(data.SourceError):
        store.read(key, limit=False)
    now[0] += 90
    for bad in ("[]", "no json", '{"series":{"2026":[{"wrong":9}]}}'):
        download.return_value = bad, "application/json", URL
        with pytest.raises(data.SourceError):
            await store.refresh(key)
        assert data.Sources(tmp_path).read(key)["rows"] == ROWS
    download.return_value = json.dumps({"series": {"2026": ROWS[:1]}}), "application/json", URL
    assert (await store.refresh(key))["count"] == 1
    assert data.Sources(tmp_path).read(key)["rows"] == ROWS[:1]


async def test_versions_preserve_explicit_source_grants_and_copies_do_not_share_state(tmp_path, download):
    box, ctx = house()
    box.made = Made(tmp_path, lambda: 10)

    async def run(name, **args):
        return await box.run(name, args, ctx)

    await run("view_save", **PAGE)
    key = (await run("source_add", url=URL, path="series.2026", title="Medición"))["source"]["id"]
    second = (await run("source_add", url=URL + "?year=1", path="series.2026", title="Valor"))["source"]["id"]
    view = (await run("view_from_sources", title="Cauces", sources=[key]))["view"]
    id_ = view["id"]
    assert view["link"] == "#/vistas/" + id_
    assert (await run("view_list", query="medicion cauces"))["views"] == [view]
    assert (await run("view_sources", query="medicion"))["sources"][0]["views"] == [id_]
    assert "html" not in (await run("view_open", id=id_))["view"]
    assert (await run("source_summary", id=key, field="Mes"))["distinct"] == 2
    box.made.join(id_, {"votes": 5})
    original = await run("view_get", id=id_)
    assert original["sources"] == [key] and "source_read" in original["html"]
    await run("view_manage", id=id_, action="bind", sources=[second])
    with pytest.raises(ToolError, match="changed"):
        await run("view_save", **original)
    restored = (await run("view_manage", id=id_, action="undo"))["view"]
    assert restored["sources"] == [key] and restored["revision"] > original["revision"]
    copy = (await run("view_manage", id=id_, action="duplicate", title="Copia"))["view"]
    assert copy["id"] != id_ and copy["sources"] == [key]
    await run("view_manage", id=id_, action="rename", title="Prueba")
    await run("view_manage", id=id_, action="pin")
    backup = Made(tmp_path)
    assert backup.describe()[0]["title"] == "Prueba" and backup.need(id_)["state"] == {"votes": 5}
    assert backup.need(copy["id"])["state"] == {}
    assert "rows" not in str(backup.describe())
    with pytest.raises(ToolError):
        await run("view_save", **PAGE, sources=["unknown"])
    with pytest.raises(ToolError):
        await box.run("source_add", {"url": URL}, Context(ctx.hub, ctx.viewer, VOICE, "x"))
    page = backup.need(id_)
    permitted(page, "source_read", {"id": key}, False)
    permitted(page, "source_refresh", {"id": key}, True)
    for name, args, tapped in (
        ("source_read", {"id": second}, False),
        ("source_refresh", {"id": key}, False),
        ("source_summary", {"id": second}, True),
        ("source_add", {}, True),
        ("esports_import", {}, True),
    ):
        with pytest.raises(MadeError):
            permitted(page, name, args, tapped)
    with pytest.raises(MadeError):
        permitted({"tools": ["esports_championships"]}, "esports_championships", {"search": True}, False)


async def test_source_cards_and_named_views_in_chat_without_a_model(aiohttp_client, download):
    client, box = await served(aiohttp_client)
    download.return_value = (json.dumps(ROWS), "application/json", URL)

    async def chat(message, status=200):
        body = {"mode": "views", "messages": [{"role": "user", "content": message}], "lang": "es"}
        response = await client.post("/api/ai/chat", headers=origin(client), json=body)
        assert response.status == status
        return [json.loads(line) for line in (await response.text()).splitlines()]

    result, reply = await chat(f"Conecta la fuente {URL} como Aforos del río")
    assert result["type"] == "sources" and result["sources"][0]["count"] == 3
    assert set(result["sources"][0]) == {"id", "title", "format", "count"}
    assert URL not in str([result, reply])
    assert (await chat("Busca mis fuentes de aforos"))[0] == result
    assert (await chat("List my sources"))[0] == result
    hits, reply = await chat("Busca Donostia en mis fuentes")
    assert hits["sources"] == [dict(result["sources"][0], matches=2, query="donostia")]
    assert "2" in reply["text"]
    view, _ = await chat("Crea una vista con la fuente Aforos del rio")
    assert view["type"] == "view" and view["view"]["sources"] == [result["sources"][0]["id"]]
    assert (await chat("Busca vistas de aforos"))[0]["views"][0]["id"] == view["view"]["id"]
    await chat("Busca fuentes de astronomía", 503)
    assert (await chat("Crea una vista con la fuente Aforos y bórrala", 503))[0]["ok"] is False
    assert len(box.made.pages) == 1
    download.assert_awaited_once()


async def test_search_across_sources_only_returns_counts_and_saved_filters(tmp_path, download):
    box, ctx = house()
    box.made = Made(tmp_path / "made")
    a = (await box.run("source_store", {"title": "A", "rows": ROWS}, ctx))["source"]["id"]
    b = (await box.run("source_store", {"title": "B", "rows": ROWS[:1]}, ctx))["source"]["id"]
    args = {"title": "Panel", "sources": [a, b], "query": "Donostia"}
    view = (await box.run("view_from_sources", args, ctx))["view"]
    hits = await box.run("source_search", {"query": "Donostia"}, ctx)
    assert hits["total"] == 3 and [s["matches"] for s in hits["sources"]] == [2, 1]
    assert all("rows" not in s and s["views"] == [view["id"]] for s in hits["sources"])
    assert (await box.run("source_search", {"query": "rio", "sources": [a, a]}, ctx))["total"] == 1
    assert (await box.run("source_search", {"query": "rio", "sources": [b]}, ctx))["total"] == 0
    assert (await box.run("view_list", {"query": "Panel Valor Donostia"}, ctx))["views"] == [view]
    for bad in [{"query": ""}, {"query": "a", "sources": ["missing"]}, {"query": "a", "sources": []}]:
        with pytest.raises(ToolError):
            await box.run("source_search", bad, ctx)
    copy = box.made.manage({"action": "duplicate", "id": view["id"]}, None)
    for page in [view, copy]:
        document = Made(tmp_path / "made").document(page["id"], me=None, dark=False, lang="es")
        assert '"sourceQuery": "Donostia"' in document and "enero" not in document
        with pytest.raises(MadeError):
            permitted(page, "source_search", {"query": "x"}, True)
    download.assert_not_awaited()


async def test_local_files_are_previewed_offline_and_only_committed_explicitly(aiohttp_client, download):
    client, box = await served(aiohttp_client)

    async def upload(**args):
        body = {"tool": "source_file", "args": args}
        response = await client.post("/api/made/library", json=body, headers=origin(client))
        assert response.status == 200
        return (await response.json())["result"]

    before = len(box.made.sources.kept)
    csv = "\ufeffname;url\r\nRío;https://example.org/path\r\n"
    preview = (await upload(content=csv))["preview"]
    assert preview["fields"] == ["name", "url"] and preview["count"] == 1
    content = json.dumps({"data": ROWS})
    preview = (await upload(content=content, path="data"))["preview"]
    assert preview["count"] == 3 and "rows" not in preview and len(box.made.sources.kept) == before
    source = (await upload(content=content, path="data", title="Aforos", reference=URL, commit=True))["source"]
    assert source["reference"] == URL and source["format"] == "local"
    assert box.made.sources.need(source["id"])["rows"] == ROWS
    update = {"id": source["id"], "revision": 1, "content": json.dumps(ROWS[:1]), "action": "append"}
    assert (await upload(**update))["preview"]["count"] == 4
    assert box.made.sources.need(source["id"])["rows"] == ROWS
    assert (await upload(**update, commit=True))["source"]["revision"] == 2
    assert box.made.sources.need(source["id"])["rows"] == ROWS + ROWS[:1]
    replace = {**update, "revision": 2, "action": "replace"}
    assert (await upload(**replace))["preview"]["count"] == 1
    assert (await upload(**replace, commit=True))["source"]["reference"] == URL
    assert box.made.sources.need(source["id"])["rows"] == ROWS[:1]
    _, ctx = house()
    for bad in [
        update,
        replace,
        {"content": "á" * 65537},
        {"content": "a,b\n1,\x00"},
        {"content": csv, "path": "name"},
        {"content": "{malformed"},
        {"content": csv, "format": "html"},
        {"content": csv, "reference": "http://localhost", "title": "Local"},
    ]:
        with pytest.raises(ToolError):
            await box.run("source_file", {**bad, "commit": True}, ctx)
    assert len(box.made.sources.kept) == before + 1
    download.assert_not_awaited()


async def test_native_library_and_frame_endpoints_do_not_share_authority(aiohttp_client, download):
    client, box = await served(aiohttp_client)

    async def call(tool, **args):
        return await client.post("/api/made/library", json={"tool": tool, "args": args}, headers=origin(client))

    assert (await call("call_service")).status == 400
    assert (
        await client.post("/api/made/library", json={"tool": "view_list"}, headers={"Origin": "null"})
    ).status == 403
    source = (await (await call("source_add", title="Demo", url=URL, path="series.2026")).json())["result"]["source"]
    key = source["id"]
    view = (await (await call("view_from_sources", title="Demo", sources=[key])).json())["result"]["view"]
    prefix = "/api/made/" + view["id"]
    managed = await client.post(prefix + "/manage", json={"action": "pin"}, headers=origin(client))
    assert (await managed.json())["page"]["pinned"]
    document = await (await client.get(prefix + "/page")).text()
    assert key in document and "Donostia" not in document and URL not in document

    async def ask(tool, id_, tapped):
        return await client.post(
            prefix + "/run", json={"tool": tool, "args": {"id": id_}, "tapped": tapped}, headers=origin(client)
        )

    assert (await ask("source_read", "other", True)).status == 400
    assert (await ask("source_refresh", key, False)).status == 400
    assert (await ask("source_add", key, True)).status == 400
    result = await (await ask("source_read", key, False)).json()
    assert result["result"]["rows"] == ROWS


async def test_mcp_tools_resources_and_prompts_are_real_authenticated_calls(aiohttp_client, download):
    client, box = await served(aiohttp_client)

    async def rpc(method, **params):
        request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        resp = await client.post("/mcp", headers={"Authorization": "Bearer " + "x" * 32}, json=request)
        assert resp.status == 200
        return await resp.json()

    init = (await rpc("initialize"))["result"]
    assert {"resources", "prompts", "tools"} <= init["capabilities"].keys()
    tools = {row["name"]: row for row in (await rpc("tools/list"))["result"]["tools"]}
    assert {
        "view_open",
        "source_add",
        "source_discover",
        "source_search",
        "source_file",
        "source_summary",
        "view_manage",
        "esports_import",
        "esports_matches",
        "esports_recording_add",
        "esports_broadcast_add",
        "esports_channels",
        "esports_tournament",
        "esports_season",
    } <= tools.keys()
    assert tools["source_read"]["annotations"]["readOnlyHint"]
    assert not tools["esports_import"]["annotations"]["readOnlyHint"]
    source = (
        await rpc("tools/call", name="source_add", arguments={"url": URL, "title": "Ejemplo", "path": "series.2026"})
    )["result"]
    assert json.loads(source["content"][0]["text"]) == source["structuredContent"]
    key = source["structuredContent"]["source"]["id"]
    view = (await rpc("tools/call", name="view_from_sources", arguments={"title": "Observatorio", "sources": [key]}))[
        "result"
    ]["structuredContent"]["view"]
    uris = [entry["uri"] for entry in (await rpc("resources/list"))["result"]["resources"]]
    uri = f"atalaya://sources/{key}"
    assert f"atalaya://views/{view['id']}" in uris and uri in uris
    content = (await rpc("resources/read", uri=uri))["result"]["contents"][0]
    assert json.loads(content["text"])["rows"] == ROWS and content["mimeType"] == "application/json"
    for bad in (
        "file:///etc/hosts",
        "atalaya://sources/../../x",
        "atalaya://views/nope",
        "atalaya://esports_import",
        "atalaya://sources/" + key + "?refresh=1",
    ):
        assert (await rpc("resources/read", uri=bad))["error"]["code"] == -32002
    assert (await rpc("resources/templates/list"))["result"]["resourceTemplates"]
    assert len((await rpc("prompts/list"))["result"]["prompts"]) >= 4
    prompt = await rpc("prompts/get", name="import-season", arguments={"game": "sc2", "year": "2026"})
    assert "esports_import" in prompt["result"]["messages"][0]["content"]["text"]
    assert (await rpc("prompts/get", name="import-season", arguments={"game": "sc2"}))["error"]["code"] == -32602
    assert (await rpc("tools/call", name="source_add", arguments={"url": "http://localhost", "title": "bad"}))[
        "result"
    ]["isError"]
    assert (await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "resources/list"})).status == 401


@pytest.mark.skipif(not shutil.which("node"), reason="requires node")
@pytest.mark.parametrize("name", ["made-season", "made-source"])
def test_built_in_templates_have_valid_isolated_scripts(name):
    template = (Path(data.__file__).parent / "data" / (name + ".html")).read_text()
    script = template.split("<script>")[1].split("</script>")[0]
    assert "innerHTML" not in script and "fetch(" not in script and "location." not in script
    subprocess.run([shutil.which("node"), "--check", "-"], input=script, text=True, check=True)  # noqa: S603


async def test_local_datasets_have_revisions_limits_and_cannot_replace_the_web(tmp_path, download):
    box, ctx = house()
    box.made = Made(tmp_path)

    async def call(tool, **kw):
        return await box.run(tool, kw, ctx)

    original = (await call("source_store", title="Aforos", rows=ROWS[:1]))["source"]
    key = original["id"]
    assert original["format"] == "local" and original["revision"] == 1
    assert (await call("source_refresh", id=key))["source"] == original
    added = (await call("source_store", id=key, revision=1, action="append", rows=ROWS[1:]))["source"]
    assert added["count"] == 3 and added["revision"] == 2
    for changes in ({"revision": 1}, {"revision": True}, {"rows": []}, {"rows": [1]}, {"rows": [{"long": "!" * 1001}]}):
        args = {"id": key, "action": "replace", "revision": 2, "rows": ROWS, **changes}
        with pytest.raises(ToolError):
            await call("source_store", **args)
    assert (await call("source_summary", id=key, field="Valor"))["numeric"]["sum"] == 19
    assert Made(tmp_path).sources.read(key)["rows"] == ROWS
    download.assert_not_awaited()
    public = (await call("source_add", title="Web", url=URL, path="series.2026"))["source"]
    with pytest.raises(ToolError):
        await call("source_store", id=public["id"], revision=1, action="replace", rows=ROWS)
    changed = await call("source_manage", id=key, revision=2, action="rename", title="Medidas")
    assert changed["source"]["revision"] == 3 and changed["source"]["title"] == "Medidas"
    page = (await call("view_from_sources", title="Ríos", sources=[key]))["view"]
    remove = {"id": key, "title": "Medidas", "revision": 3, "action": "remove"}
    with pytest.raises(ToolError):
        await call("source_manage", **remove)
    await call("view_manage", id=page["id"], action="bind", sources=[public["id"]])
    with pytest.raises(ToolError):
        await call("source_manage", **remove)  # retained for undo
    box.made.delete(page["id"])
    with pytest.raises(ToolError):
        await call("source_manage", **(remove | {"title": "Another"}))
    assert await call("source_manage", **remove) == {"removed": key}
    assert key not in Made(tmp_path).sources.kept


async def test_byte_limited_pages_retain_every_row():
    store = data.Sources(None)
    rows = [{"index": n, **{f"field{i}": "á" * 1000 for i in range(10)}} for n in range(32)]
    key = (await store.store({"title": "Grande", "rows": rows}))["id"]
    result = []
    while True:
        page = store.read(key, offset=len(result), limit=60)
        assert 0 < len(page["rows"]) < 10
        result += page["rows"]
        if page["next"] is None:
            break
        assert page["next"] == len(result)
    assert result == rows


def test_repeated_or_malformed_columns_are_never_silently_discarded():
    for text in ('[{"n":1,"n":2}]', '[{" ":0}]', '[{"bad\\nname":1}]', '[{"n": NaN}]'):
        with pytest.raises(ValueError):
            data.parse(text, "application/json")
    with pytest.raises(data.SourceError):
        data.parse(",".join(str(i) for i in range(100)) + "\n", "text/csv")
    with pytest.raises(MadeError):
        permitted({"tools": ["call_service"]}, "call_service", {"domain": []}, True)


def test_season_duplicate_does_not_replace_the_original(tmp_path):
    made = Made(tmp_path)
    page = made.season("sc2", 2026, "StarCraft II", None)
    clone = made.manage({"id": page["id"], "action": "duplicate"}, None)
    assert page["collection"] == clone["collection"]
    again = Made(tmp_path)
    again.pages = dict(reversed(list(again.pages.items())))
    assert again.season("sc2", 2026, "SC2", None)["id"] == page["id"]
    again.manage({"id": page["id"], "action": "rename", "title": "Edited"}, None)
    with pytest.raises(MadeError):
        again.manage({"id": page["id"], "action": "undo", "revision": 1}, None)
