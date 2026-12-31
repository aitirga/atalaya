"""The owner's Claude and ChatGPT plans (agents/): who answers what, with stand-ins for the official clients."""

import asyncio
import json
import stat
import sys
import time
from pathlib import Path

import aiohttp
import pytest
from atalaya_server import assistant_routes
from atalaya_server.agents import accounts, routes
from atalaya_server.agents.accounts import API, ASTRA, OPUS, Agents, asking, task_of
from atalaya_server.agents.clients import (
    AgentError,
    Answer,
    Ask,
    Claude,
    Client,
    Codex,
    Exhausted,
    SignedOut,
    Status,
    Unfit,
)
from atalaya_server.agents.turn import Turns, TurnTool
from atalaya_server.ai import Assistant, AssistantError
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer
from atalaya_server.tools import Toolbox
from atalaya_server.viewer import Viewer

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
SHAPE = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
ANA = Viewer(address="127.0.0.1", person="person.ana", everyone=True)


class Fake(Client):
    """A client that plays back answers and failures, and keeps what it was asked."""

    def __init__(self, folder, *said, state="ready"):
        super().__init__(folder)
        self.said, self.asked, self.state = list(said), [], state

    async def look(self):
        return Status(self.state, "pro", [{"id": "m", "name": "M"}])

    async def run(self, ask):
        self.asked.append(ask)
        said = self.said.pop(0) if self.said else '{"ok": true}'
        if isinstance(said, Exception):
            raise said
        if callable(said):
            return await said(ask)
        return Answer(said, 10, 0, 2, 1 if ask.web else 0)

    async def login(self, told, code):
        told({"url": "https://claude.ai/x", "needs": "code"})
        good = await code == "right"
        self.state = "ready" if good else self.state
        return good

    async def logout(self):
        self.state = "signed_out"


async def plans(tmp_path, claude=(), codex=(), owner="person.ana"):
    clients = {"claude": Fake(tmp_path / "claude", *claude), "codex": Fake(tmp_path / "codex", *codex)}
    agents = Agents(tmp_path, clients)
    await agents.check()
    agents.owner = {"claude": owner, "codex": owner}
    return agents


class Key(Assistant):
    """An assistant whose OpenAI key only counts what reaches it."""

    def __init__(self, agents, key="sk-test"):
        super().__init__(Toolbox(DemoHub()), key)
        self.agents, self.paid = agents, 0

    def _session(self):
        self.paid += 1
        raise aiohttp.ClientError("the key was asked")


def test_every_part_of_atalaya_has_its_task():
    assert [task_of(m) for m in ("esports_catalog", "live_matches", "guide", "songs.reader", "spotify_ai")] == [
        "esports",
        "esports",
        "tv",
        "music",
        "music",
    ]
    assert [task_of(m) for m in ("bill_reader", "expense_reader", "nutrition", "shopping", "checkup")] == [
        "papers",
        "papers",
        "nutrition",
        "house",
        "house",
    ]


async def test_opus_answers_first_then_astra_then_the_key(tmp_path):
    agents = await plans(tmp_path, claude=[Exhausted("no more")], codex=['{"ok": true}'])
    ai = Key(agents)
    assert await ai.structured("Do it.", "now", SHAPE, web=True) == {"ok": True}
    claude, codex = agents.clients.values()
    assert (claude.asked[0].model, codex.asked[0].model) == ("claude-opus-5-6", "gpt-6.3-astra")
    assert codex.asked[0].web and codex.asked[0].schema == SHAPE and ai.paid == 0
    assert await ai.structured("Again.", "now", SHAPE) == {"ok": True}
    assert len(claude.asked) == 1  # it rests, so it is not asked in vain
    codex.said = [AgentError("broken")]
    with pytest.raises(AssistantError):
        await ai.structured("Again.", "now", SHAPE)
    assert ai.paid == 1
    assert any(row.endswith("gpt-6.3-astra plan") for day in ai.usage.days.values() for row in day)


async def test_what_is_asked_as_atalaya_starts_waits_for_the_plans(tmp_path):
    agents = await plans(tmp_path)
    for name in agents.clients:
        agents.status[name] = Status()
    model, _ = await agents.respond({"input": "now"}, 30, "game_prices")
    assert model == "claude-opus-5-6"


async def test_a_plan_that_did_not_search_is_not_believed_when_the_search_is_required(tmp_path):
    async def guessed(ask):
        return Answer('{"ok": true}')

    async def searched(ask):
        return Answer('{"ok": true}', searches=2)

    agents = await plans(tmp_path, claude=[guessed, guessed], codex=[searched, guessed])
    body = {"input": "now", "tools": [{"type": "web_search"}], "tool_choice": "required"}
    model, answer = await agents.respond(body, 30, "game_prices")
    assert model == "gpt-6.3-astra" and len(answer["output"]) == 3
    assert await agents.respond(body, 30, "game_prices") is None  # the key is asked


async def test_a_task_has_its_own_choice_and_keeps_the_rest_behind(tmp_path):
    agents = await plans(tmp_path)
    assert agents.order("esports") == [OPUS, ASTRA]
    agents.choose({"tasks": {"esports": "codex:gpt-6-luna", "house": API}, "reserve": 25})
    assert agents.order("esports") == ["codex:gpt-6-luna", OPUS, ASTRA]
    assert agents.order("house") == [] and agents.order("chat") == [OPUS, ASTRA]
    again = Agents(tmp_path, agents.clients)
    assert (again.tasks, again.reserve) == (agents.tasks, 25)
    agents.choose({"tasks": {"esports": None}})
    assert agents.tasks == {"house": API}
    for bad in (
        {"default": "bash:rm"},
        {"default": "claude:a b"},
        {"tasks": {"x": API}},
        {"reserve": 200},
        {"second": 3},
    ):
        with pytest.raises(ValueError):
            agents.choose({"reserve": 10, **bad})
    assert agents.reserve == 25  # nothing of a wrong choice is taken


async def test_the_plan_answers_only_its_owner_and_atalaya_itself(tmp_path):
    agents = await plans(tmp_path)

    async def as_(person):
        async def whose():
            return person

        mark = asking.set(whose)
        try:
            return await agents.candidates("chat")
        finally:
            asking.reset(mark)

    assert await agents.candidates("chat") == [OPUS, ASTRA]  # by itself
    assert await as_("person.ana") == [OPUS, ASTRA]
    assert await as_("person.luis") == [] and await as_(None) == []


async def test_a_reserve_is_left_until_its_window_starts_again(tmp_path):
    agents = await plans(tmp_path)
    now = agents.clock()
    agents.clients["claude"].on_windows([{"kind": "seven_day", "used": 95, "resets": now + 60}])
    assert not agents.ready("claude") and agents.ready("codex")
    agents.clock = lambda: now + 61
    assert agents.ready("claude")


async def test_a_client_signed_out_is_not_asked_and_one_that_does_not_say_stays(tmp_path):
    agents = await plans(tmp_path, claude=[SignedOut("out")])
    with pytest.raises(AgentError):
        await agents.ask(OPUS, "chat", Ask("", [{"text": "hi"}], ""))
    assert agents.status["claude"].state == "signed_out" and not agents.ready("claude")
    agents.clients["codex"].state = "unavailable"
    await agents.check()
    assert agents.ready("claude") and agents.ready("codex")


async def test_a_pdf_goes_on_to_who_can_read_it(tmp_path):
    with pytest.raises(Unfit):
        Codex.content([{"pdf": "data:application/pdf;base64,QQ=="}])
    with pytest.raises(Unfit):
        Claude.content([{"image": "data:image/heic;base64,QQ=="}])
    assert Claude.content([{"text": "a"}, {"pdf": "data:application/pdf;base64,QQ=="}])[1]["type"] == "document"
    agents = await plans(tmp_path, codex=[Unfit("no")])
    agents.choose({"default": ASTRA, "second": OPUS})
    said = {
        "input": [
            {"role": "user", "content": [{"type": "input_file", "file_data": "data:application/pdf;base64,QQ=="}]}
        ]
    }
    model, _ = await agents.respond(said, 30, "bill_reader")
    assert model == "claude-opus-5-6" and agents.ready("codex")  # it was not a fault: it does not rest


# -- the chat ------------------------------------------------------------------------------------------


async def lights(ask):
    """An agent that lists its tools and turns a light on, as the real clients do."""
    url, key = ask.tools
    async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {key}"}) as http:

        async def rpc(method, **params):
            async with http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) as answer:
                return (await answer.json())["result"]

        names = {tool["name"] for tool in (await rpc("tools/list"))["tools"]}
        assert "call_service" in names and "save_automation" not in names
        done = await rpc(
            "tools/call",
            name="call_service",
            arguments={
                "domain": "light",
                "service": "turn_on",
                "entity_ids": ["light.sofa"],
                "area_ids": [],
                "data": "{}",
            },
        )
    return Answer(f"Hecho {done['isError']}")


async def said(ai, **how):
    ask = [
        {"role": "user", "content": "hola"},
        {"role": "assistant", "content": "dime"},
        {"role": "user", "content": "luz"},
    ]
    return [event async for event in ai.chat(ask, mode="chat", viewer=ANA, actor="x", lang="es", **how)]


async def test_the_chat_uses_the_house_through_the_plan(tmp_path):
    agents = await plans(tmp_path, claude=[lights])
    ai = Key(agents)
    events = await said(ai)
    assert [event["type"] for event in events] == ["tool", "reply"]
    assert events[-1]["by"] == "claude" and ai.paid == 0
    asked = agents.clients["claude"].asked[0].parts[0]["text"]
    assert "assistant: dime" in asked and asked.endswith("luz")
    await agents.close()


async def test_a_chat_that_already_acted_is_never_asked_twice(tmp_path):
    async def breaks(ask):
        await lights(ask)
        raise AgentError("cut")

    agents = await plans(tmp_path, claude=[breaks], codex=["no"])
    with pytest.raises(AssistantError, match="half way"):
        await said(Key(agents))
    assert not agents.clients["codex"].asked
    agents.resting.clear()
    agents.clients["claude"].said = [AgentError("before doing anything")]
    assert (await said(Key(agents)))[-1]["text"] == "no"
    await agents.close()


async def test_an_echo_waits_for_nobody(tmp_path):
    agents = await plans(tmp_path)
    ai = Key(agents)
    with pytest.raises(AssistantError):
        await said(ai, hurry=True)
    assert ai.paid == 1 and not agents.clients["claude"].asked


async def test_a_turns_key_opens_its_own_tools_and_stops_with_it():
    turns = Turns()

    async def run(arguments):
        return "x", True

    async with aiohttp.ClientSession() as http:

        async def status(url, key, **headers):
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            async with http.post(url, json=body, headers={"Authorization": f"Bearer {key}", **headers}) as answer:
                return answer.status

        async with turns.open([TurnTool("a", "", {}, run)]) as (url, key):
            assert url.startswith("http://127.0.0.1:")
            assert await status(url, key) == 200
            assert await status(url, "other") == 401
            assert await status(url, key, Origin="https://evil.example") == 401
        assert await status(url, key) == 401
    await turns.close()


# -- the processes ---------------------------------------------------------------------------------------


def stand_in(folder, name, body):
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / name
    script.write_text(f"#!{sys.executable}\nimport json, os, sys\n{body}")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script)


CLAUDE = """
out = lambda frame: print(json.dumps(frame), flush=True)
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro", "email": "a@b.c"})); sys.exit()
asked = json.loads(sys.stdin.readline())["message"]["content"][0]["text"]
leaked = [k for k in os.environ if k in ("SUPERVISOR_TOKEN", "OPENAI_API_KEY")]
out({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected" if asked == "limit" else "allowed",
     "resetsAt": 4000000000, "unifiedWindows": {"seven_day": {"utilization": 0.42, "resetsAt": 4000000000}}}})
if asked == "limit": out({"type": "result", "subtype": "success", "is_error": True, "result": "You've hit your limit"})
elif asked == "out": out({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"})
elif asked == "slow":
    import time; time.sleep(30)
else: out({"type": "result", "subtype": "success", "is_error": False, "result": "x", "usage": {"input_tokens": 3},
           "structured_output": {"ok": not leaked and args[args.index("--tools") + 1] == "WebSearch" and "--restricted" in args}})
"""


async def test_claude_runs_with_nothing_of_the_house(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    client = Claude(tmp_path / "c")
    client.folder.mkdir()
    binary = stand_in(tmp_path / "bin", "claude", CLAUDE)
    client.binary = lambda: binary
    windows = []
    client.on_windows = windows.extend
    found = await client.look()
    assert (found.state, found.plan) == ("ready", "pro") and "a@b.c" not in repr(found)

    def ask(text, seconds=20):
        return client.run(Ask("i", [{"text": text}], "claude-opus-5-6", SHAPE, web=True, seconds=seconds))

    assert (await ask("go")).text == '{"ok": true}'
    assert windows[0] == {"kind": "seven_day", "used": 42, "resets": 4000000000}
    with pytest.raises(Exhausted) as limit:
        await ask("limit")
    assert limit.value.rest > 86400
    with pytest.raises(SignedOut):
        await ask("out")
    started = time.monotonic()
    with pytest.raises(AgentError, match="more than"):
        await ask("slow", 0.8)
    assert time.monotonic() - started < 8


CODEX = """
def out(frame): print(json.dumps(frame), flush=True)
for line in sys.stdin:
    frame = json.loads(line); method, params = frame.get("method"), frame.get("params") or {}
    if "id" not in frame: continue
    say = lambda result: out({"id": frame["id"], "result": result})
    if method == "account/read": say({"account": {"type": "chatgpt", "planType": "plus", "email": "a@b.c"}})
    elif method == "model/list": say({"data": [{"id": "gpt-6.3-astra", "displayName": "GPT-6.3-Astra"}, {"id": "z", "hidden": True}]})
    elif method == "account/rateLimits/read": say({"rateLimits": {"primary": {"usedPercent": 31, "windowDurationMins": 10080, "resetsAt": 5}}})
    elif method == "thread/start": say({"thread": {"id": "t"}}); web = 'web_search="live"' in sys.argv
    elif method == "turn/start":
        out({"id": 99, "method": "item/commandExecution/requestApproval", "params": {}})
        refused = "error" in json.loads(sys.stdin.readline())
        say({"turn": {}})
        if params["input"][0]["text"] == "limit":
            out({"method": "turn/completed", "params": {"turn": {"status": "failed", "error": {"codexErrorInfo": "usageLimitExceeded"}}}}); continue
        if params["input"][0]["text"] == "draw":
            home = os.path.join(os.environ["CODEX_HOME"], "generated_images", "t"); os.makedirs(home); copy = os.path.join(home, "a.png"); open(copy, "w").close()
            able = "image_generation" not in sys.argv
            out({"method": "item/completed", "params": {"item": {"type": "imageGeneration", "result": "cGFpbnRlZA==" if able else "", "savedPath": copy}}})
        out({"method": "item/completed", "params": {"item": {"type": "webSearch"}}})
        out({"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": json.dumps({"ok": refused and web and "outputSchema" in params})}}})
        out({"method": "turn/completed", "params": {"turn": {"status": "completed"}}})
    elif method == "account/login/start": say({"verificationUrl": "https://auth.openai.com/codex/device", "userCode": "AB-1", "loginId": "l"}); out({"method": "account/login/completed", "params": {"success": True}})
    else: say({})
"""


async def test_codex_runs_with_every_permission_refused(tmp_path):
    client = Codex(tmp_path / "c")
    client.folder.mkdir()
    binary = stand_in(tmp_path / "bin", "codex", CODEX)
    client.binary = lambda: binary
    found = await client.look()
    assert (found.state, found.plan, found.models) == (
        "ready",
        "plus",
        [{"id": "gpt-6.3-astra", "name": "GPT-6.3-Astra"}],
    )
    assert found.windows == [{"kind": "seven_day", "used": 31, "resets": 5}]
    answer = await client.run(Ask("i", [{"text": "go"}], "gpt-6.3-astra", SHAPE, web=True))
    assert (answer.text, answer.searches) == ('{"ok": true}', 1)
    with pytest.raises(Exhausted):
        await client.run(Ask("i", [{"text": "limit"}], "gpt-6.3-astra"))
    drawn = await client.run(Ask("i", [{"text": "draw"}], "gpt-6.3-astra", draws=True))
    assert drawn.pictures == [b"painted"]
    assert not list((client.folder / "generated_images").iterdir())  # its own copy is not left behind
    assert not (await client.run(Ask("i", [{"text": "draw"}], "gpt-6.3-astra"))).pictures  # only when it is asked to
    shown = {}
    assert await client.login(shown.update, asyncio.get_running_loop().create_future())
    assert shown["code"] == "AB-1"


async def test_only_codex_draws_and_only_for_its_owner(tmp_path):
    agents = await plans(tmp_path, claude=["no"], codex=["done", "done"])
    assert (await agents.draw("i", "a cat", "music", 20)).text == "done"
    asked = agents.clients["codex"].asked[0]
    assert asked.draws and asked.model == "gpt-6.3-astra" and not agents.clients["claude"].asked

    async def somebody():
        return "person.leo"

    mark = asking.set(somebody)
    with pytest.raises(AgentError):
        await agents.draw("i", "a cat", "music", 20)
    asking.reset(mark)
    agents.clients["codex"].state = "signed_out"
    await agents.check()
    with pytest.raises(AgentError):
        await agents.draw("i", "a cat", "music", 20)


# -- Settings ----------------------------------------------------------------------------------------------


@pytest.fixture
async def page(aiohttp_client, tmp_path):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB)
    toolbox = Toolbox(hub)
    agents = await plans(tmp_path)
    ai = Assistant(toolbox, "sk-test")
    ai.agents = agents
    routes.setup(app, agents, assistant_routes._viewer, assistant_routes._same_origin)
    assistant_routes.setup(app, toolbox, ai, MCPServer(toolbox, "t" * 40))
    client = await aiohttp_client(app)
    client.agents, client.hub = agents, hub
    return client


async def test_settings_signs_in_chooses_and_leaves(page):
    origin = {"Origin": f"http://{page.host}:{page.port}"}
    agents = page.agents
    agents.owner.clear()
    agents.clients["claude"].state = "signed_out"
    assert (await page.post("/api/agents/claude/login")).status == 403  # no page of ours asked it
    for code, state in (("wrong", "signed_out"), ("right", "ready")):
        started = await (await page.post("/api/agents/claude/login", headers=origin)).json()
        assert started["clients"][0]["state"] == "signing_in"
        await asyncio.sleep(0)
        assert (await page.post("/api/agents/claude/code", json={"code": "a b"}, headers=origin)).status == 400
        assert (await page.post("/api/agents/claude/code", json={"code": code}, headers=origin)).status == 200
        await agents.logins["claude"]["task"]
        await agents.check()
        shown = (await (await page.get("/api/agents")).json())["clients"][0]
        assert (shown["state"], shown["failed"]) == (state, code == "wrong")
    assert agents.owner["claude"].startswith("person.")
    answer = await page.put("/api/agents", json={"tasks": {"esports": ASTRA}}, headers=origin)
    assert (await answer.json())["tasks"]["esports"] == ASTRA
    assert (await page.put("/api/agents", json={"tasks": {"esports": "x"}}, headers=origin)).status == 400
    assert (await page.post("/api/agents/nobody/login", headers=origin)).status == 404
    left = await (await page.delete("/api/agents/claude", headers=origin)).json()
    assert left["clients"][0]["state"] == "signed_out" and "claude" not in agents.owner


async def test_only_the_owner_sees_the_plans(page):
    page.hub.sees_everyone = frozenset()
    assert (await page.get("/api/agents")).status == 403


def test_the_sign_ins_stay_out_of_backups_and_the_clients_in_the_image():
    root = WEB.parent
    assert '- "*_atalaya/agents"' in (root / "config.yaml").read_text()
    image = (root / "Dockerfile").read_text()
    assert image.count("sha256sum -c -") == 2 and "claude-code" in image
    assert accounts.CHECK_SECONDS <= 6 * 3600


def test_what_is_kept_holds_no_secret(tmp_path):
    agents = Agents(tmp_path, {"claude": Fake(tmp_path / "claude")})
    agents.choose({"reserve": 10})
    kept = tmp_path / "choice.json"
    assert set(json.loads(kept.read_text())) == {"default", "second", "tasks", "reserve", "owner"}
    assert kept.stat().st_mode & 0o077 == 0
