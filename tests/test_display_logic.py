"""Pure PixelDisplay helpers (display_logic.py): no Home Assistant needed.

Run with pytest, or `python3 tests/test_display_logic.py` on a machine without
Home Assistant. Payload shapes come from DISPLAY_API_SPEC.md (unverified on
hardware).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "smartghar"))
import display_logic as dl  # noqa: E402


def _dev(state=None, config=None):
    return {"id": 1, "kind": "display", "state": state or {}, "config": config or {}}


def test_capabilities_tolerates_garbage():
    assert dl.capabilities({"capabilities": ["display", 3, None]}) == {"display"}
    assert dl.capabilities({"capabilities": "display"}) == frozenset()
    assert dl.capabilities(None) == frozenset()


def test_screen_and_brightness_mode():
    assert dl.screen_is_on(_dev({"power": "on"})) is True
    assert dl.screen_is_on(_dev({"power": "sleep"})) is False
    assert dl.screen_is_on(_dev({})) is None
    assert dl.brightness_is_auto(_dev({"brightness_mode": "auto"})) is True
    assert dl.brightness_is_auto(_dev({"brightness_mode": "manual"})) is False
    assert dl.brightness_is_auto(_dev({"brightness_mode": "x"})) is None


def test_occupied_prefers_occupied_and_ignores_null():
    assert dl.occupied(_dev({"occupied": True, "presence": False})) is True
    assert dl.occupied(_dev({"presence": False})) is False
    assert dl.occupied(_dev({"presence": None})) is None  # no radar fitted
    assert dl.occupied(_dev({})) is None


def test_app_options_and_put_value():
    dev = _dev({"app": "clock", "apps": ["clock", {"id": "weather"}, "clock", ""]})
    assert dl.app_options(dev) == ["clock", "weather", "rotation"]
    # A held app that is not in the rotation list is still selectable/current.
    assert dl.app_options(_dev({"app": "msg", "apps": ["clock"]})) == ["clock", "msg", "rotation"]
    assert dl.app_put_value("rotation") == ""
    assert dl.app_put_value("weather") == "weather"


def test_theme_options_include_current():
    dev = _dev(config={"theme": "mine", "themes": ["warm", {"id": "mono"}]})
    assert dl.theme_options(dev) == ["warm", "mono", "mine"]
    assert dl.theme_options(_dev()) == []


def test_input_event_mapping():
    ev = dl.input_event
    assert ev({"src": "touch_left", "action": "tap"}) == ("touch", "left_tap")
    assert ev({"src": "touch_centre", "action": "hold"}) == ("touch", "centre_hold")
    assert ev({"src": "touch_right", "action": "hold"}) == ("touch", "right_hold")
    assert ev({"src": "dial_cw", "action": "tap"}) == ("dial", "cw")
    assert ev({"src": "dial_ccw", "action": "tap"}) == ("dial", "ccw")
    assert ev({"src": "dial_press", "action": "tap"}) == ("dial", "press")
    assert ev({"src": "dial_press", "action": "long_hold"}) == ("dial", "long_press")
    assert ev({"src": "touch_left", "action": "long_hold"}) is None  # 10 s is not forwarded
    assert ev({"src": "nope", "action": "tap"}) is None
    assert ev(None) is None
    for kind, types in (("touch", dl.TOUCH_EVENT_TYPES), ("dial", dl.DIAL_EVENT_TYPES)):
        assert all(t for t in types)
    assert dl.input_seq({"seq": 7}) == 7
    assert dl.input_seq({"seq": True}) is None
    assert dl.input_seq({}) is None


def test_message_command_payload():
    assert dl.message_command("Hi") == {"text": "Hi", "duration_s": 15}
    full = dl.message_command(
        " Door ", duration=999, icon="door", color="#ff0000", repeat=50, priority="urgent"
    )
    assert full == {"text": "Door", "duration_s": 600, "icon": "door", "color": "#ff0000",
                    "repeat": 10, "priority": "urgent"}
    assert dl.message_command("x", duration=1)["duration_s"] == 1
    assert "priority" not in dl.message_command("x", priority="bogus")
    for bad in ("", "   ", "x" * 96, "ह" * 32):  # 32 Devanagari chars = 96 bytes (the panel cuts at 95; lap F1)
        try:
            dl.message_command(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")
    assert dl.message_command("ह" * 31)["text"]  # 93 bytes


def test_push_body_payload():
    assert dl.push_body("tank1", 67, unit="%", label="Drinking") == {
        "slot": "tank1", "value": "67", "ttl_s": 600, "unit": "%",
        "label": "Drinking", "level": 67,
    }
    assert dl.push_body("t", 21.5, ttl=1)["value"] == "21.5"
    assert dl.push_body("t", 21.5, ttl=1)["ttl_s"] == 10
    assert dl.push_body("t", "open", ttl=10**9)["ttl_s"] == 604800
    assert dl.push_body("t", "x", label="L" * 40)["label"] == "L" * 16
    assert "level" not in dl.push_body("t", "open", unit="%")  # not numeric
    for slot, value in (("Bad Slot", 1), ("", 1), ("a" * 17, 1), ("ok", None), ("ok", True),
                        ("ok", [1])):
        try:
            dl.push_body(slot, value)
        except ValueError:
            continue
        raise AssertionError(f"accepted {slot!r} {value!r}")


def test_parse_feed_slots():
    text = """
    # comment
    tank1 = sensor.tank_level | Drinking | % | water
    temp = sensor.hall_temp
    """
    feeds, errors = dl.parse_feed_slots(text)
    assert errors == []
    assert feeds == [
        {"slot": "tank1", "entity_id": "sensor.tank_level", "label": "Drinking",
         "unit": "%", "icon": "water"},
        {"slot": "temp", "entity_id": "sensor.hall_temp", "label": "", "unit": "", "icon": ""},
    ]
    assert dl.parse_feed_slots(dl.format_feed_slots(feeds)) == (feeds, [])
    assert dl.parse_feed_slots("")[0] == []
    _, errors = dl.parse_feed_slots("Bad Slot = sensor.x\nok = notanentity\na = sensor.x\na = sensor.y")
    assert len(errors) == 3 and "repeated" in errors[2]


def test_feed_value():
    assert dl.feed_value("67") == 67
    assert dl.feed_value("21.5") == 21.5
    assert dl.feed_value("on") == "on"
    for state in (None, "unknown", "unavailable", ""):
        assert dl.feed_value(state) is None


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as err:
                failed += 1
                print(f"FAIL {name}: {err}")
    sys.exit(1 if failed else 0)
