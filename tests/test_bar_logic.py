"""Pure PlaySync helpers (bar_logic.py): no Home Assistant needed."""
from __future__ import annotations

import pytest

from custom_components.smartghar import bar_logic as bl


def test_model_from_what_the_device_reports() -> None:
    assert bl.playsync_model({"model": "PlaySync Arcade"}) == "PlaySync Arcade"
    assert bl.playsync_model({"model": "playsync lite"}) == "PlaySync Lite"
    assert bl.playsync_model({"model": "PX1", "variant": "Lite pod"}) == "PlaySync Lite"
    assert bl.playsync_model({"capabilities": ["bar", "bar_buttons"]}) == "PlaySync Arcade"
    assert bl.playsync_model({"capabilities": ["bar"]}) == "PlaySync"
    assert bl.playsync_model(None) == "PlaySync"


def test_brightness_conversion_never_reaches_zero() -> None:
    assert bl.ha_to_pct(0) == 1
    assert bl.ha_to_pct(255) == 100
    assert bl.pct_to_ha(100) == 255
    assert bl.pct_to_ha(None) is None


def test_colour_parsing() -> None:
    assert bl.parse_color("#ff8000") == (255, 128, 0)
    assert bl.parse_color([1, 2, 3]) == (1, 2, 3)
    for bad in ("red", [1, 2], [1, 2, 300], [True, 0, 0], 5):
        with pytest.raises(ValueError):
            bl.parse_color(bad)


def test_light_fields_validate_the_effect() -> None:
    assert bl.light_fields() == {"on": True}
    assert bl.light_fields(brightness=128, rgb=(1, 2, 3), effect="Diya", effects=["Diya"]) == {
        "on": True, "brightness": 50, "color": [1, 2, 3], "effect": "Diya",
    }
    with pytest.raises(ValueError, match="unknown effect"):
        bl.light_fields(effect="Nope", effects=["Diya"])


def test_commands() -> None:
    assert bl.alert_command(None, None, None, None, None) == {"pattern": "pulse"}
    assert bl.alert_command("flash", "#00ff00", 3, True, False) == {
        "pattern": "flash", "color": [0, 255, 0], "repeat": 3, "sound": True, "urgent": False,
    }
    for args in (("Bad Pattern", None, None, None, None), ("x", None, 0, None, None),
                 ("x", None, 21, None, None), ("x", "nope", None, None, None)):
        with pytest.raises(ValueError):
            bl.alert_command(*args)
    assert bl.zone_command(2, 40, [1, 2, 3]) == {"zone": 2, "value": 40, "color": [1, 2, 3]}
    for args in ((0, 10), (5, 10), (1, 101), (1, "x"), (True, 10)):
        with pytest.raises(ValueError):
            bl.zone_command(*args)
    assert bl.timer_command(90) == {"seconds": 90}
    assert bl.timer_command(0) == {"seconds": 0}
    for bad in (-1, 86401, None, "x"):
        with pytest.raises(ValueError):
            bl.timer_command(bad)


def test_event_ring_rules() -> None:
    ring = [{"seq": 1, "type": "game_started"}, {"seq": 2, "type": "six"},
            {"seq": 3, "type": "bogus"}, {"seq": True, "type": "six"}, "x"]
    assert [e["seq"] for e in bl.parse_events(ring)] == [1, 2]
    assert bl.new_events(ring, None) == ([], 2)                       # first look: nothing fires
    fresh, last = bl.new_events(ring, 1)
    assert [e["seq"] for e in fresh] == [2] and last == 2
    fresh, last = bl.new_events([{"seq": 1, "type": "wicket"}], 9)    # device rebooted
    assert [e["seq"] for e in fresh] == [1] and last == 1
    assert bl.new_events([], 5) == ([], 5)
    assert bl.new_events("junk", 5) == ([], 5)
    assert bl.event_attributes({"seq": 4, "type": "game_over", "game": "x", "winner": "A", "score": 9}) == {
        "seq": 4, "game": "x", "winner": "A", "score": 9}


def test_state_readers_survive_junk() -> None:
    dev = {"state": {"mode": "weird", "level": "abc", "players": -2, "buzzer": "loud",
                     "color": "#zzzzzz", "effect": 5, "brightness": True}}
    assert bl.mode_of(dev) is None
    assert bl.level_of(dev) is None
    assert bl.players_of(dev) is None
    assert bl.buzzer_of(dev) is None
    assert bl.rgb_of(dev) is None
    assert bl.current_effect(dev) is None
    assert bl.brightness_pct(dev) is None
    assert bl.is_on(dev) is None
    assert bl.is_on({"state": {"mode": "off"}}) is False
    assert bl.effect_list({"state": {"effects": []}}) == list(bl.DEFAULT_EFFECTS)
    assert bl.effect_list(None) == list(bl.DEFAULT_EFFECTS)
