"""PixelDisplay: capability-gated entities, writes, touch events, services, feed.

Mocked at the HTTP layer like the Auvra tests. The device API is from
DISPLAY_API_SPEC.md (draft 2); nothing here is verified on hardware.
"""
from __future__ import annotations

import copy

import pytest
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.smartghar.const import CONF_DISPLAY_FEEDS

from .conftest import calls
from .fixtures import HUB_ID
from .fixtures_display import DISPLAY_INFO, display_devices

PREFIX = f"smartghar_{HUB_ID}_display_1_"
ALL_KEYS = {
    "number": ["brightness", "dwell_s", "sleep_after_min", "temp_offset"],
    "switch": ["screen", "brightness_auto", "rotate", "touch_actions"],
    "select": ["app", "theme"],
    "text": ["message"],
    "button": ["clear"],
    "binary_sensor": ["presence", "fault", "time_valid", "fault_data_key", "fault_data_quota",
                      "fault_data_parse", "fault_device_data"],
    "sensor": ["temperature", "humidity", "illuminance", "presence_nearest", "status_icon"],
    "event": ["touch", "dial"],
}


NOISY = ("SmartGharDisplayDwell", "SmartGharDisplaySleepAfter",
         "SmartGharDisplayTempOffset", "SmartGharDisplayTheme")


@pytest.fixture
def enable_noisy(monkeypatch):
    """Spec 4: dwell, sleep-after, temp offset and theme are disabled by default;
    switch them on so the tests can read and write them."""
    from custom_components.smartghar import number, select

    for mod in (number, select):
        for name in NOISY:
            if hasattr(mod, name):
                monkeypatch.setattr(getattr(mod, name), "_attr_entity_registry_enabled_default", True)


async def test_noisy_entities_disabled_by_default(hass, setup_auvra) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    reg = er.async_get(hass)
    for domain, key in (("number", "dwell_s"), ("number", "sleep_after_min"),
                        ("number", "temp_offset"), ("select", "theme")):
        entry = reg.async_get(_eid(hass, domain, key))
        assert entry.disabled_by is not None, key
    assert reg.async_get(_eid(hass, "number", "brightness")).disabled_by is None


def _eid(hass, domain, key):
    return er.async_get(hass).async_get_entity_id(domain, "smartghar", PREFIX + key)


def _registered(hass) -> set[tuple[str, str]]:
    return {
        (e.domain, e.unique_id.removeprefix(PREFIX))
        for e in er.async_get(hass).entities.values()
        if e.platform == "smartghar" and e.unique_id.startswith(PREFIX)
    }


def _info(caps):
    info = copy.deepcopy(DISPLAY_INFO)
    info["capabilities"] = list(caps)
    return info


async def test_all_entities_with_all_capabilities(hass, setup_auvra) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    expected = {(d, k) for d, keys in ALL_KEYS.items() for k in keys}
    assert _registered(hass) == expected
    # The Auvra-only hub LED slider must not appear on a display.
    assert er.async_get(hass).async_get_entity_id(
        "number", "smartghar", f"smartghar_{HUB_ID}_led_brightness"
    ) is None


async def test_no_capabilities_no_display_entities(hass, setup_auvra) -> None:
    await setup_auvra(_info([]), display_devices())
    assert _registered(hass) == set()


async def test_minimal_display_has_only_display_entities(hass, setup_auvra) -> None:
    state = {k: None for k in ("temperature_c", "humidity_pct", "illuminance_lx")}
    await setup_auvra(_info(["display"]), display_devices(state))
    assert _registered(hass) == {
        ("number", "brightness"), ("number", "sleep_after_min"),
        ("switch", "screen"), ("switch", "brightness_auto"),
        ("binary_sensor", "fault"), ("binary_sensor", "time_valid"),
        ("binary_sensor", "fault_data_key"), ("binary_sensor", "fault_data_quota"),   # lap F1
        ("binary_sensor", "fault_data_parse"), ("binary_sensor", "fault_device_data"),
        ("sensor", "status_icon"),
    }


async def test_sensor_needs_its_state_key(hass, setup_auvra) -> None:
    devices = display_devices()
    del devices["devices"][0]["state"]["humidity_pct"]
    del devices["devices"][0]["state"]["presence_nearest_cm"]
    await setup_auvra(DISPLAY_INFO, devices)
    assert _eid(hass, "sensor", "humidity") is None
    assert _eid(hass, "sensor", "presence_nearest") is None
    assert _eid(hass, "sensor", "temperature") is not None


async def test_values(hass, setup_auvra, enable_noisy) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    assert float(hass.states.get(_eid(hass, "number", "brightness")).state) == 40
    assert hass.states.get(_eid(hass, "switch", "screen")).state == "on"
    assert hass.states.get(_eid(hass, "switch", "brightness_auto")).state == "on"
    app = hass.states.get(_eid(hass, "select", "app"))
    assert app.state == "clock"
    assert app.attributes["options"] == ["clock", "weather", "ha_entity", "rotation"]
    assert hass.states.get(_eid(hass, "select", "theme")).state == "warm"
    assert hass.states.get(_eid(hass, "binary_sensor", "presence")).state == "on"
    assert float(hass.states.get(_eid(hass, "sensor", "temperature")).state) == 24.6
    assert hass.states.get(_eid(hass, "sensor", "status_icon")).state == "none"
    assert hass.states.get(_eid(hass, "binary_sensor", "fault")).state == "off"
    assert hass.states.get(_eid(hass, "binary_sensor", "time_valid")).state == "off"


async def test_sleep_state_and_faults(hass, setup_auvra) -> None:
    await setup_auvra(
        DISPLAY_INFO,
        display_devices({"power": "sleep", "brightness_mode": "manual",
                         "fault": ["sensor_aht"], "time_valid": False}),
    )
    assert hass.states.get(_eid(hass, "switch", "screen")).state == "off"
    assert hass.states.get(_eid(hass, "switch", "brightness_auto")).state == "off"
    fault = hass.states.get(_eid(hass, "binary_sensor", "fault"))
    assert fault.state == "on" and fault.attributes["fault"] == ["sensor_aht"]
    assert hass.states.get(_eid(hass, "binary_sensor", "time_valid")).state == "on"


@pytest.mark.parametrize(
    ("domain", "key", "service", "data", "body"),
    [
        ("number", "brightness", "set_value", {"value": 70}, {"brightness": 70}),
        ("number", "dwell_s", "set_value", {"value": 20}, {"dwell_s": 20}),
        ("number", "temp_offset", "set_value", {"value": -2.2}, {"temp_offset_c": -2.2}),
        ("switch", "screen", "turn_off", {}, {"screen_on": False}),
        ("switch", "brightness_auto", "turn_on", {}, {"brightness_auto": True}),
        ("switch", "rotate", "turn_off", {}, {"rotate": False}),
        ("switch", "touch_actions", "turn_off", {}, {"touch_actions": False}),
        ("select", "app", "select_option", {"option": "weather"}, {"app": "weather"}),
        ("select", "app", "select_option", {"option": "rotation"}, {"app": ""}),
        ("select", "theme", "select_option", {"option": "mono-white"}, {"theme": "mono-white"}),
    ],
)
async def test_writes(hass, setup_auvra, enable_noisy, aioclient_mock, domain, key, service, data, body) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: _eid(hass, domain, key), **data}, blocking=True
    )
    assert calls(aioclient_mock, "PUT", "/api/v1/devices/1") == [body]


async def test_message_text_and_clear(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    await hass.services.async_call(
        "text", "set_value",
        {ATTR_ENTITY_ID: _eid(hass, "text", "message"), "value": "Dinner is ready"},
        blocking=True,
    )
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: _eid(hass, "button", "clear")}, blocking=True
    )
    assert calls(aioclient_mock, "POST", "/api/v1/devices/1/command") == [
        {"cmd": "message", "text": "Dinner is ready", "duration_s": 15},
        {"cmd": "clear"},
    ]
    assert hass.states.get(_eid(hass, "text", "message")).state == "Dinner is ready"


async def test_message_too_long_is_refused(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "smartghar", "display_message",
            {ATTR_ENTITY_ID: _eid(hass, "text", "message"), "text": "x" * 161},
            blocking=True,
        )
    assert calls(aioclient_mock, "POST", "/api/v1/devices/1/command") == []


async def test_services_message_and_push(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices())
    eid = _eid(hass, "text", "message")
    await hass.services.async_call(
        "smartghar", "display_message",
        {ATTR_ENTITY_ID: eid, "text": "Door open", "duration": 30, "priority": "urgent"},
        blocking=True,
    )
    await hass.services.async_call(
        "smartghar", "display_push",
        {ATTR_ENTITY_ID: eid, "slot": "tank1", "value": 67, "unit": "%", "label": "Drinking"},
        blocking=True,
    )
    await hass.services.async_call(
        "smartghar", "display_clear", {ATTR_ENTITY_ID: eid}, blocking=True
    )
    assert calls(aioclient_mock, "POST", "/api/v1/devices/1/command") == [
        {"cmd": "message", "text": "Door open", "duration_s": 30, "priority": "urgent"},
        {"cmd": "clear"},
    ]
    assert calls(aioclient_mock, "POST", "/api/v1/push") == [
        {"slot": "tank1", "value": "67", "ttl_s": 600, "unit": "%",
         "label": "Drinking", "level": 67}
    ]


async def test_touch_and_dial_events_fire_on_seq_change(hass, setup_auvra) -> None:
    entry = await setup_auvra(DISPLAY_INFO, display_devices())
    coordinator = hass.data["smartghar"][entry.entry_id]
    touch, dial = _eid(hass, "event", "touch"), _eid(hass, "event", "dial")
    assert hass.states.get(touch).state == "unknown"  # the seeded seq 3 is not replayed

    def deliver(seq, src, action):
        coordinator._handle_ws_msg({
            "kind": "event", "device_id": 1,
            "state": {"last_input": {"seq": seq, "src": src, "action": action, "ts": seq}},
        })

    deliver(4, "touch_centre", "hold")
    await hass.async_block_till_done()
    assert hass.states.get(touch).attributes["event_type"] == "centre_hold"
    assert hass.states.get(dial).state == "unknown"

    deliver(5, "dial_cw", "tap")
    await hass.async_block_till_done()
    assert hass.states.get(dial).attributes["event_type"] == "cw"
    assert hass.states.get(touch).attributes["event_type"] == "centre_hold"

    deliver(5, "dial_ccw", "tap")  # same seq: not a new input
    await hass.async_block_till_done()
    assert hass.states.get(dial).attributes["event_type"] == "cw"


async def test_voice_block_read_for_pixeldisplay(hass, setup_auvra, aioclient_mock) -> None:
    voice = {"mic": True, "enabled": True, "muted": False, "state": "idle",
             "ha_connected": False, "duck_db": 12, "wake_sens": "normal",
             "advertise": True, "tone": True, "tone_style": "A", "follow_up": "off"}
    entry = await setup_auvra(DISPLAY_INFO, display_devices(), state={"voice": voice})
    assert hass.data["smartghar"][entry.entry_id].voice["mic"] is True


async def test_feed_pushes_mapped_entity(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("sensor.tank_level", "67", {"unit_of_measurement": "%",
                                                      "friendly_name": "Tank level"})
    await setup_auvra(
        DISPLAY_INFO, display_devices(),
        options={CONF_DISPLAY_FEEDS: [
            {"slot": "tank1", "entity_id": "sensor.tank_level", "label": "Drinking",
             "unit": "", "icon": "water"},
            {"slot": "gone", "entity_id": "sensor.missing", "label": "", "unit": "", "icon": ""},
        ]},
    )
    await hass.async_block_till_done()
    assert calls(aioclient_mock, "POST", "/api/v1/push") == [
        {"slot": "tank1", "value": "67", "ttl_s": 600, "unit": "%",
         "label": "Drinking", "icon": "water", "level": 67}
    ]  # the missing entity is skipped, not pushed as "unknown"


async def test_options_flow_feed_mapping(hass, setup_auvra) -> None:
    entry = await setup_auvra(DISPLAY_INFO, display_devices())
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert CONF_DISPLAY_FEEDS in result["data_schema"].schema.__repr__()
    bad = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"voice_ready": True, CONF_DISPLAY_FEEDS: "Bad Slot = sensor.x"},
    )
    assert bad["type"] == "form" and bad["errors"] == {CONF_DISPLAY_FEEDS: "invalid_feeds"}
    done = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"voice_ready": True, CONF_DISPLAY_FEEDS: "tank1 = sensor.tank | Drinking | % | water"},
    )
    assert done["type"] == "create_entry"
    await hass.async_block_till_done()
    assert done["data"][CONF_DISPLAY_FEEDS] == [
        {"slot": "tank1", "entity_id": "sensor.tank", "label": "Drinking",
         "unit": "%", "icon": "water"}
    ]
