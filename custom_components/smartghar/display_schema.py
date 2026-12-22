"""PixelDisplay app parameters, driven by the device's own `GET /api/v1/schema`.

Pure functions, no Home Assistant imports. The options flow turns `field_specs()` into form
fields and `build_params()` is the gate before anything is sent, so a new app type or a new
parameter in the firmware needs no change here.

Schema shape (firmware `schema/pd_schema.json`, served form from `tools/gen_schema.py`):
`types: [{id, needs?, params: [{k, t, r?, e?, max?, d?, req?, x?, note?, l, h}]}]`
with `t` one of int, bool, enum, str, color, list, map, object. A type this code does not
know is shown as JSON text and only checked to be valid JSON; the device is the final judge
(it answers 400 bad_param).
"""
from __future__ import annotations

import json
import re
from typing import Any

# Error codes -> keys under `options.error` in strings.json.
ERR_NUMBER = "param_not_a_number"
ERR_RANGE = "param_out_of_range"
ERR_ENUM = "param_not_allowed"
ERR_LONG = "param_too_long"
ERR_JSON = "param_bad_json"
ERR_MISSING = "param_required"
ERR_COLOR = "param_bad_color"
ERR_LIST = "param_too_many"

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def types_by_id(schema: Any) -> dict[str, dict[str, Any]]:
    """Map type id -> schema entry. A malformed schema gives {} (no fields, no crash)."""
    out: dict[str, dict[str, Any]] = {}
    types = schema.get("types") if isinstance(schema, dict) else None
    for t in types if isinstance(types, list) else []:
        if isinstance(t, dict) and isinstance(t.get("id"), str):
            out[t["id"]] = t
    return out


def field_specs(type_entry: Any) -> list[dict[str, Any]]:
    """The editable parameters of one type, in schema order, with unknown parts defaulted."""
    specs: list[dict[str, Any]] = []
    params = type_entry.get("params") if isinstance(type_entry, dict) else None
    for p in params if isinstance(params, list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("k"), str):
            continue
        kind = p.get("t") if isinstance(p.get("t"), str) else "json"
        rng = p.get("r")
        enum = p.get("e")
        specs.append({
            "key": p["k"],
            "kind": kind,
            "min": rng[0] if isinstance(rng, list) and len(rng) == 2 else None,
            "max": rng[1] if isinstance(rng, list) and len(rng) == 2 else None,
            "options": [str(x) for x in enum] if isinstance(enum, list) else None,
            "max_len": p.get("max") if isinstance(p.get("max"), int) else None,
            "default": p.get("d"),
            "required": bool(p.get("req")),
            "example": p.get("x"),
            "note": p.get("note") if isinstance(p.get("note"), str) else "",
            "label_key": p.get("l") if isinstance(p.get("l"), str) else "",
            "help_key": p.get("h") if isinstance(p.get("h"), str) else "",
        })
    return specs


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def to_form_value(spec: dict[str, Any], value: Any) -> Any:
    """A stored value as the form shows it (lists and objects become text)."""
    kind = spec["kind"]
    if value is None:
        value = spec["default"]
    if kind == "bool":
        return bool(value) if value is not None else False
    if kind == "int":
        return value if _is_int(value) else None
    if kind in ("enum", "str", "color"):
        return "" if value is None else str(value)
    if kind == "list":
        if value is None:
            return ""
        if isinstance(value, list) and all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in value):
            return ", ".join(str(x) for x in value)
    if value is None:
        return ""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True)


def _parse_json(text: str) -> tuple[Any, str | None]:
    try:
        return json.loads(text), None
    except ValueError:
        return None, ERR_JSON


def parse_value(spec: dict[str, Any], raw: Any) -> tuple[Any, str | None]:
    """One form value -> (value to send, error code). `None` value with no error means
    'leave this key out' (an empty optional field)."""
    kind = spec["kind"]
    empty = raw is None or (isinstance(raw, str) and raw.strip() == "")
    if empty and kind != "bool":
        return (None, ERR_MISSING) if spec["required"] else (None, None)
    if kind == "bool":
        return bool(raw), None
    if kind == "int":
        if isinstance(raw, bool):
            return None, ERR_NUMBER
        if isinstance(raw, float) and raw.is_integer():
            raw = int(raw)
        if isinstance(raw, str):
            try:
                raw = int(raw.strip())
            except ValueError:
                return None, ERR_NUMBER
        if not _is_int(raw):
            return None, ERR_NUMBER
        if (spec["min"] is not None and raw < spec["min"]) or (
            spec["max"] is not None and raw > spec["max"]
        ):
            return None, ERR_RANGE
        return raw, None
    if kind == "enum":
        text = str(raw)
        if spec["options"] is not None and text not in spec["options"]:
            return None, ERR_ENUM
        return text, None
    if kind == "color":
        text = str(raw).strip()
        # a theme role name (bg fg accent ...) or #rrggbb; the device checks the role list
        if text.startswith("#") and not _HEX_COLOR.match(text):
            return None, ERR_COLOR
        return text, None
    if kind == "str":
        text = str(raw)
        if spec["max_len"] is not None and len(text.encode("utf-8")) > spec["max_len"]:
            return None, ERR_LONG
        return text, None
    if kind == "list":
        text = str(raw).strip()
        if text.startswith("["):
            value, err = _parse_json(text)
            if err or not isinstance(value, list):
                return None, ERR_JSON
        else:
            value = [part.strip() for part in text.split(",") if part.strip()]
        if spec["max_len"] is not None and len(value) > spec["max_len"]:
            return None, ERR_LIST
        return value, None
    # map, object and any type this code does not know: JSON text, parseable, nothing more.
    value, err = _parse_json(str(raw))
    if err:
        return None, err
    if kind == "map" and not isinstance(value, dict):
        return None, ERR_JSON
    if kind == "object" and not isinstance(value, dict):
        return None, ERR_JSON
    return value, None


def build_params(
    type_entry: Any, raw: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate a whole form. Returns (params to send, {field: error code}). A key in `raw`
    that the schema does not list is ignored (never forwarded)."""
    params: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for spec in field_specs(type_entry):
        key = spec["key"]
        if key not in raw and spec["kind"] != "bool" and not spec["required"]:
            continue
        value, err = parse_value(spec, raw.get(key))
        if err:
            errors[key] = err
        elif value is not None or spec["kind"] == "bool":
            params[key] = value
    return params, errors


def help_text(type_entry: Any) -> str:
    """One line per parameter for the form description: name, range or options, default, note.
    Text comes from the device (English); an empty string when the type has no parameters."""
    lines: list[str] = []
    for s in field_specs(type_entry):
        bits: list[str] = []
        if s["min"] is not None and s["max"] is not None:
            bits.append(f"{s['min']} to {s['max']}")
        if s["options"] is not None and len(s["options"]) <= 12:
            bits.append(" / ".join(s["options"]))
        if s["max_len"] is not None and s["kind"] in ("str", "list", "map"):
            bits.append(f"max {s['max_len']}")
        if s["default"] not in (None, ""):
            bits.append(f"default {s['default']}")
        if s["required"]:
            bits.append("required")
        line = f"{s['key']} ({', '.join(bits)})" if bits else s["key"]
        lines.append(f"{line}: {s['note']}" if s["note"] else line)
    return "\n".join(lines)


def app_choices(apps: Any, known: dict[str, dict[str, Any]]) -> dict[str, str]:
    """{app id: 'id (type)'} for the apps that have at least one editable parameter."""
    out: dict[str, str] = {}
    lst = apps.get("apps") if isinstance(apps, dict) else None
    for a in lst if isinstance(lst, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get("id"), str):
            continue
        t = a.get("type")
        if isinstance(t, str) and t != "card" and field_specs(known.get(t)):          # a card's body goes through /cards, not PUT /apps/<id> (the firmware refuses params for it)
            out[a["id"]] = f"{a['id']} ({t})"
    return out
