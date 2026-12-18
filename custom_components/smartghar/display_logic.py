"""Pure helpers for the PixelDisplay (device kind "display").

No Home Assistant imports on purpose, like speaker_logic.py: the entities wrap
these results, and tests/test_display_logic.py runs them without Home Assistant.

UNVERIFIED ON HARDWARE: every key below comes from DISPLAY_API_SPEC.md (PixelDisplay
repo, hardware/modular), draft 2. No firmware that speaks it exists yet.

Device state (from /api/v1/devices, kind="display"):
    power "on"|"sleep", app, app_idx, apps (list of ids), brightness_mode
    "auto"|"manual", brightness 1..100, occupied/presence bool|None,
    presence_nearest_cm, temperature_c, humidity_pct, illuminance_lx,
    last_input {seq, src, action, ts}, status_icon, fault [str], time_valid
Config keys (write, flat PUT /api/v1/devices/<id>): screen_on, brightness_auto,
    brightness, app, rotate, dwell_s, theme, sleep_after_min, temp_offset_c,
    touch_actions. Commands: message, clear.
"""
from __future__ import annotations

import re
from typing import Any

CAP_DISPLAY = "display"
CAP_APPS = "display_apps"
CAP_MESSAGE = "display_message"
CAP_TOUCH = "touch"
CAP_DIAL = "dial"
CAP_TEMPERATURE = "temperature"
CAP_HUMIDITY = "humidity"
CAP_ILLUMINANCE = "illuminance"
CAP_PRESENCE = "presence"

# Select option meaning "go back to the app rotation" (PUT app "").
ROTATION_OPTION = "rotation"

MESSAGE_MAX_BYTES = 160
MESSAGE_DEFAULT_S = 15
MESSAGE_MIN_S = 3
MESSAGE_MAX_S = 300

# Data slots: the device keeps a small fixed table; ids are short slugs.
SLOT_ID_RE = re.compile(r"^[a-z0-9_]{1,16}$")
# Spec 3.3 / section 6 item 7: 1 push per slot per 5 s, refresh every ttl/2.
PUSH_MIN_INTERVAL_S = 5.0
PUSH_DEFAULT_TTL_S = 600
PUSH_MIN_TTL_S = 10
PUSH_MAX_TTL_S = 86400

# Device events (state.events, firmware lap F1): the ring keeps the last 8, oldest first.
DISPLAY_EVENT_TYPES = (
    "timer_done", "work_break", "habit_done", "reset_press", "alarm_ring", "countdown_zero",
)
EVENT_BUS_NAME = "smartghar_display_event"

TOUCH_EVENT_TYPES = [
    "left_tap", "left_hold", "centre_tap", "centre_hold", "right_tap", "right_hold",
]
DIAL_EVENT_TYPES = ["cw", "ccw", "press", "long_press"]

_TOUCH_SRC = {"touch_left": "left", "touch_centre": "centre", "touch_right": "right"}


def capabilities(info: dict[str, Any] | None) -> frozenset[str]:
    """The capability set from /api/v1/info (empty when absent or malformed)."""
    if not info:
        return frozenset()
    caps = info.get("capabilities")
    if not isinstance(caps, list):
        return frozenset()
    return frozenset(c for c in caps if isinstance(c, str))


def display_state(dev: dict[str, Any] | None) -> dict[str, Any]:
    state = (dev or {}).get("state")
    return state if isinstance(state, dict) else {}


def display_config(dev: dict[str, Any] | None) -> dict[str, Any]:
    config = (dev or {}).get("config")
    return config if isinstance(config, dict) else {}


def lookup(dev: dict[str, Any] | None, key: str) -> Any:
    """state[key], else config[key] (the contract puts both in state)."""
    for block in (display_state(dev), display_config(dev)):
        if key in block:
            return block[key]
    return None


def as_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def screen_is_on(dev: dict[str, Any] | None) -> bool | None:
    """state.power "on" -> True, "sleep" -> False, anything else unknown."""
    power = display_state(dev).get("power")
    if power == "on":
        return True
    if power == "sleep":
        return False
    return None


def brightness_is_auto(dev: dict[str, Any] | None) -> bool | None:
    mode = display_state(dev).get("brightness_mode")
    if mode == "auto":
        return True
    if mode == "manual":
        return False
    return None


def occupied(dev: dict[str, Any] | None) -> bool | None:
    """Presence: `occupied` (Q10 recommendation), else the draft key `presence`.
    None when no radar is fitted (null or absent)."""
    state = display_state(dev)
    for key in ("occupied", "presence"):
        value = state.get(key)
        if isinstance(value, bool):
            return value
    return None


def app_options(dev: dict[str, Any] | None) -> list[str]:
    """Apps in rotation (state.apps, else config.apps) plus "rotation"."""
    raw = lookup(dev, "apps")
    apps: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            app_id = item.get("id") if isinstance(item, dict) else item
            if isinstance(app_id, str) and app_id and app_id not in apps:
                apps.append(app_id)
    current = display_state(dev).get("app")
    if isinstance(current, str) and current and current not in apps:
        apps.append(current)
    return [*apps, ROTATION_OPTION]


def current_app(dev: dict[str, Any] | None) -> str | None:
    app = display_state(dev).get("app")
    return app if isinstance(app, str) and app else None


def app_put_value(option: str) -> str:
    """Select option -> value for PUT app ("" resumes the rotation)."""
    return "" if option == ROTATION_OPTION else option


def theme_options(dev: dict[str, Any] | None) -> list[str]:
    """Theme ids from config.themes / state.themes (ids or {id, name}),
    with the current theme included. Empty when the device lists none."""
    raw = lookup(dev, "themes")
    themes: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            theme_id = item.get("id") if isinstance(item, dict) else item
            if isinstance(theme_id, str) and theme_id and theme_id not in themes:
                themes.append(theme_id)
    current = lookup(dev, "theme")
    if isinstance(current, str) and current and current not in themes:
        themes.append(current)
    return themes


def input_event(last_input: Any) -> tuple[str, str] | None:
    """state.last_input -> ("touch"|"dial", event_type) or None if unknown.

    touch_left + tap -> ("touch", "left_tap"); dial_cw -> ("dial", "cw");
    dial_press + tap -> "press"; dial_press hold / long_hold -> "long_press".
    """
    if not isinstance(last_input, dict):
        return None
    src = last_input.get("src")
    action = last_input.get("action")
    if src in _TOUCH_SRC and action in ("tap", "hold"):
        return "touch", f"{_TOUCH_SRC[src]}_{action}"
    if src == "dial_cw":
        return "dial", "cw"
    if src == "dial_ccw":
        return "dial", "ccw"
    if src == "dial_press":
        if action == "tap":
            return "dial", "press"
        if action in ("hold", "long_hold"):
            return "dial", "long_press"
    return None


def input_seq(last_input: Any) -> int | None:
    if not isinstance(last_input, dict):
        return None
    seq = last_input.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        return None
    return seq


def message_command(
    text: str,
    duration: int | None = None,
    icon: str | None = None,
    color: str | None = None,
    repeat: int | None = None,
    priority: str | None = None,
) -> dict[str, Any]:
    """Body for POST /devices/1/command {"cmd":"message", ...} (spec 2.3).

    Raises ValueError on text that is empty or over 160 UTF-8 bytes."""
    text = (text or "").strip()
    if not text:
        raise ValueError("message text is empty")
    if len(text.encode("utf-8")) > MESSAGE_MAX_BYTES:
        raise ValueError(f"message is longer than {MESSAGE_MAX_BYTES} bytes")
    body: dict[str, Any] = {
        "text": text,
        "duration_s": min(max(int(duration or MESSAGE_DEFAULT_S), MESSAGE_MIN_S), MESSAGE_MAX_S),
    }
    if icon:
        body["icon"] = icon
    if color:
        body["color"] = color
    if repeat:
        body["repeat"] = min(max(int(repeat), 1), 10)
    if priority in ("normal", "urgent"):
        body["priority"] = priority
    return body


def push_body(
    slot: str,
    value: Any,
    unit: str | None = None,
    label: str | None = None,
    icon: str | None = None,
    ttl: int | None = None,
) -> dict[str, Any]:
    """Body for POST /api/v1/push (spec 3.3). Raises ValueError on a bad slot or
    a value that is not a string or number. ttl is clamped to 10 s..24 h."""
    if not isinstance(slot, str) or not SLOT_ID_RE.match(slot):
        raise ValueError("slot must be 1-16 characters of a-z, 0-9 and _")
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("value must be a string or a number")
    body: dict[str, Any] = {
        "slot": slot,
        "value": value if isinstance(value, str) else f"{value:g}",
        "ttl_s": min(max(int(ttl or PUSH_DEFAULT_TTL_S), PUSH_MIN_TTL_S), PUSH_MAX_TTL_S),
    }
    if unit:
        body["unit"] = unit
    if label:
        body["label"] = label[:16]
    if icon:
        body["icon"] = icon
    # A percentage also goes as `level` so a bar app can draw it (spec 3.3).
    if unit == "%":
        number = as_number(value)
        if number is not None:
            body["level"] = min(max(int(round(number)), 0), 100)
    return body


def parse_feed_slots(text: str | None) -> tuple[list[dict[str, str]], list[str]]:
    """Options-flow text -> feed mapping, plus one error string per bad line.

    One slot per line: `slot_id = entity_id | label | unit | icon`
    (label, unit, icon optional). Blank lines and lines starting with # are
    skipped. Returns ([{slot, entity_id, label, unit, icon}, ...], errors).
    """
    feeds: list[dict[str, str]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for number, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        slot, sep, rest = line.partition("=")
        slot = slot.strip()
        parts = [p.strip() for p in rest.split("|")] if sep else []
        entity_id = parts[0] if parts else ""
        if not SLOT_ID_RE.match(slot):
            errors.append(f"line {number}: bad slot id")
        elif not re.match(r"^[a-z_]+\.[a-z0-9_]+$", entity_id):
            errors.append(f"line {number}: bad entity id")
        elif slot in seen:
            errors.append(f"line {number}: slot {slot} repeated")
        else:
            seen.add(slot)
            parts += [""] * (4 - len(parts))
            feeds.append({
                "slot": slot, "entity_id": entity_id,
                "label": parts[1], "unit": parts[2], "icon": parts[3],
            })
    return feeds, errors


def format_feed_slots(feeds: list[dict[str, str]] | None) -> str:
    """Inverse of parse_feed_slots, for the options form default."""
    lines = []
    for f in feeds or []:
        extra = "|".join([f.get("label", ""), f.get("unit", ""), f.get("icon", "")]).rstrip("|")
        lines.append(f"{f['slot']} = {f['entity_id']}" + (f" | {extra}" if extra else ""))
    return "\n".join(lines)


def feed_value(state: str | None) -> str | int | float | None:
    """HA entity state string -> a pushable value; None for unknown/unavailable."""
    if state is None or state in ("unknown", "unavailable", ""):
        return None
    try:
        number = float(state)
    except ValueError:
        return state
    return int(number) if number.is_integer() and "." not in state else number


def parse_events(raw: Any) -> list[dict[str, Any]]:
    """state.events -> valid events sorted by seq. An entry needs an int seq >= 1
    and a non-empty string type; app is "" when missing; ts stays the device's
    seconds-since-boot (None when absent). Unknown types are kept (a newer
    firmware may add some); anything malformed is skipped."""
    events: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return events
    for item in raw:
        if not isinstance(item, dict):
            continue
        seq, etype = item.get("seq"), item.get("type")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
            continue
        if not isinstance(etype, str) or not etype:
            continue
        app = item.get("app")
        ts = item.get("ts")
        events.append({
            "seq": seq,
            "type": etype,
            "app": app if isinstance(app, str) else "",
            "ts": ts if isinstance(ts, int) and not isinstance(ts, bool) else None,
        })
    events.sort(key=lambda e: e["seq"])
    return events


def new_events(raw: Any, last_seq: int | None) -> tuple[list[dict[str, Any]], int | None]:
    """Which events to fire now, and the seq to remember.

    last_seq None = first look: remember the newest seq and fire nothing (HA
    start must not replay old events). Normal: every event with seq > last_seq.
    Restart: the device reboots and its seq starts at 1 again, so a newest seq
    BELOW last_seq means the whole ring is new. A reboot followed by more events
    than the old seq before HA looks is not detectable (documented gap).
    An empty or unreadable ring changes nothing."""
    events = parse_events(raw)
    if not events:
        return [], last_seq
    newest = events[-1]["seq"]
    if last_seq is None:
        return [], newest
    if newest < last_seq:
        return events, newest
    return [e for e in events if e["seq"] > last_seq], max(newest, last_seq)
