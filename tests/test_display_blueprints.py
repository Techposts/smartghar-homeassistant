"""The eight PixelDisplay blueprints (lap F2).

Checked here, with Home Assistant's own blueprint schema and the real integration services
(HTTP to the display is mocked; payloads are hand-made from the firmware's source):
  * the YAML parses and passes AUTOMATION_BLUEPRINT_SCHEMA and Blueprint.validate();
  * every `!input` points at a declared input, and every input has a name;
  * every smartghar.display_* call exists in services.yaml, with only its fields;
  * no hard-coded entity id and no secret-looking key;
  * each blueprint is run end to end and the body the display would receive is asserted,
    including hostile text (Hindi, 200 characters) that must come out Latin and inside the limits.
Nothing here ran on a real Home Assistant or a real display.
"""
from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from homeassistant.components.automation import DOMAIN as AUTOMATION_DOMAIN
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint import models
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml_dict
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import calls
from .fixtures import HUB_ID
from .fixtures_display import DISPLAY_INFO, display_devices_v3

ROOT = Path(__file__).parent.parent
BP_DIR = ROOT / "blueprints" / "automation" / "smartghar"
# Home Assistant's own loader: a plain-YAML slip (an unquoted ": " in a description) in lap F1 made the whole file unloadable
SERVICES = load_yaml_dict(str(ROOT / "custom_components" / "smartghar" / "services.yaml"))
NAMES = sorted(p.name for p in BP_DIR.glob("display-*.yaml"))
CMD = "/api/v1/devices/1/command"
HINDI = "\u0928\u092e\u0938\u094d\u0924\u0947 \u0918\u0930"  # "namaste ghar"

# firmware limits (schema `limits`): message 95 bytes, slot value 24, label 16
MESSAGE_MAX, VALUE_MAX, LABEL_MAX = 95, 24, 16
ENTITY_DOMAINS = (
    "sensor|binary_sensor|switch|light|media_player|calendar|text|event|number|select|climate|cover|"
    "input_boolean|input_number|input_text|automation|script|person|device_tracker|weather|lock|fan"
)
ENTITY_ID_RE = re.compile(rf"^(?:{ENTITY_DOMAINS})\.[a-z0-9_]+$")


def test_services_yaml_loads_and_describes_every_display_service() -> None:
    for service in ("display_message", "display_clear", "display_push", "display_card",
                    "display_counter", "display_command"):
        assert SERVICES[service]["fields"]["entity_id"]["required"] is True


def test_there_are_eight_display_blueprints() -> None:
    assert NAMES == [
        "display-calendar-next.yaml", "display-door-open.yaml", "display-doorbell.yaml",
        "display-energy-live.yaml", "display-now-playing.yaml", "display-show-entity.yaml",
        "display-tank-low.yaml", "display-washer-done.yaml",
    ]


def _walk(node: Any):
    yield node
    if isinstance(node, dict):
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _service_calls(data: dict) -> list[dict]:
    found = []
    for n in _walk(data):
        if isinstance(n, dict) and isinstance(n.get("action"), str) and n["action"].startswith("smartghar."):
            found.append(n)
    return found


def _is_input(v: Any) -> bool:
    return type(v).__name__ == "Input"


def _load(name: str) -> dict:
    return load_yaml_dict(str(BP_DIR / name))


@pytest.mark.parametrize("name", NAMES)
def test_passes_home_assistants_own_blueprint_schema(name: str) -> None:
    bp = models.Blueprint(_load(name), expected_domain=AUTOMATION_DOMAIN, schema=AUTOMATION_BLUEPRINT_SCHEMA)
    assert bp.validate() is None
    assert bp.metadata["name"].startswith("SmartGhar PixelDisplay - ")
    assert bp.metadata["source_url"].endswith(f"/{name}")


@pytest.mark.parametrize("name", NAMES)
def test_inputs_are_declared_named_and_a_display_is_asked_for(name: str) -> None:
    data = _load(name)
    declared = data["blueprint"]["input"]
    used = {n.name for n in _walk({k: v for k, v in data.items() if k != "blueprint"}) if _is_input(n)}
    assert used <= set(declared), used - set(declared)
    for key, spec in declared.items():
        assert spec.get("name"), key
        assert "selector" in spec, key
    assert declared["display"]["selector"]["entity"]["filter"] == [
        {"integration": "smartghar", "domain": "text"}]


@pytest.mark.parametrize("name", NAMES)
def test_service_calls_exist_with_real_field_names(name: str) -> None:
    data = _load(name)
    calls_found = _service_calls(data)
    assert calls_found, "a display blueprint must call a display service"
    for call in calls_found:
        service = call["action"].split(".", 1)[1]
        assert service in {"display_push", "display_card", "display_command", "display_counter",
                           "display_message", "display_clear"}, service
        fields = SERVICES[service]["fields"]
        sent = set(call["data"])
        assert sent <= set(fields), (service, sent - set(fields))
        required = {k for k, v in fields.items() if v.get("required")}
        assert required <= sent, (service, required - sent)


@pytest.mark.parametrize("name", NAMES)
def test_no_hard_coded_entity_ids_or_secrets(name: str) -> None:
    data = _load(name)
    for n in _walk({k: v for k, v in data.items() if k != "blueprint"}):
        if isinstance(n, str):
            assert not ENTITY_ID_RE.match(n), n
    text = (BP_DIR / name).read_text().lower()
    for word in ("token", "password", "api_key", "apikey", "secret", "bearer"):
        assert word not in text, word
    assert not re.search(r"\bhttps?://(?!github\.com/Techposts/)", (BP_DIR / name).read_text())


@pytest.mark.parametrize("name", NAMES)
def test_defaults_are_latin_and_inside_the_firmware_limits(name: str) -> None:
    data = _load(name)
    limits = {"message": MESSAGE_MAX, "text": MESSAGE_MAX, "label": LABEL_MAX, "machine": LABEL_MAX,
              "tank_name": LABEL_MAX, "door_name": LABEL_MAX, "slot": 16, "card_id": 15, "unit": 6}
    for key, spec in data["blueprint"]["input"].items():
        default = spec.get("default")
        if isinstance(default, str):
            assert default.isascii(), (key, default)
            if key in limits:
                assert len(default.encode()) <= limits[key], (key, default)
        sel = spec["selector"]
        if "number" in sel and isinstance(default, (int, float)):
            assert sel["number"]["min"] <= default <= sel["number"]["max"], key
        if "select" in sel and default is not None:
            assert default in sel["select"]["options"], key
    for call in _service_calls(data):
        for field in ("text", "label", "icon"):
            v = call["data"].get(field)
            if isinstance(v, str) and "{{" not in v:
                assert v.isascii() and len(v.encode()) <= (MESSAGE_MAX if field == "text" else LABEL_MAX)


@pytest.mark.parametrize("name", NAMES)
def test_every_input_has_a_default_or_is_a_choice_of_entity(name: str) -> None:
    """Required inputs are only entities: nothing a user must guess a value for."""
    for key, spec in _load(name)["blueprint"]["input"].items():
        if "default" not in spec:
            assert "entity" in spec["selector"], key


# ---- end to end -----------------------------------------------------------------------------


def _config(name: str, inputs: dict) -> dict:
    bp = models.Blueprint(_load(name), expected_domain=AUTOMATION_DOMAIN, schema=AUTOMATION_BLUEPRINT_SCHEMA)
    bi = models.BlueprintInputs(bp, {"use_blueprint": {"path": name, "input": inputs}})
    bi.validate()
    return {"id": name, "alias": name, **bi.async_substitute()}


async def _setup(hass, setup_auvra, name: str, inputs: dict, apps: dict | None = None):
    await setup_auvra(DISPLAY_INFO, display_devices_v3(), apps=apps)
    display = er.async_get(hass).async_get_entity_id("text", "smartghar", f"smartghar_{HUB_ID}_display_1_message")
    assert display
    assert await async_setup_component(
        hass, AUTOMATION_DOMAIN, {AUTOMATION_DOMAIN: [_config(name, {"display": display, **inputs})]})
    await hass.async_block_till_done()


async def _advance(hass, **delta) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(**delta))
    await hass.async_block_till_done()


@pytest.fixture(autouse=True)
async def _stop_automations(hass):
    """time_pattern triggers leave timers behind: switch every automation off after each test."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


async def _settle(hass) -> None:
    """Let tasks run WITHOUT async_block_till_done: a script waiting for a trigger would stall it."""
    for _ in range(30):
        await asyncio.sleep(0)


async def _run_by_hand(hass) -> None:
    """`Run actions` on the only automation: the trigger is {platform: None}, as in the UI."""
    (eid,) = hass.states.async_entity_ids("automation")
    await hass.services.async_call("automation", "trigger", {"entity_id": eid, "skip_condition": False}, blocking=True)
    await hass.async_block_till_done()


def _latin(s: str) -> bool:
    return s.isascii() and s == s.strip()


async def test_doorbell_message_is_urgent_latin_and_inside_the_limit(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("binary_sensor.bell", "off")
    await _setup(hass, setup_auvra, "display-doorbell.yaml", {
        "doorbell": "binary_sensor.bell", "message": HINDI + " Door " + "x" * 200})
    hass.states.async_set("binary_sensor.bell", "on")
    await hass.async_block_till_done()
    (sent,) = calls(aioclient_mock, "POST", CMD)
    assert sent["cmd"] == "message" and sent["priority"] == "urgent" and sent["icon"] == "bell"
    assert _latin(sent["text"]) and sent["text"].startswith("Door x") and len(sent["text"].encode()) == MESSAGE_MAX
    assert sent["duration_s"] == 20 and sent["repeat"] == 2
    # going off, or becoming unavailable, says nothing more
    hass.states.async_set("binary_sensor.bell", "off")
    hass.states.async_set("binary_sensor.bell", "unavailable")
    await hass.async_block_till_done()
    assert len(calls(aioclient_mock, "POST", CMD)) == 1


async def test_doorbell_event_entity_and_all_hindi_text_says_nothing(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("event.bell", "2026-12-19T10:00:00+00:00")
    await _setup(hass, setup_auvra, "display-doorbell.yaml", {"doorbell": "event.bell", "message": HINDI})
    hass.states.async_set("event.bell", "2026-12-19T10:05:00+00:00")
    await hass.async_block_till_done()
    assert calls(aioclient_mock, "POST", CMD) == []  # nothing Latin left: no empty message is sent


async def test_washer_done_after_running_then_idle(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("sensor.washer_power", "0")
    await _setup(hass, setup_auvra, "display-washer-done.yaml", {
        "power": "sensor.washer_power", "machine": HINDI + "Washer"})
    hass.states.async_set("sensor.washer_power", "420")
    await _settle(hass)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=1, seconds=5))   # running for 1 minute
    await _settle(hass)
    hass.states.async_set("sensor.washer_power", "1")
    await _settle(hass)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2, seconds=20))
    await _settle(hass)
    assert calls(aioclient_mock, "POST", CMD) == []       # idle for only a minute: not done yet
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=8))
    await _settle(hass)
    await hass.async_block_till_done()
    (sent,) = calls(aioclient_mock, "POST", CMD)
    assert sent["text"] == "Washer is done" and sent["icon"] == "washer" and sent["duration_s"] == 30


async def test_tank_low_crossing_sends_one_urgent_message(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("sensor.tank", "60")
    await _setup(hass, setup_auvra, "display-tank-low.yaml", {
        "tank": "sensor.tank", "tank_name": "Overhead tank with a very long name", "threshold": 25})
    hass.states.async_set("sensor.tank", "18.4")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.tank", "17")            # still below: no second message
    await hass.async_block_till_done()
    (sent,) = calls(aioclient_mock, "POST", CMD)
    assert sent["text"] == "Overhead tank wi low: 18%" or sent["text"].endswith(" low: 18%")
    assert len(sent["text"].split(" low:")[0]) <= LABEL_MAX
    assert sent["priority"] == "urgent" and sent["icon"] == "tank"


async def test_door_open_too_long(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("binary_sensor.door", "off", {"friendly_name": "Front Door"})
    await _setup(hass, setup_auvra, "display-door-open.yaml", {"door": "binary_sensor.door", "minutes": 5})
    hass.states.async_set("binary_sensor.door", "on", {"friendly_name": "Front Door"})
    await hass.async_block_till_done()
    await _advance(hass, minutes=4)
    assert calls(aioclient_mock, "POST", CMD) == []
    await _advance(hass, minutes=5, seconds=5)
    (sent,) = calls(aioclient_mock, "POST", CMD)
    assert sent["text"] == "Front Door open 5 min" and sent["icon"] == "door"


async def test_door_open_with_a_hindi_sensor_name_still_shows_latin(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("binary_sensor.door", "off", {"friendly_name": HINDI})
    await _setup(hass, setup_auvra, "display-door-open.yaml", {"door": "binary_sensor.door", "minutes": 1})
    hass.states.async_set("binary_sensor.door", "on", {"friendly_name": HINDI})
    await hass.async_block_till_done()
    await _advance(hass, minutes=1, seconds=5)
    (sent,) = calls(aioclient_mock, "POST", CMD)
    assert sent["text"] == "Door open 1 min"


APPS = {"rev": 7, "apps": []}


async def test_energy_live_card_on_start_and_pushes_w_then_kw(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("sensor.mains", "850", {"unit_of_measurement": "W", "device_class": "power"})
    await _setup(hass, setup_auvra, "display-energy-live.yaml", {"power": "sensor.mains"}, apps=APPS)
    aioclient_mock.put("http://192.168.0.130/api/v1/cards/energy", json={"ok": True, "rev": 8})
    await _run_by_hand(hass)
    assert calls(aioclient_mock, "PUT", "/api/v1/cards/energy") == [
        {"template": "hero", "bind": {"main": "slot:energy"}, "dwell_s": 8, "rev": 7}]
    hass.states.async_set("sensor.mains", "1.84", {"unit_of_measurement": "kW", "device_class": "power"})
    await hass.async_block_till_done()
    hass.states.async_set("sensor.mains", "unavailable", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()
    pushes = calls(aioclient_mock, "POST", "/api/v1/push")
    assert [(p["value"], p["unit"]) for p in pushes] == [("850", "W"), ("1.84", "kW")]  # `unavailable` pushed nothing
    assert pushes[-1] == {"slot": "energy", "value": "1.84", "unit": "kW", "label": "POWER", "icon": "bolt", "ttl_s": 900}


async def test_calendar_next_event_today_and_another_day_and_none(hass, setup_auvra, aioclient_mock) -> None:
    today = dt_util.now().strftime("%Y-%m-%d")
    hass.states.async_set("calendar.work", "off", {
        "message": HINDI + " Stand-up with the whole team", "start_time": f"{today} 10:30:00", "all_day": False})
    await _setup(hass, setup_auvra, "display-calendar-next.yaml", {"calendar": "calendar.work"}, apps=APPS)
    aioclient_mock.put("http://192.168.0.130/api/v1/cards/nextevent", json={"ok": True, "rev": 8})
    await _run_by_hand(hass)                               # today's event, Hindi stripped, title cut at 16
    hass.states.async_set("calendar.work", "off", {
        "message": "2031", "start_time": "2031-03-05 16:45:00", "all_day": False})   # a title that looks like a number
    await hass.async_block_till_done()
    hass.states.async_set("calendar.work", "on", {"message": "Holiday", "start_time": "2031-03-06 00:00:00", "all_day": True})
    await hass.async_block_till_done()
    hass.states.async_set("calendar.work", "off", {})
    await hass.async_block_till_done()
    pushes = calls(aioclient_mock, "POST", "/api/v1/push")
    assert [(p["value"], p["label"]) for p in pushes] == [
        ("10:30", "Stand-up with th"), ("05/03 16:45", "2031"), ("06/03 ALL DAY", "Holiday"),
        ("NONE", "NEXT EVENT")]
    for p in pushes:
        assert _latin(p["value"]) and len(p["value"].encode()) <= VALUE_MAX and len(p["label"].encode()) <= LABEL_MAX
    assert calls(aioclient_mock, "PUT", "/api/v1/cards/nextevent")[0]["bind"] == {"main": "slot:nextevent"}


async def test_now_playing_line_is_cut_to_the_slot_limit_and_stopped(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("media_player.room", "idle")
    await _setup(hass, setup_auvra, "display-now-playing.yaml", {"player": "media_player.room"}, apps=APPS)
    hass.states.async_set("media_player.room", "playing", {
        "media_title": "A very long song title that goes on and on", "media_artist": HINDI})
    await hass.async_block_till_done()
    hass.states.async_set("media_player.room", "playing", {"media_title": HINDI, "media_artist": HINDI})
    await hass.async_block_till_done()
    hass.states.async_set("media_player.room", "idle")
    await hass.async_block_till_done()
    a, b, c = calls(aioclient_mock, "POST", "/api/v1/push")
    assert a["value"] == "A very long song title t" and len(a["value"].encode()) <= VALUE_MAX
    assert b["value"] == "MUSIC" and a["ttl_s"] == 900
    assert c["value"] == "STOPPED" and c["ttl_s"] == 60 and c["icon"] == "note"


async def test_show_any_entity_number_with_level_and_a_word(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("sensor.battery", "50", {"unit_of_measurement": "%", "friendly_name": "Phone battery"})
    await _setup(hass, setup_auvra, "display-show-entity.yaml", {
        "entity": "sensor.battery", "icon": "bolt", "template": "gauge", "label": HINDI + " Phone"}, apps=APPS)
    hass.states.async_set("sensor.battery", "73.456", {"unit_of_measurement": "%", "friendly_name": "Phone battery"})
    await hass.async_block_till_done()
    hass.states.async_set("sensor.battery", "unavailable")
    await hass.async_block_till_done()
    (num,) = calls(aioclient_mock, "POST", "/api/v1/push")
    assert num == {"slot": "anyentity", "value": "73.5", "unit": "%", "label": "Phone", "icon": "bolt",
                   "level": 74, "ttl_s": 900}


async def test_show_any_entity_word_state_and_card_style(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("switch.pump", "off", {"friendly_name": "Pump " + HINDI})
    await _setup(hass, setup_auvra, "display-show-entity.yaml", {
        "entity": "switch.pump", "template": "ticker", "slot": "pump", "card_id": "pump"}, apps=APPS)
    aioclient_mock.put("http://192.168.0.130/api/v1/cards/pump", json={"ok": True, "rev": 8})
    await _run_by_hand(hass)
    assert calls(aioclient_mock, "PUT", "/api/v1/cards/pump")[0]["template"] == "ticker"
    (word,) = calls(aioclient_mock, "POST", "/api/v1/push")
    assert word["slot"] == "pump" and word["value"] == "off" and word["label"] == "Pump" and "level" not in word
