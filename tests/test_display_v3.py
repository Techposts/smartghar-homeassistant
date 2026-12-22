"""PixelDisplay v3 (firmware lap F1): bus events, services, entities, feed mapper.

Mocked at the HTTP layer. Fixtures: see fixtures_display.py (the events ring literal
is real firmware output from a host test; every other v3 shape is hand-made from the
firmware's source). Nothing here is verified on a device or a real Home Assistant.
"""
from __future__ import annotations

import pytest
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.smartghar.const import CONF_DISPLAY_FEEDS
from custom_components.smartghar.display_logic import (
    EVENT_BUS_NAME,
    advance_history,
    card_body,
    command_body,
    counter_command,
    feed_push_kwargs,
    format_feed_slots,
    message_command,
    new_events,
    parse_events,
    parse_feed_slots,
    push_batch_body,
    push_body,
    series_points,
)

from .conftest import BASE, calls
from .fixtures import HUB_ID
from .fixtures_display import DISPLAY_INFO, EVENTS_RING_JSON, display_devices_v3

# ---- pure: which events fire --------------------------------------------------------


def test_first_look_seeds_and_fires_nothing() -> None:
    assert new_events(EVENTS_RING_JSON, None) == ([], 2)


def test_only_newer_seqs_fire_each_once() -> None:
    ring = EVENTS_RING_JSON + [{"seq": 3, "type": "work_break", "app": "work", "ts": 20}]
    fired, last = new_events(ring, 2)
    assert [e["seq"] for e in fired] == [3] and last == 3
    assert new_events(ring, last) == ([], 3)            # a second poll fires nothing


def test_ring_wrap_with_a_gap_still_fires_what_is_there() -> None:
    ring = [{"seq": s, "type": "alarm_ring", "app": "a", "ts": s} for s in range(10, 18)]
    fired, last = new_events(ring, 4)                    # seqs 5..9 were lost
    assert [e["seq"] for e in fired] == list(range(10, 18)) and last == 17


def test_reboot_restarts_seq_and_the_whole_ring_is_new() -> None:
    fired, last = new_events(EVENTS_RING_JSON, 57)       # newest 2 < 57 = restarted
    assert [e["seq"] for e in fired] == [1, 2] and last == 2


def test_empty_or_bad_ring_changes_nothing() -> None:
    assert new_events([], 5) == ([], 5)
    assert new_events(None, None) == ([], None)
    assert new_events("x", 5) == ([], 5)


def test_parse_events_skips_malformed_keeps_unknown_types_and_sorts() -> None:
    raw = [
        {"seq": 3, "type": "future_thing", "app": "z", "ts": 3},
        {"seq": True, "type": "timer_done"}, {"seq": 0, "type": "timer_done"},
        {"seq": 2, "type": ""}, "junk", {"seq": 1, "type": "habit_done", "app": 5},
    ]
    assert parse_events(raw) == [
        {"seq": 1, "type": "habit_done", "app": "", "ts": None},
        {"seq": 3, "type": "future_thing", "app": "z", "ts": 3},
    ]


# ---- HA: the listener ----------------------------------------------------------------


async def test_bus_events_fire_once_per_seq(hass, setup_auvra) -> None:
    entry = await setup_auvra(DISPLAY_INFO, display_devices_v3())
    coordinator = hass.data["smartghar"][entry.entry_id]
    seen: list = []
    hass.bus.async_listen(EVENT_BUS_NAME, callback(lambda e: seen.append(e.data)))

    def deliver(events):
        coordinator._handle_ws_msg({"kind": "event", "device_id": 1, "state": {"events": events}})

    await hass.async_block_till_done()
    assert seen == []                                    # seqs 1-2 were there at start: not replayed
    ring = EVENTS_RING_JSON + [{"seq": 3, "type": "timer_done", "app": "tea", "ts": 30}]
    deliver(ring)
    deliver(ring)                                        # the same ring again: nothing new
    await hass.async_block_till_done()
    assert seen == [{
        "entry_id": entry.entry_id, "hub_id": coordinator.hub_id, "display_id": 1,
        "type": "timer_done", "app": "tea", "seq": 3, "ts": 30,
    }]
    seen.clear()
    deliver([{"seq": 1, "type": "reset_press", "app": "", "ts": 4}])   # the unit rebooted
    await hass.async_block_till_done()
    assert [(e["type"], e["seq"]) for e in seen] == [("reset_press", 1)]


# ---- pure: bodies ---------------------------------------------------------------------


def test_message_limits_follow_the_firmware() -> None:
    assert message_command("x" * 95)["text"] == "x" * 95
    with pytest.raises(ValueError):
        message_command("x" * 96)                       # the panel cuts at 95 bytes, HA used to allow 160
    assert message_command("hi", 1)["duration_s"] == 1 and message_command("hi", 900)["duration_s"] == 600


def test_push_body_new_fields() -> None:
    body = push_body("p", 5, "kW", "Power", "bolt", 900, trend="up", delta="+0.9%",
                     level=40, series=[1, "2", "x", 3.5, True], color="#ff8800")
    assert body == {"slot": "p", "value": "5", "ttl_s": 900, "unit": "kW", "label": "Power",
                    "icon": "bolt", "trend": "up", "delta": "+0.9%", "level": 40,
                    "series": [1, 2, 3.5], "color": "#ff8800"}
    assert "trend" not in push_body("p", 5, trend="sideways")
    assert push_body("p", 5, ttl=700000)["ttl_s"] == 604800
    assert push_body("p", 50, unit="%", level=7)["level"] == 7   # an explicit level beats the % rule
    assert series_points(list(range(40))) == list(range(8, 40))   # the newest 32
    assert series_points("nope") == [] and series_points([float("nan"), float("inf")]) == []


def test_push_batch_body() -> None:
    body = push_batch_body([{"slot": "a1", "value": 5}, {"slot": "a2", "value": 9.0, "unit": "kW"}])
    assert [i["slot"] for i in body["items"]] == ["a1", "a2"] and body["items"][1]["value"] == "9"
    for bad in ([], "x", [{"slot": "a"}], [{"slot": "a", "value": 1, "nope": 2}],
                [{"slot": "Bad", "value": 1}], [{"slot": f"s{i}", "value": i} for i in range(9)]):
        with pytest.raises(ValueError):
            push_batch_body(bad)


def test_card_body() -> None:
    body = card_body("hero", {"main": "slot:tank1", "label": "Tank", "n": 5},
                     pages=[{"bind": {"main": "slot:a"}, "dwell_s": 4}], dwell_s=10, icon="water",
                     enabled=False, schedule={"from": "08:00", "to": "22:30"},
                     rules={"only_if_present": True, "alert_above": 80, "priority": "urgent"})
    assert body["bind"] == {"main": "slot:tank1", "label": "Tank", "n": "5"}
    assert body["pages"] == [{"bind": {"main": "slot:a"}, "dwell_s": 4}]
    assert body["schedule"] == {"from": "08:00", "to": "22:30"} and body["enabled"] is False
    assert body["rules"] == {"only_if_present": True, "alert_above": 80.0, "priority": "urgent"}
    assert card_body("clock") == {"template": "clock"}
    bad_cases = [
        {"template": "nope"}, {"template": "hero", "bind": {}}, {"template": "hero", "bind": {"main": "slot:Bad"}},
        {"template": "hero", "bind": {"main": "x" * 48}}, {"template": "hero", "dwell_s": 1},
        {"template": "hero", "bind": {f"k{i}": "v" for i in range(9)}},
        {"template": "hero", "pages": [{"bind": {"a": "b"}}] * 5},
        {"template": "hero", "schedule": {"from": "8:00", "to": "22:00"}},
        {"template": "hero", "rules": {"bogus": 1}}, {"template": "hero", "rules": {"priority": "loud"}},
    ]
    for kwargs in bad_cases:
        with pytest.raises(ValueError):
            card_body(**kwargs)


def test_command_and_counter_bodies() -> None:
    assert command_body("show_app", {"app": "tank", "seconds": 20}) == {"app": "tank", "seconds": 20}
    assert command_body("next_app") == {}
    for cmd, params in (("reboot", None), ("next_app", {"app": "x"}), ("pin", "x")):
        with pytest.raises(ValueError):
            command_body(cmd, params)
    assert counter_command("inc", "visitors") == ("counter_inc", {"app": "visitors"})
    assert counter_command("set", "visitors", 12.0) == ("counter_set", {"app": "visitors", "value": 12})
    for args in (("bogus", "v"), ("set", "v", None), ("set", "v", 1.5), ("set", "v", 10**7), ("inc", "Bad App")):
        with pytest.raises(ValueError):
            counter_command(*args)


# ---- HA: services -----------------------------------------------------------------------


def _eid(hass, domain, key):
    return er.async_get(hass).async_get_entity_id(
        domain, "smartghar", f"smartghar_{HUB_ID}_display_1_{key}"
    )


async def test_display_push_batch_and_extended_single(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices_v3())
    eid = _eid(hass, "text", "message")
    await hass.services.async_call("smartghar", "display_push", {
        ATTR_ENTITY_ID: eid,
        "items": [{"slot": "a1", "value": 5, "trend": "down"}, {"slot": "a2", "value": 9, "unit": "kW"}],
    }, blocking=True)
    await hass.services.async_call("smartghar", "display_push", {
        ATTR_ENTITY_ID: eid, "slot": "p", "value": 5, "series": [1, 2, 3], "level": 30, "ttl": 3600,
    }, blocking=True)
    sent = calls(aioclient_mock, "POST", "/api/v1/push")
    assert sent[0] == {"items": [
        {"slot": "a1", "value": "5", "ttl_s": 600, "trend": "down"},
        {"slot": "a2", "value": "9", "ttl_s": 600, "unit": "kW"}]}
    assert sent[1] == {"slot": "p", "value": "5", "ttl_s": 3600, "level": 30, "series": [1, 2, 3]}
    for bad in ({"slot": "a"}, {"value": 1}, {"slot": "a", "value": 1, "items": []}):
        with pytest.raises(Exception):  # noqa: B017, PT011  (voluptuous Invalid is not a HomeAssistantError)
            await hass.services.async_call("smartghar", "display_push", {ATTR_ENTITY_ID: eid, **bad}, blocking=True)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("smartghar", "display_push", {
            ATTR_ENTITY_ID: eid, "items": [{"slot": "a", "value": 1, "nope": 1}]}, blocking=True)


async def test_display_card_reads_rev_and_retries_once_on_stale(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices_v3())
    eid = _eid(hass, "text", "message")
    # HAND-MADE reply shapes from the firmware's route code (never run on a device)
    aioclient_mock.get(f"{BASE}/api/v1/apps", json={"rev": 41, "apps": []})
    aioclient_mock.put(f"{BASE}/api/v1/cards/tank", json={"ok": True, "id": "tank", "rev": 42, "created": True})
    await hass.services.async_call("smartghar", "display_card", {
        ATTR_ENTITY_ID: eid, "id": "tank", "template": "gauge", "bind": {"main": "slot:tank1"}, "dwell": 6,
    }, blocking=True)
    assert calls(aioclient_mock, "PUT", "/api/v1/cards/tank") == [
        {"template": "gauge", "bind": {"main": "slot:tank1"}, "dwell_s": 6, "rev": 41}]
    # a stale rev: one retry with the re-read rev
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/v1/apps", json={"rev": 50, "apps": []})
    aioclient_mock.put(f"{BASE}/api/v1/cards/tank", status=409, json={"error": "stale_rev", "rev": 51})
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("smartghar", "display_card", {
            ATTR_ENTITY_ID: eid, "id": "tank", "template": "gauge"}, blocking=True)
    assert len(calls(aioclient_mock, "PUT", "/api/v1/cards/tank")) == 2     # tried twice, then gave up
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("smartghar", "display_card", {
            ATTR_ENTITY_ID: eid, "id": "Bad Id", "template": "gauge"}, blocking=True)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("smartghar", "display_card", {
            ATTR_ENTITY_ID: eid, "id": "ok", "template": "nope"}, blocking=True)


async def test_display_counter_and_command(hass, setup_auvra, aioclient_mock) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices_v3())
    eid = _eid(hass, "text", "message")
    await hass.services.async_call("smartghar", "display_counter",
        {ATTR_ENTITY_ID: eid, "action": "inc", "app": "visitors"}, blocking=True)
    await hass.services.async_call("smartghar", "display_counter",
        {ATTR_ENTITY_ID: eid, "action": "set", "app": "visitors", "value": 12}, blocking=True)
    await hass.services.async_call("smartghar", "display_command",
        {ATTR_ENTITY_ID: eid, "command": "show_app", "params": {"app": "tank", "seconds": 20}}, blocking=True)
    await hass.services.async_call("smartghar", "display_command",
        {ATTR_ENTITY_ID: eid, "command": "unpin"}, blocking=True)
    assert calls(aioclient_mock, "POST", "/api/v1/devices/1/command") == [
        {"cmd": "counter_inc", "app": "visitors"},
        {"cmd": "counter_set", "app": "visitors", "value": 12},
        {"cmd": "show_app", "app": "tank", "seconds": 20},
        {"cmd": "unpin"},
    ]
    for data in ({"action": "set", "app": "visitors"},):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call("smartghar", "display_counter", {ATTR_ENTITY_ID: eid, **data}, blocking=True)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("smartghar", "display_command",
            {ATTR_ENTITY_ID: eid, "command": "format_disk"}, blocking=True)


# ---- HA: entities ----------------------------------------------------------------------------


def _state(hass, domain, key):
    entity_id = _eid(hass, domain, key)
    assert entity_id is not None, (domain, key)
    return hass.states.get(entity_id)


async def test_v3_entities_exist_and_read_state(hass, setup_auvra) -> None:
    await setup_auvra(DISPLAY_INFO, display_devices_v3(state={"pinned": "tank", "fault": ["data_quota"]}))
    assert _state(hass, "sensor", "timer_tmr").state == "running"
    assert _state(hass, "sensor", "timer_tmr").attributes["remaining_s"] == 540
    assert _state(hass, "sensor", "timer_tea").state == "idle"
    assert _state(hass, "sensor", "counter_visitors").state == "7.0"
    assert _state(hass, "sensor", "score_score").state == "3 - 2"
    assert _state(hass, "sensor", "score_score").attributes["team_b"] == 2
    assert _state(hass, "binary_sensor", "pinned").state == "on"
    assert _state(hass, "binary_sensor", "pinned").attributes["app"] == "tank"
    assert _state(hass, "binary_sensor", "fault_data_quota").state == "on"
    assert _state(hass, "binary_sensor", "fault_data_key").state == "off"
    reg = er.async_get(hass)
    assert reg.async_get(_eid(hass, "sensor", "push_seen")).disabled_by is not None
    touch = reg.async_get(_eid(hass, "select", "touch_model"))
    assert touch.disabled_by is not None and touch.entity_category.value == "config"


async def test_timer_counter_entities_follow_the_state(hass, setup_auvra) -> None:
    entry = await setup_auvra(DISPLAY_INFO, display_devices_v3())
    coordinator = hass.data["smartghar"][entry.entry_id]
    # the owner adds a second counter app: its entity appears without a reload
    assert _eid(hass, "sensor", "counter_laps") is None
    coordinator._handle_ws_msg({"kind": "event", "device_id": 1, "state": {
        "counters": [{"app": "visitors", "value": 8}, {"app": "laps", "value": 1}],
        "timers": [{"app": "tmr", "state": "done", "remaining_s": 0, "duration_s": 900, "done_seq": 3}]}})
    await hass.async_block_till_done()
    assert _state(hass, "sensor", "counter_visitors").state == "8.0"
    assert _state(hass, "sensor", "counter_laps").state == "1.0"
    assert _state(hass, "sensor", "timer_tmr").state == "done"
    assert _state(hass, "sensor", "timer_tea").state == "unavailable"     # its app is gone from the list


async def test_v3_entities_need_the_state_keys(hass, setup_auvra) -> None:
    from .fixtures_display import display_devices  # noqa: PLC0415
    await setup_auvra(DISPLAY_INFO, display_devices())        # a display that sends none of the v3 keys
    prefix = f"smartghar_{HUB_ID}_display_1_"
    keys = {e.unique_id.removeprefix(prefix) for e in er.async_get(hass).entities.values()
            if e.platform == "smartghar" and e.unique_id.startswith(prefix)}
    assert not {k for k in keys if k.startswith(("timer_", "counter_", "score_"))}
    assert keys.isdisjoint({"pinned", "push_seen", "touch_model"})


async def test_touch_model_select_writes_config(hass, setup_auvra, aioclient_mock, monkeypatch) -> None:
    from custom_components.smartghar import select  # noqa: PLC0415
    monkeypatch.setattr(select.SmartGharDisplayTouchModel, "_attr_entity_registry_enabled_default", True)
    await setup_auvra(DISPLAY_INFO, display_devices_v3())
    entity_id = _eid(hass, "select", "touch_model")
    assert hass.states.get(entity_id).state == "apps"
    await hass.services.async_call("select", "select_option",
        {ATTR_ENTITY_ID: entity_id, "option": "classic"}, blocking=True)
    assert calls(aioclient_mock, "PUT", "/api/v1/devices/1") == [{"touch_model": "classic"}]


# ---- feed mapper -----------------------------------------------------------------------------


def test_feed_line_extras_parse_and_round_trip() -> None:
    text = ("tank1 = sensor.tank | Drinking | % | water | template=hero | trend=auto | delta=auto\n"
            "pwr = sensor.power | | | | series=history | level=pct | ttl=120 | attr=power_w | color=#ff8800\n"
            "old = sensor.old | Old | C | sun")
    feeds, errors = parse_feed_slots(text)
    assert errors == []
    assert feeds[0] == {"slot": "tank1", "entity_id": "sensor.tank", "label": "Drinking", "unit": "%",
                        "icon": "water", "template": "hero", "trend": "auto", "delta": "auto"}
    assert feeds[1]["series"] == "history" and feeds[1]["ttl"] == "120" and feeds[1]["label"] == ""
    assert feeds[2] == {"slot": "old", "entity_id": "sensor.old", "label": "Old", "unit": "C", "icon": "sun"}
    assert parse_feed_slots(format_feed_slots(feeds)) == (feeds, [])
    # an option dict saved before lap F1 (no extras) still reads and prints as before
    legacy = [{"slot": "t", "entity_id": "sensor.t", "label": "L", "unit": "%", "icon": "i"}]
    assert format_feed_slots(legacy) == "t = sensor.t | L | % | i"


@pytest.mark.parametrize("line", [
    "a = sensor.x | | | | template=nope", "a = sensor.x | | | | trend=sideways", "a = sensor.x | | | | ttl=5",
    "a = sensor.x | | | | ttl=999999999", "a = sensor.x | | | | bogus=1", "a = sensor.x | | | | template",
    "a = sensor.x | | | | series=Bad-Attr", "a = sensor.x | | | | trend=up | trend=down",
    "a = sensor.x | | | | delta=", "a = sensor.x | | | | color=",
])
def test_feed_line_extras_errors(line) -> None:
    feeds, errors = parse_feed_slots(line)
    assert feeds == [] and len(errors) == 1 and errors[0].startswith("line 1:")


def test_history_and_auto_trend_delta() -> None:
    hist = advance_history(None, 10.0)
    assert feed_push_kwargs({"trend": "auto", "delta": "auto"}, {}, hist) == {}       # nothing to compare yet
    hist = advance_history(hist, 12.5)
    assert feed_push_kwargs({"trend": "auto", "delta": "auto"}, {}, hist) == {"trend": "up", "delta": "+2.5"}
    assert advance_history(hist, 12.5) == hist                                         # a refresh keeps the last change
    hist = advance_history(hist, 11.0)
    assert feed_push_kwargs({"trend": "auto", "delta": "auto"}, {}, hist) == {"trend": "down", "delta": "-1.5"}
    assert feed_push_kwargs({"trend": "flat", "delta": "x", "ttl": "90", "color": "bad"}, {}, hist) == {
        "trend": "flat", "delta": "x", "ttl": 90, "color": "bad"}
    attrs = {"history": [1, 2, 3], "pct": 42}
    assert feed_push_kwargs({"series": "history", "level": "pct"}, attrs, hist) == {"series": [1, 2, 3], "level": 42}
    assert advance_history(hist, None) == hist


async def test_feed_pushes_trend_delta_series_level_ttl_and_makes_the_card(
    hass, setup_auvra, aioclient_mock
) -> None:
    hass.states.async_set("sensor.power", "5", {"unit_of_measurement": "kW", "friendly_name": "Power",
                                               "history": [1, 2, 5], "pct": 40, "watts": 5000})
    feeds = [{"slot": "pwr", "entity_id": "sensor.power", "label": "", "unit": "", "icon": "bolt",
              "template": "spark", "trend": "auto", "delta": "auto", "series": "history",
              "level": "pct", "ttl": "120"}]
    await setup_auvra(DISPLAY_INFO, display_devices_v3(), options={CONF_DISPLAY_FEEDS: feeds},
                      apps={"rev": 9, "apps": [{"id": "clock", "type": "clock"}]})
    await hass.async_block_till_done()
    assert calls(aioclient_mock, "PUT", "/api/v1/cards/pwr") == [
        {"template": "spark", "bind": {"main": "slot:pwr"}, "rev": 9}]
    assert calls(aioclient_mock, "POST", "/api/v1/push") == [
        {"slot": "pwr", "value": "5", "ttl_s": 120, "unit": "kW", "label": "Power", "icon": "bolt",
         "level": 40, "series": [1, 2, 5]}]          # first value: no previous, so no trend or delta yet
    hass.states.async_set("sensor.power", "7", {"unit_of_measurement": "kW", "friendly_name": "Power",
                                               "history": [1, 2, 5, 7], "pct": 55})
    await hass.async_block_till_done()
    # the second push is held by the 5 s per-slot spacing; the pure history logic is tested above
    assert len(calls(aioclient_mock, "PUT", "/api/v1/cards/pwr")) == 1                # never made twice


async def test_feed_card_is_not_replaced_when_the_app_exists(hass, setup_auvra, aioclient_mock) -> None:
    hass.states.async_set("sensor.power", "5")
    feeds = [{"slot": "pwr", "entity_id": "sensor.power", "label": "", "unit": "", "icon": "", "template": "hero"}]
    await setup_auvra(DISPLAY_INFO, display_devices_v3(), options={CONF_DISPLAY_FEEDS: feeds},
                      apps={"rev": 9, "apps": [{"id": "pwr", "type": "card"}]})
    await hass.async_block_till_done()
    assert calls(aioclient_mock, "PUT", "/api/v1/cards/pwr") == []
