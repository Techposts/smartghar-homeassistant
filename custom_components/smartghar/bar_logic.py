"""Pure helpers for the PlaySync light bar (device kind "bar").

No Home Assistant imports, like display_logic.py and speaker_logic.py: the entities wrap
these results and tests/test_bar_logic.py runs them without Home Assistant.

UNVERIFIED ON HARDWARE: no PlaySync firmware exists yet. Everything here follows the
contract in docs/protocol/v1.md ("bar" section), written from the PX1 HA brief.

Device state (from /api/v1/devices, kind="bar"):
    mode "light"|"level"|"status"|"game"|"off", on bool, brightness 1..100, color [r,g,b],
    effect str|null, effects [str] (optional), level 0..100, game str|null, players int,
    buzzer "off"|"low"|"normal", events [{seq, type, game?, winner?, score?, ts}]
Writes (flat PUT /api/v1/devices/<id>): on, brightness, color, effect, mode, level, buzzer.
Commands (POST /api/v1/devices/<id>/command): alert, zone, timer.
"""
from __future__ import annotations

import re
from typing import Any

PRODUCT_PLAYSYNC = "playsync"

CAP_BAR = "bar"              # the light, the mode select: every PlaySync lists this
CAP_LEVEL = "bar_level"
CAP_BUZZER = "bar_buzzer"
CAP_GAME = "bar_game"        # game state, players, game events
CAP_ALERT = "bar_alert"
CAP_ZONE = "bar_zone"
CAP_TIMER = "bar_timer"
CAP_BUTTONS = "bar_buttons"  # the Arcade's own arcade buttons

MODEL_PLAYSYNC = "PlaySync"
MODEL_PLAYSYNC_ARCADE = "PlaySync Arcade"
MODEL_PLAYSYNC_LITE = "PlaySync Lite"

MODES = ("light", "level", "status", "game", "off")
# HA never starts a game: it can show and leave a mode, not enter "game".
WRITABLE_MODES = ("light", "level", "status", "off")
BUZZER_LEVELS = ("off", "low", "normal")
DEFAULT_EFFECTS = ("Rainbow", "Comet", "Diya", "Aurora", "Sparkle", "Breathe")
GAME_EVENT_TYPES = ("game_started", "game_over", "six", "wicket")
ZONES = (1, 2, 3, 4)

ALERT_PATTERN_RE = re.compile(r"^[a-z0-9_]{1,16}$")
ALERT_REPEAT_MAX = 20
TIMER_MAX_S = 86400
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def capabilities(info: dict[str, Any] | None) -> frozenset[str]:
    """The capability set from /api/v1/info (empty when absent or malformed)."""
    caps = (info or {}).get("capabilities")
    if not isinstance(caps, list):
        return frozenset()
    return frozenset(c for c in caps if isinstance(c, str))


def bar_state(dev: dict[str, Any] | None) -> dict[str, Any]:
    state = (dev or {}).get("state")
    return state if isinstance(state, dict) else {}


def bar_config(dev: dict[str, Any] | None) -> dict[str, Any]:
    config = (dev or {}).get("config")
    return config if isinstance(config, dict) else {}


def lookup(dev: dict[str, Any] | None, key: str) -> Any:
    """state[key], else config[key]."""
    for block in (bar_state(dev), bar_config(dev)):
        if key in block:
            return block[key]
    return None


def playsync_model(info: dict[str, Any] | None) -> str:
    """"PlaySync Arcade" or "PlaySync Lite", from what the device reports.

    Order: info.model, then info.variant (text containing "arcade" or "lite"), then
    the `bar_buttons` capability (only the Arcade has arcade buttons). Anything else
    is plain "PlaySync" rather than a guess."""
    info = info or {}
    for key in ("model", "variant"):
        text = info.get(key)
        if isinstance(text, str):
            low = text.lower()
            if "arcade" in low:
                return MODEL_PLAYSYNC_ARCADE
            if "lite" in low:
                return MODEL_PLAYSYNC_LITE
    if CAP_BUTTONS in capabilities(info):
        return MODEL_PLAYSYNC_ARCADE
    return MODEL_PLAYSYNC


def as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def mode_of(dev: dict[str, Any] | None) -> str | None:
    mode = lookup(dev, "mode")
    return mode if mode in MODES else None


def is_on(dev: dict[str, Any] | None) -> bool | None:
    """state.on, else derived from mode (anything but "off" is lit)."""
    on = lookup(dev, "on")
    if isinstance(on, bool):
        return on
    mode = mode_of(dev)
    if mode is None:
        return None
    return mode != "off"


def brightness_pct(dev: dict[str, Any] | None) -> int | None:
    value = as_int(lookup(dev, "brightness"))
    if value is None:
        return None
    return max(0, min(100, value))


def pct_to_ha(pct: int | None) -> int | None:
    """Device 0-100 % to Home Assistant 0-255."""
    return None if pct is None else max(0, min(255, round(pct * 255 / 100)))


def ha_to_pct(value: int) -> int:
    """Home Assistant 0-255 to device 1-100 % (never 0: that is "off")."""
    return max(1, min(100, round(value * 100 / 255)))


def rgb_of(dev: dict[str, Any] | None) -> tuple[int, int, int] | None:
    raw = lookup(dev, "color")
    if isinstance(raw, str):
        try:
            return parse_color(raw)
        except ValueError:
            return None
    if isinstance(raw, (list, tuple)) and len(raw) == 3:
        try:
            parts = [as_int(v) for v in raw]
        except (TypeError, ValueError):
            return None
        if all(p is not None and 0 <= p <= 255 for p in parts):
            return (parts[0], parts[1], parts[2])  # type: ignore[return-value]
    return None


def effect_list(dev: dict[str, Any] | None) -> list[str]:
    """The effects the device lists (state/config `effects`), else the contract's six."""
    raw = lookup(dev, "effects")
    if isinstance(raw, list):
        names = [e for e in raw if isinstance(e, str) and e]
        if names:
            return names
    return list(DEFAULT_EFFECTS)


def current_effect(dev: dict[str, Any] | None) -> str | None:
    effect = lookup(dev, "effect")
    return effect if isinstance(effect, str) and effect else None


def level_of(dev: dict[str, Any] | None) -> int | None:
    value = as_int(lookup(dev, "level"))
    return None if value is None else max(0, min(100, value))


def buzzer_of(dev: dict[str, Any] | None) -> str | None:
    value = lookup(dev, "buzzer")
    return value if value in BUZZER_LEVELS else None


def players_of(dev: dict[str, Any] | None) -> int | None:
    value = as_int(lookup(dev, "players"))
    return None if value is None or value < 0 else value


def game_of(dev: dict[str, Any] | None) -> str | None:
    value = lookup(dev, "game")
    return value if isinstance(value, str) and value else None


def parse_color(value: Any) -> tuple[int, int, int]:
    """"#rrggbb" / "rrggbb" or [r, g, b] (0-255) to a tuple; ValueError otherwise."""
    if isinstance(value, str):
        match = _HEX_RE.match(value.strip())
        if not match:
            raise ValueError("colour must be #rrggbb or [r, g, b]")
        raw = match.group(1)
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    if isinstance(value, (list, tuple)) and len(value) == 3:
        parts = []
        for part in value:
            if isinstance(part, bool) or not isinstance(part, (int, float)):
                raise ValueError("colour must be #rrggbb or [r, g, b]")
            parts.append(int(part))
        if all(0 <= p <= 255 for p in parts):
            return (parts[0], parts[1], parts[2])
    raise ValueError("colour must be #rrggbb or [r, g, b] with values 0-255")


def light_fields(
    *,
    brightness: int | None = None,
    rgb: tuple[int, int, int] | None = None,
    effect: str | None = None,
    effects: list[str] | None = None,
) -> dict[str, Any]:
    """The PUT body for light.turn_on: always on; brightness HA 0-255 -> 1-100 %."""
    fields: dict[str, Any] = {"on": True}
    if brightness is not None:
        fields["brightness"] = ha_to_pct(brightness)
    if rgb is not None:
        fields["color"] = [int(c) for c in rgb]
    if effect is not None:
        if effects is not None and effect not in effects:
            raise ValueError(f"unknown effect {effect!r}; the bar offers {', '.join(effects)}")
        fields["effect"] = effect
    return fields


def alert_command(
    pattern: str | None,
    color: Any,
    repeat: int | None,
    sound: bool | None,
    urgent: bool | None,
) -> dict[str, Any]:
    """Params of the `alert` command. `pattern` is a device pattern id (the device
    refuses one it does not have); the alert plays over what is showing, then the bar
    gives that back. Without `urgent` it waits for a round to end."""
    body: dict[str, Any] = {"pattern": "pulse" if pattern is None else pattern}
    if not isinstance(body["pattern"], str) or not ALERT_PATTERN_RE.match(body["pattern"]):
        raise ValueError("pattern must be 1-16 characters of a-z, 0-9 and _")
    if color is not None:
        body["color"] = list(parse_color(color))
    if repeat is not None:
        if isinstance(repeat, bool) or not isinstance(repeat, int) or not 1 <= repeat <= ALERT_REPEAT_MAX:
            raise ValueError(f"repeat must be 1 to {ALERT_REPEAT_MAX}")
        body["repeat"] = repeat
    if sound is not None:
        body["sound"] = bool(sound)
    if urgent is not None:
        body["urgent"] = bool(urgent)
    return body


def zone_command(zone: Any, value: Any, color: Any = None) -> dict[str, Any]:
    """Params of the `zone` command: zone 1-4, value 0-100 (how much of the zone is lit)."""
    if isinstance(zone, bool) or zone not in ZONES:
        raise ValueError("zone must be 1, 2, 3 or 4")
    number = as_int(value)
    if number is None or not 0 <= number <= 100:
        raise ValueError("value must be 0 to 100")
    body: dict[str, Any] = {"zone": int(zone), "value": number}
    if color is not None:
        body["color"] = list(parse_color(color))
    return body


def timer_command(seconds: Any) -> dict[str, Any]:
    """Params of the `timer` command: seconds 0-86400 (0 cancels a running timer)."""
    number = as_int(seconds)
    if number is None or not 0 <= number <= TIMER_MAX_S:
        raise ValueError(f"seconds must be 0 to {TIMER_MAX_S}")
    return {"seconds": number}


def parse_events(raw: Any) -> list[dict[str, Any]]:
    """The device's event ring, oldest first, only well-formed rows of a known type."""
    if not isinstance(raw, list):
        return []
    rows: dict[int, dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        seq, kind = item.get("seq"), item.get("type")
        if isinstance(seq, bool) or not isinstance(seq, int) or kind not in GAME_EVENT_TYPES:
            continue
        rows[seq] = item
    return [rows[s] for s in sorted(rows)]


def new_events(raw: Any, last_seq: int | None) -> tuple[list[dict[str, Any]], int | None]:
    """Which events to fire now and the seq to remember (same rules as the display ring:
    first look fires nothing; a newest seq below the last one means the device rebooted
    and the whole ring is new)."""
    events = parse_events(raw)
    if not events:
        return [], last_seq
    newest = events[-1]["seq"]
    if last_seq is None:
        return [], newest
    if newest < last_seq:
        return events, newest
    return [e for e in events if e["seq"] > last_seq], max(newest, last_seq)


def event_attributes(event: dict[str, Any]) -> dict[str, Any]:
    """The extra data an event entity carries: seq plus game, winner, score when present."""
    data: dict[str, Any] = {"seq": event["seq"]}
    for key in ("game", "winner", "score"):
        if event.get(key) is not None:
            data[key] = event[key]
    return data
