"""PlaySync bar: discovery of the kind, entities, writes, gating, offline, events, services.

Mocked at the HTTP layer like the Auvra and display tests. The device API is the contract
in docs/protocol/v1.md; nothing here is verified on hardware.
"""
from __future__ import annotations

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.smartghar.api import SmartGharCannotConnect

from .conftest import calls, mock_device
from .fixtures import HUB_ID
from .fixtures_bar import BAR_CAPS, BAR_INFO, GAME_EVENTS, bar_devices, bar_info

PREFIX = f"smartghar_{HUB_ID}_bar_1_"
DEV = "/api/v1/devices/1"
ALL_KEYS = {
    "light": ["light"],
    "number": ["level"],
    "select": ["mode", "buzzer"],
    "event": ["game"],
    "sensor": ["players"],
}


def _eid(hass, domain, key):
    return er.async_get(hass).async_get_entity_id(domain, "smartghar", PREFIX + key)


def _registered(hass) -> set[tuple[str, str]]:
    return {
        (e.domain, e.unique_id.removeprefix(PREFIX))
        for e in er.async_get(hass).entities.values()
        if e.platform == "smartghar" and e.unique_id.startswith(PREFIX)
    }


async def _call(hass, domain, service, **data):
    await hass.services.async_call(domain, service, data, blocking=True)


async def test_all_entities_with_all_capabilities(hass, setup_auvra) -> None:
    await setup_auvra(BAR_INFO, bar_devices())
    assert _registered(hass) == {(d, k) for d, keys in ALL_KEYS.items() for k in keys}
    # the Auvra hub LED slider is not a PlaySync thing
    assert er.async_get(hass).async_get_entity_id(
        "number", "smartghar", f"smartghar_{HUB_ID}_led_brightness") is None


@pytest.mark.parametrize("caps,expected", [
    ([], set()),
    (["bar"], {("light", "light"), ("select", "mode")}),
    (["bar", "bar_level"], {("light", "light"), ("select", "mode"), ("number", "level")}),
    (["bar", "bar_buzzer"], {("light", "light"), ("select", "mode"), ("select", "buzzer")}),
    (["bar", "bar_game"], {("light", "light"), ("select", "mode"), ("event", "game"), ("sensor", "players")}),
    (["bar_level"], {("number", "level")}),
])
async def test_capability_gating(hass, setup_auvra, caps, expected) -> None:
    await setup_auvra(bar_info(caps), bar_devices())
    assert _registered(hass) == expected


async def test_players_sensor_needs_its_state_key(hass, setup_auvra) -> None:
    devices = bar_devices()
    del devices["devices"][0]["state"]["players"]
    await setup_auvra(BAR_INFO, devices)
    assert _eid(hass, "sensor", "players") is None
    assert _eid(hass, "event", "game") is not None


async def test_values(hass, setup_auvra) -> None:
    await setup_auvra(BAR_INFO, bar_devices({"players": 3, "game": "cricket"}))
    light = hass.states.get(_eid(hass, "light", "light"))
    assert light.state == "on"
    assert light.attributes["brightness"] == 128
    assert light.attributes["rgb_color"] == (255, 128, 0)
    assert light.attributes["effect"] == "Comet"
    assert light.attributes["effect_list"] == ["Rainbow", "Comet", "Diya", "Aurora", "Sparkle", "Breathe"]
    assert float(hass.states.get(_eid(hass, "number", "level")).state) == 64
    mode = hass.states.get(_eid(hass, "select", "mode"))
    assert mode.state == "light"
    assert mode.attributes["options"] == ["light", "level", "status", "game", "off"]
    assert hass.states.get(_eid(hass, "select", "buzzer")).state == "low"
    assert hass.states.get(_eid(hass, "sensor", "players")).state == "3"


async def test_device_model_follows_what_the_device_reports(hass, setup_auvra) -> None:
    entry = await setup_auvra(BAR_INFO, bar_devices())
    dev = dr.async_get(hass).async_get_device_by_identifier(("smartghar", HUB_ID), entry.entry_id)
    assert dev.model == "PlaySync Arcade"


@pytest.mark.parametrize("extra,model", [
    ({"model": "PlaySync Lite"}, "PlaySync Lite"),
    ({"model": "PX1", "variant": "arcade"}, "PlaySync Arcade"),
    ({"model": "PX1"}, "PlaySync"),
])
async def test_device_model_variants(hass, setup_auvra, extra, model) -> None:
    entry = await setup_auvra(bar_info(**extra), bar_devices())
    dev = dr.async_get(hass).async_get_device_by_identifier(("smartghar", HUB_ID), entry.entry_id)
    assert dev.model == model


async def test_lite_without_optional_parts_still_works(hass, setup_auvra) -> None:
    """A Lite lists only what it has; nothing else is created and nothing breaks."""
    state = {k: None for k in ("level", "players", "buzzer", "game")}
    await setup_auvra(bar_info(["bar"], model="PlaySync Lite"), bar_devices(state))
    assert _registered(hass) == {("light", "light"), ("select", "mode")}
    assert hass.states.get(_eid(hass, "light", "light")).state == "on"


# --- commands -----------------------------------------------------------------------


async def test_light_turn_on_sends_one_flat_put(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(BAR_INFO, bar_devices())
    eid = _eid(hass, "light", "light")
    await _call(hass, "light", "turn_on", entity_id=eid, brightness=255,
                rgb_color=[0, 255, 0], effect="Diya")
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {
        "on": True, "brightness": 100, "color": [0, 255, 0], "effect": "Diya"}
    await _call(hass, "light", "turn_on", entity_id=eid)
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {"on": True}
    await _call(hass, "light", "turn_off", entity_id=eid)
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {"on": False}


async def test_light_unknown_effect_is_refused_without_a_request(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(BAR_INFO, bar_devices({"effects": ["Diya"]}))
    n = len(calls(aioclient_mock, "PUT", DEV))
    with pytest.raises(Exception):
        await _call(hass, "light", "turn_on", entity_id=_eid(hass, "light", "light"), effect="Comet")
    assert len(calls(aioclient_mock, "PUT", DEV)) == n


async def test_level_mode_buzzer_writes(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(BAR_INFO, bar_devices())
    await _call(hass, "number", "set_value", entity_id=_eid(hass, "number", "level"), value=80)
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {"level": 80}
    await _call(hass, "select", "select_option", entity_id=_eid(hass, "select", "mode"), option="status")
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {"mode": "status"}
    await _call(hass, "select", "select_option", entity_id=_eid(hass, "select", "mode"), option="off")
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {"mode": "off"}
    await _call(hass, "select", "select_option", entity_id=_eid(hass, "select", "buzzer"), option="normal")
    assert calls(aioclient_mock, "PUT", DEV)[-1] == {"buzzer": "normal"}


async def test_ha_cannot_start_a_game(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(BAR_INFO, bar_devices({"mode": "game", "game": "cricket"}))
    assert hass.states.get(_eid(hass, "select", "mode")).state == "game"   # shown, not writable
    n = len(calls(aioclient_mock, "PUT", DEV))
    with pytest.raises(HomeAssistantError, match="cannot start a game"):
        await _call(hass, "select", "select_option", entity_id=_eid(hass, "select", "mode"), option="game")
    assert len(calls(aioclient_mock, "PUT", DEV)) == n


async def test_rejected_key_is_an_error_with_the_key_named(hass, setup_auvra) -> None:
    entry = await setup_auvra(BAR_INFO, bar_devices())
    async def refuse(*_a, **_k):
        return {"ok": False, "rejected": ["buzzer"]}

    hass.data["smartghar"][entry.entry_id].client.update_device = refuse
    with pytest.raises(HomeAssistantError, match="rejected buzzer"):
        await _call(hass, "select", "select_option", entity_id=_eid(hass, "select", "buzzer"), option="low")


# --- availability -------------------------------------------------------------------


async def test_everything_unavailable_when_the_bar_is_offline(hass, setup_auvra, aioclient_mock) -> None:
    entry = await setup_auvra(BAR_INFO, bar_devices())
    coordinator = hass.data["smartghar"][entry.entry_id]

    async def boom():
        raise SmartGharCannotConnect("no route")

    coordinator.client.get_info = boom
    coordinator.client.get_devices = boom
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    for domain, keys in ALL_KEYS.items():
        for key in keys:
            assert hass.states.get(_eid(hass, domain, key)).state == "unavailable", (domain, key)
    with pytest.raises(HomeAssistantError, match="not reachable"):
        await _call(hass, "smartghar", "bar_timer", entity_id=_eid(hass, "light", "light"), seconds=5)


async def test_capability_dropping_removes_the_entity(hass, setup_auvra, aioclient_mock) -> None:
    """The entry reloads when the capability list changes; the entity is then not live."""
    entry = await setup_auvra(BAR_INFO, bar_devices())
    coordinator = hass.data["smartghar"][entry.entry_id]
    mock_device(aioclient_mock, bar_info(["bar"]), bar_devices())
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    level = hass.states.get(_eid(hass, "number", "level"))
    assert level is None or level.state == "unavailable"
    assert hass.states.get(_eid(hass, "light", "light")).state == "on"


# --- game events --------------------------------------------------------------------


async def test_game_events_fire_once_and_the_start_ring_is_not_replayed(
    hass, setup_auvra, aioclient_mock
) -> None:
    entry = await setup_auvra(BAR_INFO, bar_devices({"events": GAME_EVENTS[:1]}))
    coordinator = hass.data["smartghar"][entry.entry_id]
    eid = _eid(hass, "event", "game")
    assert hass.states.get(eid).attributes["event_types"] == ["game_started", "game_over", "six", "wicket"]
    first = hass.states.get(eid).state            # "unknown": nothing replayed at start
    assert first == "unknown"

    ring = [*GAME_EVENTS, {"seq": 3, "type": "game_over", "game": "cricket", "winner": "Asha", "score": 42, "ts": 30}]
    mock_device(aioclient_mock, BAR_INFO, bar_devices({"events": ring}))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(eid)
    assert state.attributes["event_type"] == "game_over"          # the newest of the two new events
    assert state.attributes["winner"] == "Asha"
    assert state.attributes["score"] == 42
    assert state.attributes["game"] == "cricket"
    stamp = state.state
    await coordinator.async_refresh()                              # same ring again: no new event
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == stamp


# --- services -----------------------------------------------------------------------


async def test_bar_alert(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(BAR_INFO, bar_devices())
    eid = _eid(hass, "light", "light")
    await _call(hass, "smartghar", "bar_alert", entity_id=eid, pattern="flash",
                color=[255, 0, 0], repeat=4, sound=True, urgent=True)
    assert calls(aioclient_mock, "POST", f"{DEV}/command")[-1] == {
        "cmd": "alert", "pattern": "flash", "color": [255, 0, 0], "repeat": 4, "sound": True, "urgent": True}
    await _call(hass, "smartghar", "bar_alert", entity_id=eid)
    assert calls(aioclient_mock, "POST", f"{DEV}/command")[-1] == {"cmd": "alert", "pattern": "pulse"}


async def test_bar_zone_and_timer(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(BAR_INFO, bar_devices())
    eid = _eid(hass, "select", "mode")
    await _call(hass, "smartghar", "bar_zone", entity_id=eid, zone=3, value=40, color="#00ff00")
    assert calls(aioclient_mock, "POST", f"{DEV}/command")[-1] == {
        "cmd": "zone", "zone": 3, "value": 40, "color": [0, 255, 0]}
    await _call(hass, "smartghar", "bar_timer", entity_id=eid, seconds=90)
    assert calls(aioclient_mock, "POST", f"{DEV}/command")[-1] == {"cmd": "timer", "seconds": 90}


@pytest.mark.parametrize("service,data", [
    ("bar_alert", {"repeat": 0}),
    ("bar_alert", {"repeat": 21}),
    ("bar_alert", {"pattern": "Bad Pattern"}),
    ("bar_alert", {"color": "red"}),
    ("bar_alert", {"color": [1, 2, 999]}),
    ("bar_zone", {"zone": 5, "value": 10}),
    ("bar_zone", {"zone": 0, "value": 10}),
    ("bar_zone", {"zone": 1, "value": 101}),
    ("bar_zone", {"zone": 1}),
    ("bar_timer", {"seconds": -1}),
    ("bar_timer", {"seconds": 86401}),
    ("bar_timer", {}),
])
async def test_service_validation_sends_nothing(hass, setup_auvra, aioclient_mock, service, data) -> None:
    await setup_auvra(BAR_INFO, bar_devices())
    with pytest.raises((HomeAssistantError, ValueError, Exception)):
        await _call(hass, "smartghar", service, entity_id=_eid(hass, "light", "light"), **data)
    assert calls(aioclient_mock, "POST", f"{DEV}/command") == []


@pytest.mark.parametrize("service,data,cap", [
    ("bar_alert", {}, "bar_alert"),
    ("bar_zone", {"zone": 1, "value": 5}, "bar_zone"),
    ("bar_timer", {"seconds": 5}, "bar_timer"),
])
async def test_service_needs_the_capability(hass, setup_auvra, aioclient_mock, service, data, cap) -> None:
    await setup_auvra(bar_info([c for c in BAR_CAPS if c != cap]), bar_devices())
    with pytest.raises(HomeAssistantError, match=cap):
        await _call(hass, "smartghar", service, entity_id=_eid(hass, "light", "light"), **data)
    assert calls(aioclient_mock, "POST", f"{DEV}/command") == []


async def test_service_refusal_by_the_bar_is_reported(hass, setup_auvra) -> None:
    entry = await setup_auvra(BAR_INFO, bar_devices())
    async def refuse(*_a, **_k):
        return {"ok": False, "msg": "no such pattern"}

    hass.data["smartghar"][entry.entry_id].client.device_command = refuse
    with pytest.raises(HomeAssistantError, match="no such pattern"):
        await _call(hass, "smartghar", "bar_alert", entity_id=_eid(hass, "light", "light"), pattern="zig")


async def test_service_on_a_non_bar_entity_is_refused(hass, setup_auvra) -> None:
    from .fixtures_display import DISPLAY_INFO, display_devices

    await setup_auvra(DISPLAY_INFO, display_devices())
    eid = er.async_get(hass).async_get_entity_id(
        "number", "smartghar", f"smartghar_{HUB_ID}_display_1_brightness")
    with pytest.raises(HomeAssistantError, match="PlaySync"):
        await _call(hass, "smartghar", "bar_timer", entity_id=eid, seconds=5)


async def test_existing_display_unique_ids_are_untouched(hass, setup_auvra) -> None:
    from .fixtures_display import DISPLAY_INFO, display_devices

    await setup_auvra(DISPLAY_INFO, display_devices())
    assert er.async_get(hass).async_get_entity_id(
        "number", "smartghar", f"smartghar_{HUB_ID}_display_1_brightness") is not None


def test_bar_strings_exist_in_english_and_hindi() -> None:
    import json
    from pathlib import Path

    from homeassistant.util.yaml import load_yaml_dict

    pkg = Path(__file__).parent.parent / "custom_components" / "smartghar"
    services = load_yaml_dict(str(pkg / "services.yaml"))
    for name in ("strings.json", "translations/en.json", "translations/hi.json"):
        data = json.loads((pkg / name).read_text(encoding="utf-8"))
        for domain, key in (("select", "bar_mode"), ("select", "bar_buzzer"), ("number", "bar_level"),
                            ("sensor", "bar_players"), ("event", "bar_game")):
            assert data["entity"][domain][key]["name"], (name, key)
        for service in ("bar_alert", "bar_zone", "bar_timer"):
            assert service in services
            fields = set(services[service]["fields"])
            assert fields == set(data["services"][service]["fields"]), (name, service)
    hi = json.loads((pkg / "translations" / "hi.json").read_text(encoding="utf-8"))
    assert set(hi["entity"]["select"]["bar_mode"]["state"]) == {"light", "level", "status", "game", "off"}
