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
