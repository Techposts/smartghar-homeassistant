"""Options flow app parameters, generated from the device schema (lap F2).

FIXTURE: `fixture_schema_served.json` is the REAL served schema, written by the firmware's own
`tools/gen_schema.py build()` from `schema/pd_schema.json` (the same bytes the C constant holds),
not captured from a running unit. The GET /apps replies and the PUT acks are HAND-MADE from the
firmware's route code. Nothing here ran on a device or on a real Home Assistant.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from homeassistant.data_entry_flow import InvalidData

from custom_components.smartghar.display_schema import (
    app_choices,
    build_params,
    field_specs,
    help_text,
    parse_value,
    to_form_value,
    types_by_id,
)
from tests.conftest import BASE, calls
from tests.fixtures_display import DISPLAY_INFO, display_devices_v3

SCHEMA = json.loads((Path(__file__).parent / "fixture_schema_served.json").read_text())
TYPES = types_by_id(SCHEMA)


def test_fixture_is_the_served_schema() -> None:
    assert SCHEMA["schema"] == "1.1" and len(TYPES) == 29
    assert "counter" in TYPES and TYPES["counter"]["params"][0]["l"] == "app.counter.min"


def test_every_default_in_the_real_schema_passes_our_validator() -> None:
    """The same promise tools/check_schema.py makes on the firmware side, checked from ours."""
    for tid, t in TYPES.items():
        for spec in field_specs(t):
            if spec["default"] is None:
                continue
            value, err = parse_value(spec, to_form_value(spec, None))
            assert err is None, (tid, spec["key"], spec["default"], err)


def test_counter_form_and_validation() -> None:
    t = TYPES["counter"]
    assert [s["key"] for s in field_specs(t)] == ["min", "max", "step", "midnight_reset"]
    params, errors = build_params(t, {"min": 0, "max": 100.0, "step": "5", "midnight_reset": True})
    assert errors == {} and params == {"min": 0, "max": 100, "step": 5, "midnight_reset": True}
    _, errors = build_params(t, {"min": 0, "max": 100, "step": 1001})
    assert errors == {"step": "param_out_of_range"}
    _, errors = build_params(t, {"min": -1000000, "step": 0})
    assert errors == {"min": "param_out_of_range", "step": "param_out_of_range"}
    _, errors = build_params(t, {"step": "abc"})
    assert errors == {"step": "param_not_a_number"}
    _, errors = build_params(t, {"step": True})
    assert errors == {"step": "param_not_a_number"}
    assert build_params(t, {"step": 2.5})[1] == {"step": "param_not_a_number"}


def test_enum_str_list_and_json_params() -> None:
    _, e = build_params(TYPES["progress"], {"span": "decade"})
    assert e == {"span": "param_not_allowed"}
    assert build_params(TYPES["progress"], {"span": "week"}) == ({"span": "week"}, {})
    # text is limited in BYTES (the firmware counts bytes): 24 for a reminder
    assert build_params(TYPES["remind_every"], {"text": "A" * 24})[1] == {}
    assert build_params(TYPES["remind_every"], {"text": "A" * 25})[1] == {"text": "param_too_long"}
    assert build_params(TYPES["remind_every"], {"text": "\u20b9" * 9})[1] == {"text": "param_too_long"}  # 27 bytes
    # a required list: empty is refused, commas and JSON are both accepted, too many is refused
    t = TYPES["world_clock"]
    assert build_params(t, {"cities": ""})[1] == {"cities": "param_required"}
    assert build_params(t, {"cities": "NYC, LON"}) == ({"cities": ["NYC", "LON"]}, {})
    assert build_params(t, {"cities": '["NYC","LON"]'}) == ({"cities": ["NYC", "LON"]}, {})
    assert build_params(t, {"cities": "A,B,C,D"})[1] == {"cities": "param_too_many"}
    assert build_params(t, {"cities": "[not json"})[1] == {"cities": "param_bad_json"}
    # an object param (sign.week) is JSON text; a list is not an object
    assert build_params(TYPES["sign"], {"week": '{"mon":["09:00","18:00"]}'})[0] == {
        "week": {"mon": ["09:00", "18:00"]}}
    assert build_params(TYPES["sign"], {"week": "[1]"})[1] == {"week": "param_bad_json"}
    # colour: a role name or #rrggbb
    assert build_params(TYPES["card"], {"template": "gauge", "color": "#12ab9z"})[1] == {
        "color": "param_bad_color"}
    assert build_params(TYPES["card"], {"template": "gauge", "color": "accent"})[1] == {}


def test_keys_the_schema_does_not_list_are_never_forwarded() -> None:
    params, _ = build_params(TYPES["counter"], {"step": 2, "factory_reset": True})
    assert "factory_reset" not in params


def test_unknown_type_unknown_kind_and_broken_schema() -> None:
    assert field_specs(None) == [] and field_specs({}) == [] and help_text(None) == ""
    assert types_by_id(None) == {} and types_by_id({"types": "x"}) == {} and types_by_id({"types": [1, {}]}) == {}
    # a future param kind the code has never seen: JSON text, parsed, otherwise left to the device
    future = {"id": "x", "params": [{"k": "gps", "t": "latlon", "d": [1, 2]}, {"t": "int"}, "junk"]}
    specs = field_specs(future)
    assert [s["key"] for s in specs] == ["gps"] and specs[0]["kind"] == "latlon"
    assert to_form_value(specs[0], None) == "[1,2]"
    assert build_params(future, {"gps": "[3,4]"}) == ({"gps": [3, 4]}, {})
    assert build_params(future, {"gps": "{bad"})[1] == {"gps": "param_bad_json"}
    # a brand-new parameter on an existing type needs no code: it just appears
    schema = copy.deepcopy(SCHEMA)
    next(t for t in schema["types"] if t["id"] == "counter")["params"].append(
        {"k": "wrap", "t": "bool", "d": False, "l": "app.counter.wrap", "h": "app.counter.wrap.help"})
    assert "wrap" in [s["key"] for s in field_specs(types_by_id(schema)["counter"])]


def test_help_text_and_app_choices() -> None:
    h = help_text(TYPES["counter"])
    assert "step (1 to 1000, default 1)" in h and "midnight_reset" in h
    apps = {"rev": 3, "apps": [
        {"id": "clock1", "type": "clock"},                    # no params: not offered
        {"id": "steps", "type": "counter", "params": {"step": 5}},
        {"id": "weird", "type": "from_the_future"},           # unknown type: not offered
        {"id": 7}, "junk"]}
    assert app_choices(apps, TYPES) == {"steps": "steps (counter)"}
    assert app_choices(None, TYPES) == {} and app_choices({"apps": "x"}, TYPES) == {}


APPS = {"rev": 12, "apps": [
    {"id": "clock1", "type": "clock"},
    {"id": "steps", "type": "counter", "params": {"min": 0, "max": 500, "step": 5, "midnight_reset": False}},
    {"id": "water", "type": "remind_every", "params": {"every_min": 45, "text": "DRINK"}},
]}


async def _open_flow(hass, setup_auvra, aioclient_mock, apps=APPS, put=None):
    entry = await setup_auvra(DISPLAY_INFO, display_devices_v3())
    aioclient_mock.get(f"{BASE}/api/v1/schema", json=SCHEMA)
    aioclient_mock.get(f"{BASE}/api/v1/apps", json=apps)
    status, body = put or (200, {"ok": True, "rev": 13})
    aioclient_mock.put(f"{BASE}/api/v1/apps/steps", status=status, json=body)
    return entry, await hass.config_entries.options.async_init(entry.entry_id)


async def test_options_flow_edits_app_params_from_the_schema(hass, setup_auvra, aioclient_mock) -> None:
    entry, result = await _open_flow(hass, setup_auvra, aioclient_mock)
    assert "edit_app" in repr(result["data_schema"].schema)
    page = await hass.config_entries.options.async_configure(
        result["flow_id"], {"voice_ready": True, "display_feeds": "", "edit_app": "steps"})
    assert page["type"] == "form" and page["step_id"] == "app_params"
    assert set(page["data_schema"].schema) == {"min", "max", "step", "midnight_reset"}
    assert page["description_placeholders"]["app"] == "steps"
    assert "step (1 to 1000, default 1)" in page["description_placeholders"]["help"]
    # out of range: the form's own number box (built from the schema range) refuses it first
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {"min": 0, "max": 500, "step": 5000, "midnight_reset": False})
    assert calls(aioclient_mock, "PUT", "/api/v1/apps/steps") == []
    done = await hass.config_entries.options.async_configure(
        result["flow_id"], {"min": 0, "max": 900, "step": 10, "midnight_reset": True})
    assert done["type"] == "create_entry"
    await hass.async_block_till_done()
    assert "edit_app" not in done["data"]
    assert calls(aioclient_mock, "PUT", "/api/v1/apps/steps") == [
        {"rev": 12, "params": {"min": 0, "max": 900, "step": 10, "midnight_reset": True}}]


async def test_options_flow_text_too_long_is_caught_by_our_validator(hass, setup_auvra, aioclient_mock) -> None:
    entry, result = await _open_flow(hass, setup_auvra, aioclient_mock)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"voice_ready": True, "display_feeds": "", "edit_app": "water"})
    bad = await hass.config_entries.options.async_configure(
        result["flow_id"], {"every_min": 30, "text": "X" * 40, "icon": "", "always": False})
    assert bad["type"] == "form" and bad["errors"] == {"text": "param_too_long"}
    assert calls(aioclient_mock, "PUT", "/api/v1/apps/water") == []


async def test_options_flow_app_save_retries_stale_rev_once_then_errors(
    hass, setup_auvra, aioclient_mock
) -> None:
    entry, result = await _open_flow(
        hass, setup_auvra, aioclient_mock, put=(409, {"error": "stale_rev", "rev": 20}))
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"voice_ready": True, "display_feeds": "", "edit_app": "steps"})
    out = await hass.config_entries.options.async_configure(
        result["flow_id"], {"min": 0, "max": 900, "step": 10, "midnight_reset": True})
    assert out["type"] == "form" and out["errors"] == {"base": "app_save_failed"}
    assert len(calls(aioclient_mock, "PUT", "/api/v1/apps/steps")) == 2


async def test_options_flow_device_refusal_is_shown(hass, setup_auvra, aioclient_mock) -> None:
    entry, result = await _open_flow(
        hass, setup_auvra, aioclient_mock, put=(400, {"error": "bad_param"}))
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"voice_ready": True, "display_feeds": "", "edit_app": "steps"})
    out = await hass.config_entries.options.async_configure(
        result["flow_id"], {"min": 0, "max": 900, "step": 10, "midnight_reset": True})
    assert out["type"] == "form" and out["errors"] == {"base": "app_rejected"}


async def test_options_flow_without_schema_route_has_no_app_field(
    hass, setup_auvra, aioclient_mock
) -> None:
    entry = await setup_auvra(DISPLAY_INFO, display_devices_v3())
    aioclient_mock.get(f"{BASE}/api/v1/schema", status=404, json={"error": "not_found"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "edit_app" not in repr(result["data_schema"].schema)
    assert "display_feeds" in repr(result["data_schema"].schema)


@pytest.mark.parametrize("apps", [{"rev": 1, "apps": [{"id": "x", "type": "from_the_future"}]}, {"apps": []}])
async def test_options_flow_unknown_types_offer_nothing(hass, setup_auvra, aioclient_mock, apps) -> None:
    entry, result = await _open_flow(hass, setup_auvra, aioclient_mock, apps)
    assert "edit_app" not in repr(result["data_schema"].schema)
