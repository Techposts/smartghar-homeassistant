"""PixelDisplay v3 (firmware lap F1): bus events, services, entities, feed mapper.

Mocked at the HTTP layer. Fixtures: see fixtures_display.py (the events ring literal
is real firmware output from a host test; every other v3 shape is hand-made from the
firmware's source). Nothing here is verified on a device or a real Home Assistant.
"""
from __future__ import annotations

from homeassistant.core import callback

from custom_components.smartghar.display_logic import (
    EVENT_BUS_NAME,
    new_events,
    parse_events,
)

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
