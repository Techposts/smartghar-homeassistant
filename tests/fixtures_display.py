"""PixelDisplay fixtures, shaped from DISPLAY_API_SPEC.md draft 2.

NOT a capture from real firmware (none exists yet): unverified on hardware.
"""
from __future__ import annotations

import copy
from typing import Any

from .fixtures import HUB_ID

DISPLAY_CAPS = [
    "display", "display_apps", "display_message", "touch", "dial",
    "temperature", "humidity", "illuminance", "presence",
]

DISPLAY_INFO: dict[str, Any] = {
    "schema_version": "1.3",
    "manufacturer": "SmartGhar",
    "product": "pixeldisplay",
    "model": "PixelDisplay",
    "fw_version": "0.1.0",
    "hub_id": HUB_ID,
    "hub_name": "PixelDisplay Hall",
    "topology": "standalone",
    "uptime_s": 120,
    "wifi_rssi": -50,
    "ota": {"current": "0.1.0", "available": False, "latest": "", "channel": "stable"},
    "stream": {"ws_path": "/api/v1/stream"},
    "capabilities": list(DISPLAY_CAPS),
}

_DEVICES: dict[str, Any] = {
    "devices": [
        {
            "id": 1,
            "kind": "display",
            "name": "PixelDisplay Hall",
            "state": {
                "power": "on",
                "app": "clock",
                "app_idx": 0,
                "apps": ["clock", "weather", "ha_entity"],
                "brightness_mode": "auto",
                "brightness": 40,
                "message": None,
                "occupied": True,
                "presence_nearest_cm": 180,
                "temperature_c": 24.6,
                "humidity_pct": 51.0,
                "illuminance_lx": 120,
                "last_input": {"seq": 3, "src": "touch_left", "action": "tap", "ts": 1},
                "status_icon": "none",
                "fault": [],
                "time_valid": True,
            },
            "config": {
                "rotate": True, "dwell_s": 10, "theme": "warm",
                "themes": ["warm", "mono-white"], "sleep_after_min": 5,
                "temp_offset_c": -1.5, "touch_actions": True,
            },
        }
    ]
}


def display_devices(state: dict[str, Any] | None = None, config: dict[str, Any] | None = None):
    devices = copy.deepcopy(_DEVICES)
    devices["devices"][0]["state"].update(state or {})
    devices["devices"][0]["config"].update(config or {})
    return devices


# ---- lap F1 (v3 firmware) fixtures -------------------------------------------------
# EVENTS_RING_JSON is the REAL output of the firmware's events ring: it is asserted
# byte for byte in firmware_hub75/test_host/test_events.c (host test, not a device).
EVENTS_RING_JSON = [
    {"seq": 1, "type": "timer_done", "app": "tmr", "ts": 10},
    {"seq": 2, "type": "reset_press", "app": "", "ts": 11},
]
# HAND-MADE from the cJSON code in components/pd_api/pd_api.c state_json (never run
# on a device): the v3 state keys the lap F1 entities read.
V3_STATE: dict[str, Any] = {
    "pinned": None,
    "slots_used": 2,
    "push_seen_ts": 340,
    "timers": [
        {"app": "tmr", "state": "running", "remaining_s": 540, "duration_s": 900, "done_seq": 2},
        {"app": "tea", "state": "idle", "remaining_s": 180, "duration_s": 180, "done_seq": 0},
    ],
    "counters": [{"app": "visitors", "value": 7}],
    "scores": [{"app": "score", "a": 3, "b": 2}],
    "events": EVENTS_RING_JSON,
}
V3_CONFIG: dict[str, Any] = {"touch_model": "apps", "theme": "smartghar"}


def display_devices_v3(state: dict[str, Any] | None = None, config: dict[str, Any] | None = None):
    return display_devices({**V3_STATE, **(state or {})}, {**V3_CONFIG, **(config or {})})
