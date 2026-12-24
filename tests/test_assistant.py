import json
from datetime import datetime
from pathlib import Path

import pytest
from atalaya_server import assistant_routes
from atalaya_server.ai import MAX_MESSAGE_CHARS, Assistant, AssistantError, uncited
from atalaya_server.ai_usage import counted
from atalaya_server.app import create_app
from atalaya_server.appliances import ApplianceError, control, find_appliances, program_label, running_hours, status
from atalaya_server.automation import ConfigError, to_yaml, validate_automation, validate_script
from atalaya_server.creations import CreationError, Creations
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer, load_token
from atalaya_server.policy import PolicyError, check_scope, validate_call
from atalaya_server.tools import CHAT, MCP, VOICE, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
TOKEN = "t" * 40
OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)


class FakeAssistant(Assistant):
    """OpenAI stand-in: plays back canned Responses API answers and records what it was sent."""

    def __init__(self, toolbox, script):
        super().__init__(toolbox, "sk-test")
        self.script = list(script)
        self.sent = []

    async def _post(self, path, body):
        self.sent.append((path, body))
        return self.script.pop(0)

    async def _open_call(self, sdp, session):
        self.sent.append(("/realtime/calls", {"sdp": sdp, "session": session}))
        return "v=0\r\nanswer"


async def test_a_picture_goes_to_the_model_after_the_text():
    """structured() with an image (the PC's screen for the board): one user message, the text, then the picture."""
    answer = {"output": [{"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]}]}
    assistant = FakeAssistant(Toolbox(DemoHub()), [answer, answer, answer])

    async def post(path, body, seconds=None):
        assistant.sent.append((path, body))
        return assistant.script.pop(0)

    assistant._post = post  # noqa: SLF001 - structured() also says how long it may take
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    picture = "data:image/jpeg;base64,QUJD"
    assert await assistant.structured("Read the scoreboard.", "x" * 9000, schema, web=True, image=picture) == {
        "ok": True
    }
    _path, body = assistant.sent[0]
    (message,) = body["input"]
    text, image = message["content"]
    assert message["role"] == "user" and text == {"type": "input_text", "text": "x" * MAX_MESSAGE_CHARS}
    assert image == {"type": "input_image", "image_url": picture, "detail": "high"}
    assert body["tools"] == [{"type": "web_search"}]
    assert "tool_choice" not in body
    await assistant.structured("No picture.", "hello", schema)
    assert assistant.sent[1][1]["input"] == "hello"  # without one, the text alone as before
    await assistant.structured("Check the web.", "GSL", schema, web="required")
    assert assistant.sent[2][1]["tool_choice"] == "required"
    assert assistant.sent[2][1]["tools"] == [{"type": "web_search"}]


async def test_what_nobody_waits_for_goes_first_at_the_slow_tier(monkeypatch):
    assistant = Assistant(None, "key")
    sent = []

    async def post(_path, body, _seconds=None):
        sent.append(body.get("service_tier"))
        if len(sent) == 2:
            raise AssistantError("no room for it now")
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]}

    monkeypatch.setattr(assistant, "_post", post)
    await assistant.structured("Look.", "x", {}, patient=True)
    assert sent == ["flex"]
    await assistant.structured("Look.", "x", {}, patient=True)
    assert sent == ["flex", "flex", None]  # asked again as usual


def test_only_searches_are_counted_as_paid():
    did = [{"type": "web_search_call", "action": {"type": kind}} for kind in ("search", "open_page", "find_in_page")]
    assert counted({}, {"output": did})["web"] == 1


def test_citations_are_taken_out_of_what_is_read_and_said():
    cited = "Vuelve el 15. ([lolesports.com](https://lolesports.com/a_(b)?utm_source=openai), [x.com](https://x.com/1))"
    assert uncited(cited) == "Vuelve el 15."
    assert uncited("Lo dice [la FIDE](https://fide.com/x) hoy (a las 12)") == "Lo dice la FIDE hoy (a las 12)"
    assert uncited("Empieza hoy \ue200cite\ue202turn0search0\ue201.") == "Empieza hoy."
    # An address keeps everything but the tracking; other values and brackets are left alone.
    assert uncited(
        {
            "url": "https://a.es/x?utm_source=openai",
            "more": ["https://a.es/?utm_source=openai&v=1", "https://a.es/?v=1&utm_source=openai", "[FR] GSL", 3, None],
        }
    ) == {"url": "https://a.es/x", "more": ["https://a.es/?v=1", "https://a.es/?v=1", "[FR] GSL", 3, None]}


async def test_only_an_answer_from_the_web_loses_its_citations():
    text = '{"title": "Hoy ([a.es](https://a.es))"}'
    assistant = FakeAssistant(Toolbox(DemoHub()), [reply(text), reply(text)])

    async def post(_path, _body, seconds=None):
        return assistant.script.pop(0)

    assistant._post = post  # noqa: SLF001
    assert await assistant.structured("x", "y", {}, web="required") == {"title": "Hoy"}
    assert await assistant.structured("x", "y", {}) == {"title": "Hoy ([a.es](https://a.es))"}


def function_call(name, arguments, call_id="c1"):
    return {"type": "function_call", "name": name, "arguments": json.dumps(arguments), "call_id": call_id}


def reply(text):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


@pytest.fixture
def hub():
    return DemoHub()


@pytest.fixture
def toolbox(hub):
    return Toolbox(hub)


def make_client(aiohttp_client, hub, assistant=None):
    toolbox = assistant.toolbox if assistant else Toolbox(hub)
    app = create_app(hub, static_dir=WEB, language="es")
    assistant_routes.setup(app, toolbox, assistant or Assistant(toolbox, None), MCPServer(toolbox, TOKEN))
    return aiohttp_client(app)


def origin(client):
    return {"Origin": f"http://{client.host}:{client.port}"}


# ---- appliances -----------------------------------------------------------------


def test_appliances_are_found_by_integration_and_kind(hub):
    found = {item.id: item for item in find_appliances(hub.entities, hub.states)}
    assert {item.kind for item in found.values()} == {"oven", "hob", "dishwasher", "washer", "tv", "thermomix"}
    assert found["placa_de_induccion"].kind == "hob"
    oven = found["horno"]
    assert oven.roles["status"] == "sensor.horno_operation_state"
    assert oven.roles["active_program"] == "select.horno_active_program"
    assert oven.roles["temperature"] == "sensor.horno_current_oven_cavity_temperature"
    now = status(oven, hub.states)
    assert now["running"] and now["program_label"] == "Hot air" and 0 < now["remaining_minutes"] <= 26


def lg_washer(states_now: dict[str, str], attributes: dict[str, dict] | None = None):
    """An LG ThinQ washer as Home Assistant gives it: its time left is the time it finishes."""
    entities = {
        "sensor.lavadora_current_status": {"platform": "lg_thinq", "device": "Lavadora", "area": "galeria"},
        "sensor.lavadora_remaining_time": {"platform": "lg_thinq", "device": "Lavadora", "area": "galeria"},
        "sensor.lavadora_total_time": {"platform": "lg_thinq", "device": "Lavadora", "area": "galeria"},
        "switch.lavadora_power": {"platform": "lg_thinq", "device": "Lavadora", "area": "galeria"},
    }
    attributes = {
        "sensor.lavadora_remaining_time": {"device_class": "timestamp"},
        "sensor.lavadora_total_time": {"device_class": "duration", "unit_of_measurement": "min"},
        **(attributes or {}),
    }
    states = {entity: {"s": state, "a": attributes.get(entity, {})} for entity, state in states_now.items()}
    (washer,) = find_appliances(entities, states)
    return washer, states


def test_an_lg_washer_s_time_left_is_the_time_it_finishes():
    washer, states = lg_washer(
        {
            "sensor.lavadora_current_status": "rinsing",
            "sensor.lavadora_remaining_time": "2026-12-07T13:21:31+00:00",
            "sensor.lavadora_total_time": "59",
            "switch.lavadora_power": "off",  # LG says off all through the wash
        }
    )
    assert washer.roles["total"] == "sensor.lavadora_total_time"
    now = status(washer, states, datetime.fromisoformat("2026-12-07T12:51:31+00:00"))
    assert now["running"] and now["state"] == "rinsing"
    assert now["remaining_minutes"] == 30
    assert now["progress_pct"] == pytest.approx(49.2, abs=0.1)


def test_an_lg_washer_out_of_the_cloud_is_off():
    washer, states = lg_washer(
        {
            "sensor.lavadora_current_status": "unavailable",
            "sensor.lavadora_remaining_time": "unavailable",
            "sensor.lavadora_total_time": "unavailable",
            "switch.lavadora_power": "unavailable",
        }
    )
    now = status(washer, states)
    assert now["state"] == "power_off" and not now["running"]
    assert now["remaining_minutes"] is None and now["progress_pct"] is None


def test_program_labels_read_like_words():
    assert program_label("dishcare_dishwasher_program_eco_50") == "Eco 50"
    assert program_label("BSH.Common.Program.Foo") == "BSH.Common.Program.Foo"
    assert program_label(None) is None


def test_controls_map_to_the_appliance_own_entities(hub):
    found = {item.id: item for item in find_appliances(hub.entities, hub.states)}
    start = control(found["lavavajillas"], "start", "dishcare_dishwasher_program_quick_45")
    assert (start.domain, start.service, start.entity_id) == (
        "select",
        "select_option",
        "select.lavavajillas_active_program",
    )
    assert control(found["lavadora"], "start").data == {"option": "start"}
    assert control(found["horno"], "stop").entity_id == "button.horno_stop_program"
    with pytest.raises(ApplianceError):
        control(found["placa_de_induccion"], "power_on")
    with pytest.raises(ApplianceError):
        control(found["lavavajillas"], "start")  # no program named and none selected given


def test_running_hours_split_by_day():
    from atalaya_server.appliances import Appliance

    washer = Appliance("w", "W", "washer", "lg_thinq", None)
    changes = [(0.0, "power_off"), (3600.0, "running"), (9000.0, "end")]
    assert running_hours(washer, changes, 0, 10000, [0, 7200, 10000]) == pytest.approx([1.0, 0.5])


# ---- policy -----------------------------------------------------------------------


def test_buttons_and_selects_only_for_appliances(hub):
    domain, _service, target, _data = validate_call(
        {"domain": "button", "service": "press", "target": {"entity_id": "button.horno_stop_program"}}
    )
    check_scope(domain, target, hub.entities)
    hub.entities["button.zigbee_restart"] = {"platform": "smlight"}
    with pytest.raises(PolicyError):
        check_scope("button", {"entity_id": ["button.zigbee_restart"]}, hub.entities)
    with pytest.raises(PolicyError):
        validate_call({"domain": "lock", "service": "unlock", "target": {"entity_id": "lock.door"}})


# ---- generated automations ------------------------------------------------------


def automation(**overrides):
    config = {
        "alias": "Lavadora al salir",
        "triggers": [{"trigger": "state", "entity_id": "person.ana", "from": "home", "to": "not_home"}],
        "conditions": [{"condition": "state", "entity_id": "binary_sensor.lavadora_remote_start", "state": "on"}],
        "actions": [
            {
                "action": "select.select_option",
                "target": {"entity_id": "select.lavadora_operation"},
                "data": {"option": "start"},
            }
        ],
    }
    return {**config, **overrides}


def test_a_sensible_automation_passes_and_reads_as_yaml(hub):
    config, warnings = validate_automation(automation(), hub.entities)
    assert warnings == []
    assert config["mode"] == "single" and config["id"].isdigit()
    text = to_yaml(config)
    assert "alias: Lavadora al salir" in text and "- trigger: state" in text and "from: home" in text


@pytest.mark.parametrize(
    "actions",
    [
        [{"action": "lock.unlock", "target": {"entity_id": "lock.puerta"}}],
        [{"action": "homeassistant.restart"}],
        [{"action": "shell_command.anything"}],
        [{"event": "something"}],
        [{"device_id": "abc", "domain": "light", "type": "turn_on"}],
        [{"action": "{{ 'lock.unlock' }}"}],
        [{"choose": [{"conditions": [], "sequence": [{"action": "alarm_control_panel.alarm_disarm"}]}]}],
        [{"action": "light.turn_on", "target": {"entity_id": "switch.terraza_riego"}}],
        [{"action": "button.press", "target": {"entity_id": "button.zigbee_restart"}}],
    ],
)
def test_automations_cannot_do_what_the_dashboard_cannot(hub, actions):
    hub.entities["button.zigbee_restart"] = {"platform": "smlight"}
    with pytest.raises(ConfigError):
        validate_automation(automation(actions=actions), hub.entities)


def test_scripts_get_an_id_from_their_name(hub):
    object_id, config, warnings = validate_script(
        {
            "alias": "Cena en la terraza",
            "sequence": [{"action": "light.turn_on", "target": {"entity_id": "light.no_existe"}}],
        },
        hub.entities,
    )
    assert object_id == "cena_en_la_terraza" and config["mode"] == "single"
    assert warnings and "does not exist" in warnings[0]


# ---- tools ---------------------------------------------------------------------------


async def test_tools_switch_things_and_estimate_energy(toolbox, hub):
    context = Context(hub, OWNER, CHAT, "test")
    await toolbox.run(
        "call_service", {"domain": "light", "service": "turn_on", "entity_id": ["light.salon_lectura"]}, context
    )
    assert hub.states["light.salon_lectura"]["s"] == "on"
    await toolbox.run(
        "control_appliance", {"appliance": "lavavajillas", "action": "start", "program": "eco 50"}, context
    )
    assert hub.states["sensor.lavavajillas_operation_state"]["s"] == "run"

    energy = await toolbox.run("appliance_energy", {"appliance": "lavavajillas", "days": 3}, context)
    report = energy["energy"][0]
    assert report["method"] == "estimated" and len(report["days"]) == 3
    assert report["total_kwh"] > 0 and report["month_cost_projection"] > 0

    with pytest.raises(ToolError):
        await toolbox.run("save_automation", {"config": automation()}, context)  # MCP only


async def test_automatic_mode_is_a_tool(toolbox, hub):
    context = Context(hub, OWNER, CHAT, "10.0.0.2")
    with pytest.raises(ToolError, match="not available"):
        await toolbox.run("automatic_mode", {"action": "resume"}, context)

    class Autopilot:
        actors: list[str] = []

        async def describe(self):
            return {"auto": False, "items": [{"kind": "climate_manual"}]}

        async def resume(self, actor):
            self.actors.append(actor)
            return {"resumed": ["climate_manual"], "auto": True, "items": []}

    toolbox.autopilot = Autopilot()
    assert (await toolbox.run("automatic_mode", {"action": "status"}, context))["auto"] is False
    assert toolbox.autopilot.actors == []
    assert (await toolbox.run("automatic_mode", {"action": "resume"}, context))["resumed"] == ["climate_manual"]
    assert toolbox.autopilot.actors == ["10.0.0.2 (chat)"]


async def test_presence_follows_the_viewer(toolbox, hub):
    guest = Viewer(address="10.0.0.9", person="person.leo", everyone=False)
    found = await toolbox.run("search_entities", {"domain": "person"}, Context(hub, guest, VOICE, "x"))
    assert [item["entity_id"] for item in found["entities"]] == ["person.leo"]
    assert "person.ana" not in toolbox.brief(guest)


# ---- MCP -------------------------------------------------------------------------------


async def test_mcp_needs_the_token_and_lists_tools(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
    assert (await client.post("/mcp", json=rpc)).status == 401
    auth = {"Authorization": f"Bearer {TOKEN}"}
    answer = await (await client.post("/mcp", json=rpc, headers=auth)).json()
    assert answer["result"]["protocolVersion"] == "2025-06-18"
    assert answer["result"]["serverInfo"]["name"] == "atalaya"

    note = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert (await client.post("/mcp", json=note, headers=auth)).status == 202
    tools = await (
        await client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=auth)
    ).json()
    names = {tool["name"] for tool in tools["result"]["tools"]}
    assert {"home_overview", "call_service", "save_automation", "appliance_energy"} <= names

    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "save_automation", "arguments": {"config": automation()}},
    }
    saved = await (await client.post("/mcp", json=call, headers=auth)).json()
    assert saved["result"]["isError"] is False
    assert "automation.lavadora_al_salir" in hub.states

    bad = {
        **call,
        "id": 4,
        "params": {
            "name": "call_service",
            "arguments": {
                "domain": "lock",
                "service": "unlock",
                "entity_id": ["lock.x"],
                "area_id": None,
                "data": None,
            },
        },
    }
    refused = await (await client.post("/mcp", json=bad, headers=auth)).json()
    assert refused["result"]["isError"] is True

    foreign = await client.post("/mcp", json=rpc, headers={**auth, "Origin": "https://evil.example"})
    assert foreign.status == 403


def test_the_mcp_token_is_kept(tmp_path):
    first = load_token("", tmp_path / "token")
    assert len(first) >= 32 and load_token(None, tmp_path / "token") == first
    assert load_token("mine", tmp_path / "token") == "mine"


# ---- the assistant over HTTP ----------------------------------------------------------


async def read_events(response):
    return [json.loads(line) for line in (await response.text()).splitlines() if line.strip()]


async def test_chat_runs_tools_until_it_answers(aiohttp_client, hub):
    toolbox = Toolbox(hub)
    assistant = FakeAssistant(
        toolbox,
        [
            {
                "output": [
                    function_call(
                        "call_service",
                        {
                            "domain": "light",
                            "service": "turn_off",
                            "entity_id": None,
                            "area_id": ["salon"],
                            "data": None,
                        },
                    )
                ]
            },
            reply("Hecho, salón a oscuras."),
        ],
    )
    client = await make_client(aiohttp_client, hub, assistant)
    response = await client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "apaga el salón"}], "lang": "es"},
        headers=origin(client),
    )
    events = await read_events(response)
    assert [event["type"] for event in events] == ["tool", "reply"]
    assert events[0]["ok"] and events[1]["text"] == "Hecho, salón a oscuras."
    assert all(hub.states[e]["s"] == "off" for e in hub.states if e.startswith("light.salon_"))
    path, body = assistant.sent[0]
    assert path == "/responses" and body["store"] is False and "light.salon_sofa" in body["instructions"]
    # The second turn carries the tool's answer back to the model.
    assert assistant.sent[1][1]["input"][-1]["type"] == "function_call_output"


async def test_build_mode_returns_a_draft_and_the_page_saves_it(aiohttp_client, hub):
    assistant = FakeAssistant(
        Toolbox(hub), [{"output": [function_call("propose_automation", {"config": automation()})]}, reply("Listo.")]
    )
    client = await make_client(aiohttp_client, hub, assistant)
    response = await client.post(
        "/api/ai/chat",
        json={"mode": "build", "messages": [{"role": "user", "content": "cuando salga…"}]},
        headers=origin(client),
    )
    events = await read_events(response)
    assert events[0]["type"] == "draft" and "automation.lavadora_al_salir" not in hub.states
    assert "automation workshop" in assistant.sent[0][1]["instructions"]

    draft = events[0]["draft"]
    saved = await client.post(
        "/api/ai/save", json={"kind": draft["kind"], "config": draft["config"]}, headers=origin(client)
    )
    assert (await saved.json())["ok"] and "automation.lavadora_al_salir" in hub.states


async def test_the_assistant_refuses_other_sites_and_works_without_a_key(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    message = {"messages": [{"role": "user", "content": "hola"}]}
    assert (await client.post("/api/ai/chat", json=message)).status == 403
    assert (await client.post("/api/ai/chat", json=message, headers={"Origin": "https://evil.example"})).status == 403
    answer = await client.post("/api/ai/chat", json=message, headers=origin(client))
    assert answer.status == 503

    ws = await client.ws_connect("/api/ws", headers=origin(client))
    snapshot = await ws.receive_json()
    assert snapshot["assistant"] == {
        "enabled": False,
        "model": None,
        "voice_model": None,
        "quick_model": None,
        "https_port": None,
    }
    assert {item["kind"] for item in snapshot["appliances"]} >= {"oven", "washer"}
    await ws.close()


async def test_voice_opens_the_call_and_relays_tools(aiohttp_client, hub):
    assistant = FakeAssistant(Toolbox(hub), [])
    client = await make_client(aiohttp_client, hub, assistant)
    offer = "v=0\r\noffer"
    call = await (await client.post("/api/ai/voice", json={"lang": "es", "sdp": offer}, headers=origin(client))).json()
    assert call == {"ok": True, "sdp": "v=0\r\nanswer"}  # the page never sees a key
    sent = assistant.sent[0][1]
    assert sent["sdp"] == offer
    config = sent["session"]
    assert config["audio"]["input"]["turn_detection"]["type"] == "semantic_vad"
    assert "save_automation" not in {tool["name"] for tool in config["tools"]}

    tool = await client.post(
        "/api/ai/tool",
        json={
            "name": "control_appliance",
            "arguments": {"appliance": "tv_salon", "action": "power_on", "program": None, "value": None},
        },
        headers=origin(client),
    )
    assert (await tool.json())["ok"] and hub.states["media_player.tv_salon"]["s"] == "on"
    forbidden = await client.post("/api/ai/tool", json={"name": "save_script", "arguments": {}}, headers=origin(client))
    assert (await forbidden.json())["ok"] is False


async def test_energy_and_mcp_details_for_the_page(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    energy = await (await client.get("/api/appliances/energy?days=2", headers=origin(client))).json()
    assert {item["appliance"] for item in energy["energy"]} >= {"horno", "lavadora", "tv_salon"}
    details = await (await client.get("/api/ai/mcp", headers=origin(client))).json()
    assert details["token"] == TOKEN  # the demo visitor is the owner


async def test_openai_errors_read_plainly(hub):
    assistant = Assistant(Toolbox(hub), None)
    with pytest.raises(AssistantError, match="no OpenAI key"):
        await assistant._post("/responses", {})


def test_tool_lists_per_audience(toolbox):
    assert "save_automation" in {tool.name for tool in toolbox.for_audience(MCP)}
    assert "save_automation" not in {tool.name for tool in toolbox.for_audience(CHAT)}


async def test_the_page_reads_energy_without_an_origin_but_other_sites_cannot(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    assert (await client.get("/api/appliances/energy", headers={"Sec-Fetch-Site": "same-origin"})).status == 200
    assert (await client.get("/api/appliances/energy", headers={"Sec-Fetch-Site": "cross-site"})).status == 403
    assert (await client.get("/api/ai/mcp", headers={"Origin": "https://evil.example"})).status == 403


async def test_a_metered_washer_reports_what_it_measured(toolbox, hub):
    washer = toolbox.appliance("lavadora")
    assert washer.energy_sensor == "sensor.lavadora_energy_today"  # not "last month"
    report = await toolbox.energy(washer, 3)
    assert report["method"] == "measured"
    assert report["month_kwh"] == 4.51 and report["month_cost"] == pytest.approx(0.68)


def test_an_unreachable_appliance_reads_offline(hub):
    for entity_id in [e for e in hub.states if e.startswith(("sensor.lavavajillas_", "switch.lavavajillas_"))]:
        hub.states[entity_id] = {**hub.states[entity_id], "s": "unavailable"}
    dishwasher = next(item for item in find_appliances(hub.entities, hub.states) if item.id == "lavavajillas")
    assert status(dishwasher, hub.states)["state"] == "offline"


async def test_voice_needs_an_offer(aiohttp_client, hub):
    assistant = FakeAssistant(Toolbox(hub), [])
    client = await make_client(aiohttp_client, hub, assistant)
    response = await client.post("/api/ai/voice", json={"lang": "es"}, headers=origin(client))
    assert response.status == 502 and "offer" in (await response.json())["error"]
    assert assistant.sent == []


# ---- what the assistant wrote: whose it is, and deleting it ------------------------


async def test_a_saved_draft_belongs_to_whoever_saved_it_and_can_be_given_and_deleted(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    creations = client.app[assistant_routes.TOOLBOX].creations
    saved = await client.post(
        "/api/ai/save", json={"kind": "automation", "config": automation()}, headers=origin(client)
    )
    object_id = (await saved.json())["object_id"]
    assert [(item["kind"], item["id"], item["person"]) for item in creations.items] == [
        ("automation", object_id, "person.ana")
    ]
    listed = creations.describe(hub.states)
    assert [person["name"] for person in listed["people"]] == ["Ana", "Leo"]

    path = f"/api/ai/creations/automation/{object_id}"
    given = await client.put(path, json={"person": "person.leo"}, headers=origin(client))
    assert (await given.json())["item"]["person"] == "person.leo"
    assert (await client.put(path, json={"person": "person.nobody"}, headers=origin(client))).status == 400
    assert (await client.put(path, json={"person": None}, headers=origin(client))).status == 200
    assert creations.items[0]["person"] is None

    # Saving it again keeps its day, and gives it to whoever saves it only because it was nobody's.
    again = {"kind": "automation", "config": automation(id=object_id)}
    await client.post("/api/ai/save", json=again, headers=origin(client))
    assert len(creations.items) == 1 and creations.items[0]["person"] == "person.ana"

    assert (await client.delete(path)).status == 403  # another site
    assert "automation.lavadora_al_salir" in hub.states
    assert (await client.delete(path, headers=origin(client))).status == 200
    assert "automation.lavadora_al_salir" not in hub.states and creations.items == []


async def test_only_what_the_assistant_wrote_can_be_deleted(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    gone = await client.delete("/api/ai/creations/automation/clima_controlador", headers=origin(client))
    assert gone.status == 404 and "automation.clima_controlador" in hub.states
    assert (await client.delete("/api/ai/creations/light/salon", headers=origin(client))).status == 404
    given = await client.put(
        "/api/ai/creations/script/buenas_noches", json={"person": "person.ana"}, headers=origin(client)
    )
    assert given.status == 404


def test_creations_are_kept_and_forget_what_home_assistant_no_longer_has(tmp_path):
    path = tmp_path / "creations.json"
    creations = Creations(path)
    creations.record("automation", "1", "Luz", "Enciende la luz", "person.ana", now=1000)
    creations.record("script", "siesta", "Siesta", "Baja la persiana", None, now=1000)
    assert [item["id"] for item in Creations(path).items] == ["1", "siesta"]

    states = {"automation.luz": {"s": "on", "a": {"id": "1"}}, "light.salon": {"s": "on", "a": {}}}
    creations.prune(states, now=1000 + 60)  # just saved: Home Assistant may not show it yet
    assert len(creations.items) == 2
    creations.prune(states, now=1000 + 2 * 3600)
    assert [item["id"] for item in Creations(path).items] == ["1"]
    with pytest.raises(CreationError):
        creations.forget("script", "siesta")
