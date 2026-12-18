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

# Limits follow the firmware schema (`schema.limits`, firmware lap F1): the device cuts a message at 95 bytes
# (HA used to allow 160) and takes duration_s 1..600.
MESSAGE_MAX_BYTES = 95
MESSAGE_DEFAULT_S = 15
MESSAGE_MIN_S = 1
MESSAGE_MAX_S = 600

# Data slots: the device keeps a small fixed table; ids are short slugs.
SLOT_ID_RE = re.compile(r"^[a-z0-9_]{1,16}$")
# Spec 3.3 / section 6 item 7: 1 push per slot per 5 s, refresh every ttl/2.
PUSH_MIN_INTERVAL_S = 5.0
PUSH_DEFAULT_TTL_S = 600
PUSH_MIN_TTL_S = 10
PUSH_MAX_TTL_S = 604800     # firmware limit ttl_s 1..604800 (default 900); HA keeps its own default of 600 and a floor of 10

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
    *,
    trend: str | None = None,
    delta: str | None = None,
    level: Any = None,
    series: Any = None,
    color: str | None = None,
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
    # A percentage also goes as `level` so a bar app can draw it (spec 3.3); an explicit level wins.
    if unit == "%":
        number = as_number(value)
        if number is not None:
            body["level"] = min(max(int(round(number)), 0), 100)
    if trend in PUSH_TRENDS:
        body["trend"] = trend
    if delta:
        body["delta"] = str(delta)[:PUSH_DELTA_MAX]
    explicit = as_number(level)
    if explicit is not None:
        body["level"] = min(max(int(round(explicit)), 0), 100)
    points = series_points(series)
    if points:
        body["series"] = points
    if color:
        body["color"] = color
    return body


PUSH_TRENDS = ("up", "down", "flat")
PUSH_DELTA_MAX = 10
PUSH_SERIES_MAX = 32
PUSH_BATCH_MAX = 8


def series_points(raw: Any) -> list[float | int]:
    """A list of numbers (or numeric strings) -> at most the newest 32, whole
    numbers kept as ints. Anything else is dropped; bad entries are skipped."""
    if not isinstance(raw, (list, tuple)):
        return []
    points: list[float | int] = []
    for item in raw:
        number = as_number(item)
        if number is None or number != number or number in (float("inf"), float("-inf")):
            continue
        points.append(int(number) if number.is_integer() else round(number, 3))
    return points[-PUSH_SERIES_MAX:]


def push_batch_body(items: Any) -> dict[str, Any]:
    """Body for POST /api/v1/push with several items: {"items":[<=8]}. Each item
    is a dict of push_body() arguments (slot, value, unit, label, icon, ttl, trend,
    delta, level, series, color). All or nothing, like the device. Raises ValueError."""
    if not isinstance(items, list) or not items:
        raise ValueError("items must be a list with at least one item")
    if len(items) > PUSH_BATCH_MAX:
        raise ValueError(f"at most {PUSH_BATCH_MAX} items per push")
    built = []
    for number, item in enumerate(items, start=1):
        if not isinstance(item, dict) or "slot" not in item or "value" not in item:
            raise ValueError(f"item {number}: needs slot and value")
        unknown = set(item) - _PUSH_ITEM_KEYS
        if unknown:
            raise ValueError(f"item {number}: unknown field {sorted(unknown)[0]}")
        value = item["value"]
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        try:
            built.append(push_body(
                item["slot"], value, item.get("unit"), item.get("label"), item.get("icon"),
                item.get("ttl"), trend=item.get("trend"), delta=item.get("delta"),
                level=item.get("level"), series=item.get("series"), color=item.get("color"),
            ))
        except ValueError as err:
            raise ValueError(f"item {number}: {err}") from err
    return {"items": built}


_PUSH_ITEM_KEYS = {
    "slot", "value", "unit", "label", "icon", "ttl", "trend", "delta", "level", "series", "color",
}

# ---- cards (PUT /api/v1/cards/<id>), generic commands, counters -------------------------

CARD_TEMPLATES = (
    "hero", "gauge", "ticker", "marquee", "rows3", "list", "bars", "compare2", "timer",
    "elapsed", "alert", "scene", "clock", "counter", "scoreboard", "qr", "spark",
)
CARD_ID_RE = re.compile(r"^[a-z0-9_]{1,15}$")
CARD_BIND_MAX = 8
CARD_PAGES_MAX = 4
CARD_LITERAL_MAX = 47
CARD_DWELL = (2, 300)
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _bind_map(raw: Any, where: str) -> dict[str, str]:
    if not isinstance(raw, dict) or not raw:
        raise ValueError(f"{where}: bind must be a map of field -> slot:<id> or a literal")
    if len(raw) > CARD_BIND_MAX:
        raise ValueError(f"{where}: at most {CARD_BIND_MAX} bound fields")
    out: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not re.match(r"^[a-z0-9_]{1,7}$", key):
            raise ValueError(f"{where}: bad field name {key!r}")
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError(f"{where}: {key} must be text or a number")
        text = value if isinstance(value, str) else f"{value:g}"
        if text.startswith("slot:"):
            if not SLOT_ID_RE.match(text[5:]):
                raise ValueError(f"{where}: {key} names a bad slot id")
        elif not text or len(text) > CARD_LITERAL_MAX:
            raise ValueError(f"{where}: {key} must be 1-{CARD_LITERAL_MAX} characters")
        out[key] = text
    return out


def _dwell(value: Any, where: str) -> int:
    number = as_number(value)
    if number is None or not CARD_DWELL[0] <= number <= CARD_DWELL[1]:
        raise ValueError(f"{where}: dwell_s must be {CARD_DWELL[0]}-{CARD_DWELL[1]}")
    return int(number)


def card_body(
    template: str,
    bind: Any = None,
    *,
    pages: Any = None,
    dwell_s: Any = None,
    icon: str | None = None,
    color: str | None = None,
    enabled: bool | None = None,
    schedule: Any = None,
    rules: Any = None,
) -> dict[str, Any]:
    """Body of PUT /api/v1/cards/<id> WITHOUT `rev` (the caller reads it from
    GET /apps). Mirrors the firmware card: template + bind + pages + dwell + icon +
    color + enabled + schedule + rules. Raises ValueError with a plain message."""
    if template not in CARD_TEMPLATES:
        raise ValueError(f"template must be one of {', '.join(CARD_TEMPLATES)}")
    body: dict[str, Any] = {"template": template}
    if bind is not None:
        body["bind"] = _bind_map(bind, "bind")
    if pages is not None:
        if not isinstance(pages, list) or not pages or len(pages) > CARD_PAGES_MAX:
            raise ValueError(f"pages must be a list of 1-{CARD_PAGES_MAX} pages")
        built = []
        for number, page in enumerate(pages, start=1):
            if not isinstance(page, dict):
                raise ValueError(f"page {number}: must be a map with bind and dwell_s")
            item: dict[str, Any] = {"bind": _bind_map(page.get("bind"), f"page {number}")}
            if page.get("dwell_s") is not None:
                item["dwell_s"] = _dwell(page["dwell_s"], f"page {number}")
            built.append(item)
        body["pages"] = built
    if dwell_s is not None:
        body["dwell_s"] = _dwell(dwell_s, "card")
    if icon:
        body["icon"] = icon
    if color:
        body["color"] = color
    if enabled is not None:
        body["enabled"] = bool(enabled)
    if schedule is not None:
        if (not isinstance(schedule, dict) or not _HHMM_RE.match(str(schedule.get("from", "")))
                or not _HHMM_RE.match(str(schedule.get("to", "")))):
            raise ValueError("schedule needs from and to as HH:MM")
        body["schedule"] = {"from": schedule["from"], "to": schedule["to"]}
    if rules is not None:
        if not isinstance(rules, dict) or set(rules) - _CARD_RULE_KEYS:
            raise ValueError("rules: only only_if_present, alert_above, alert_below, priority")
        built_rules: dict[str, Any] = {}
        if "only_if_present" in rules:
            built_rules["only_if_present"] = bool(rules["only_if_present"])
        for key in ("alert_above", "alert_below"):
            if rules.get(key) is not None:
                number = as_number(rules[key])
                if number is None:
                    raise ValueError(f"rules: {key} must be a number")
                built_rules[key] = number
        if rules.get("priority") is not None:
            if rules["priority"] not in ("normal", "urgent"):
                raise ValueError("rules: priority is normal or urgent")
            built_rules["priority"] = rules["priority"]
        body["rules"] = built_rules
    return body


_CARD_RULE_KEYS = {"only_if_present", "alert_above", "alert_below", "priority"}

# Commands of POST /api/v1/devices/1/command and the argument names each takes
# (firmware schema `commands`; the device validates the values and answers 400
# unknown_field for any other name). `message` has its own service and `clear`
# its own button, but they are allowed here too.
DEVICE_COMMANDS: dict[str, tuple[str, ...]] = {
    "next_app": (), "prev_app": (), "pin": ("app",), "unpin": (),
    "show_app": ("app", "seconds"),
    "message": ("text", "icon", "color", "priority", "duration_s", "repeat"),
    "clear": (), "screen_on": (), "screen_off": (),
    "play_animation": ("effect", "asset", "speed", "density", "seconds"),
    "timer_start": ("app",), "timer_stop": ("app",), "timer_reset": ("app",),
    "stopwatch_start": ("app",), "stopwatch_stop": ("app",), "stopwatch_reset": ("app",),
    "stopwatch_lap": ("app",),
    "counter_inc": ("app",), "counter_dec": ("app",), "counter_set": ("app", "value"),
    "counter_reset": ("app",),
    "score_inc": ("app", "team", "delta"), "score_reset": ("app",),
    "alarm_snooze": ("app",), "alarm_stop": ("app",), "sign_set": ("app", "state"),
}
COUNTER_ACTIONS = ("inc", "dec", "set", "reset")


def command_body(cmd: str, params: Any = None) -> dict[str, Any]:
    """(cmd, params) for device_command(), checked against DEVICE_COMMANDS.
    Raises ValueError for an unknown command or an argument the command does not take."""
    if cmd not in DEVICE_COMMANDS:
        raise ValueError(f"unknown command {cmd!r}")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("params must be a map")
    unknown = set(params) - set(DEVICE_COMMANDS[cmd])
    if unknown:
        raise ValueError(f"{cmd} does not take {sorted(unknown)[0]}")
    return {k: v for k, v in params.items() if v is not None}


def counter_command(action: str, app: str, value: Any = None) -> tuple[str, dict[str, Any]]:
    """display_counter -> (command, params): counter_inc|dec|reset{app}, counter_set{app, value}."""
    if action not in COUNTER_ACTIONS:
        raise ValueError(f"action must be one of {', '.join(COUNTER_ACTIONS)}")
    if not isinstance(app, str) or not CARD_ID_RE.match(app):
        raise ValueError("app must be a counter app id")
    if action == "set":
        number = as_number(value)
        if number is None or not number.is_integer() or not -999999 <= number <= 999999:
            raise ValueError("set needs a whole number from -999999 to 999999")
        return "counter_set", {"app": app, "value": int(number)}
    return f"counter_{action}", {"app": app}


FEED_EXTRA_KEYS = ("template", "trend", "delta", "series", "level", "ttl", "attr", "color")
_ATTR_RE = re.compile(r"^[a-z0-9_]{1,40}$")


def _feed_extra(key: str, value: str) -> str | None:
    """Error text for one `key=value` extra, or None when it is fine."""
    if key == "template":
        return None if value in CARD_TEMPLATES else "unknown template"
    if key == "trend":
        return None if value in ("auto", *PUSH_TRENDS) else "trend is auto, up, down or flat"
    if key == "delta":
        return None if 0 < len(value) <= PUSH_DELTA_MAX else f"delta is auto or up to {PUSH_DELTA_MAX} characters"
    if key in ("series", "level", "attr"):
        return None if _ATTR_RE.match(value) else f"{key} names an attribute (a-z, 0-9, _)"
    if key == "ttl":
        return None if value.isdigit() and PUSH_MIN_TTL_S <= int(value) <= PUSH_MAX_TTL_S else "ttl is seconds, 10 to 604800"
    if key == "color":
        return None if value else "color is empty"
    return "unknown field"


def parse_feed_slots(text: str | None) -> tuple[list[dict[str, str]], list[str]]:
    """Options-flow text -> feed mapping, plus one error string per bad line.

    One slot per line: `slot_id = entity_id | label | unit | icon | key=value ...`
    (label, unit, icon optional and positional; then any of FEED_EXTRA_KEYS as
    key=value: template=<card template> trend=auto|up|down|flat delta=auto|<text>
    series=<attribute> level=<attribute> ttl=<seconds> attr=<attribute> color=<c>).
    Blank lines and lines starting with # are skipped. Returns
    ([{slot, entity_id, label, unit, icon[, extras]}, ...], errors). Lines saved by
    an older version (no extras) read back unchanged.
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
        extras: dict[str, str] = {}
        bad_extra = ""
        positional_cells: list[str] = []
        for index, token in enumerate(parts[1:], start=1):
            if index <= 3 and token.partition("=")[0].strip() not in FEED_EXTRA_KEYS:
                positional_cells.append(token)      # label, unit, icon (a known key=value there is an extra)
                continue
            if not token:
                continue
            key, eq, value = token.partition("=")
            key, value = key.strip(), value.strip()
            problem = "needs key=value" if not eq else (
                "unknown field" if key not in FEED_EXTRA_KEYS else (
                    "repeated" if key in extras else _feed_extra(key, value)))
            if problem:
                bad_extra = f"{key or token}: {problem}"
                break
            extras[key] = value
        if not SLOT_ID_RE.match(slot):
            errors.append(f"line {number}: bad slot id")
        elif not re.match(r"^[a-z_]+\.[a-z0-9_]+$", entity_id):
            errors.append(f"line {number}: bad entity id")
        elif slot in seen:
            errors.append(f"line {number}: slot {slot} repeated")
        elif bad_extra:
            errors.append(f"line {number}: {bad_extra}")
        else:
            seen.add(slot)
            positional = (positional_cells + [""] * 3)[:3]
            feeds.append({
                "slot": slot, "entity_id": entity_id,
                "label": positional[0], "unit": positional[1], "icon": positional[2],
                **extras,
            })
    return feeds, errors


def format_feed_slots(feeds: list[dict[str, str]] | None) -> str:
    """Inverse of parse_feed_slots, for the options form default."""
    lines = []
    for f in feeds or []:
        cells = [f.get("label", ""), f.get("unit", ""), f.get("icon", "")]
        cells += [f"{k}={f[k]}" for k in FEED_EXTRA_KEYS if f.get(k)]
        while cells and not cells[-1]:
            cells.pop()
        lines.append(f"{f['slot']} = {f['entity_id']}" + (" | " + " | ".join(cells) if cells else ""))
    return "\n".join(lines)


def advance_history(
    history: tuple[float | None, float | None] | None, number: float | None
) -> tuple[float | None, float | None]:
    """(previous, current) numbers of a slot. A repeated value (the periodic refresh)
    keeps what the last real change was, so trend and delta do not flip to flat."""
    previous, current = history or (None, None)
    if number is None or number == current:
        return previous, current
    return current, number


def feed_push_kwargs(
    feed: dict[str, Any],
    attributes: dict[str, Any],
    history: tuple[float | None, float | None],
) -> dict[str, Any]:
    """The optional push_body() arguments a feed line asks for: trend, delta, series,
    level, ttl, color. `auto` compares the current number with the previous different one."""
    previous, current = history
    out: dict[str, Any] = {}
    trend = feed.get("trend")
    if trend == "auto":
        if previous is not None and current is not None:
            out["trend"] = "up" if current > previous else "down" if current < previous else "flat"
    elif trend:
        out["trend"] = trend
    delta = feed.get("delta")
    if delta == "auto":
        if previous is not None and current is not None:
            diff = round(current - previous, 2)
            text = f"{diff:+g}"
            if len(text) <= PUSH_DELTA_MAX:
                out["delta"] = text
    elif delta:
        out["delta"] = delta
    if feed.get("series"):
        out["series"] = attributes.get(feed["series"])
    if feed.get("level"):
        out["level"] = attributes.get(feed["level"])
    if feed.get("ttl"):
        out["ttl"] = int(feed["ttl"])
    if feed.get("color"):
        out["color"] = feed["color"]
    return out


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


# ---- v3 state (firmware lap F1): timers[], counters[], scores[], pinned, faults ------------

TIMER_STATES = ("idle", "running", "paused", "done")
# state.fault codes that come from the data providers or device apps (firmware lap D1a/D2).
PROVIDER_FAULTS = ("data_key", "data_quota", "data_parse", "device_data")
TOUCH_MODELS = ("apps", "classic")
_APP_ID_RE = re.compile(r"^[a-z0-9_-]{1,15}$")


def _app_rows(dev: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    raw = display_state(dev).get(key)
    if not isinstance(raw, list):
        return []
    rows, seen = [], set()
    for item in raw:
        app = item.get("app") if isinstance(item, dict) else None
        if isinstance(app, str) and _APP_ID_RE.match(app) and app not in seen:
            seen.add(app)
            rows.append(item)
    return rows


def timer_rows(dev: dict[str, Any] | None) -> list[dict[str, Any]]:
    """state.timers[] -> [{app, state, remaining_s, duration_s, done_seq}], bad rows skipped."""
    return [
        {
            "app": r["app"],
            "state": r.get("state") if r.get("state") in TIMER_STATES else None,
            "remaining_s": as_number(r.get("remaining_s")),
            "duration_s": as_number(r.get("duration_s")),
            "done_seq": r.get("done_seq") if isinstance(r.get("done_seq"), int) else None,
        }
        for r in _app_rows(dev, "timers")
    ]


def counter_rows(dev: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [{"app": r["app"], "value": as_number(r.get("value"))} for r in _app_rows(dev, "counters")]


def score_rows(dev: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [
        {"app": r["app"], "a": as_number(r.get("a")), "b": as_number(r.get("b"))}
        for r in _app_rows(dev, "scores")
    ]


def pinned_app(dev: dict[str, Any] | None) -> str | None:
    value = display_state(dev).get("pinned")
    return value if isinstance(value, str) and value else None


def fault_codes(dev: dict[str, Any] | None) -> list[str]:
    raw = display_state(dev).get("fault")
    return [f for f in raw if isinstance(f, str)] if isinstance(raw, list) else []


def push_seen_s(dev: dict[str, Any] | None) -> int | None:
    """state.push_seen_ts = the display's uptime second of the last client push; 0 = none yet -> None."""
    value = display_state(dev).get("push_seen_ts")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def touch_model(dev: dict[str, Any] | None) -> str | None:
    value = lookup(dev, "touch_model")
    return value if value in TOUCH_MODELS else None
