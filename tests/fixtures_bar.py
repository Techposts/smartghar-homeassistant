"""PlaySync bar fixtures, built from the contract in docs/protocol/v1.md ("bar" section).

NOT a capture from real firmware (none exists yet): unverified on hardware.
"""
from __future__ import annotations

import copy
from typing import Any

from .fixtures import HUB_ID

BAR_CAPS = [
    "bar", "bar_level", "bar_buzzer", "bar_game", "bar_alert", "bar_zone", "bar_timer",
]

BAR_INFO: dict[str, Any] = {
    "schema_version": "1.3",
    "manufacturer": "SmartGhar",
    "product": "playsync",
    "model": "PlaySync Arcade",
    "fw_version": "0.1.0",
    "hub_id": HUB_ID,
    "hub_name": "PlaySync Hall",
    "topology": "standalone",
    "uptime_s": 120,
    "wifi_rssi": -50,
    "ota": {"current": "0.1.0", "available": False, "latest": "", "channel": "stable"},
    "stream": {"ws_path": "/api/v1/stream"},
    "capabilities": list(BAR_CAPS),
}

_DEVICES: dict[str, Any] = {
    "devices": [
        {
            "id": 1,
            "kind": "bar",
            "name": "PlaySync Hall",
            "state": {
                "mode": "light",
                "on": True,
                "brightness": 50,
                "color": [255, 128, 0],
                "effect": "Comet",
                "level": 64,
                "game": None,
                "players": 0,
                "buzzer": "low",
                "events": [],
            },
            "config": {},
        }
    ]
}

GAME_EVENTS = [
    {"seq": 1, "type": "game_started", "game": "cricket", "ts": 10},
    {"seq": 2, "type": "six", "game": "cricket", "ts": 20},
]


def bar_devices(state: dict[str, Any] | None = None, config: dict[str, Any] | None = None):
    devices = copy.deepcopy(_DEVICES)
    devices["devices"][0]["state"].update(state or {})
    devices["devices"][0]["config"].update(config or {})
    return devices


def bar_info(caps=None, **extra: Any) -> dict[str, Any]:
    info = copy.deepcopy(BAR_INFO)
    if caps is not None:
        info["capabilities"] = list(caps)
    info.update(extra)
    return info
