"""PlaySync bar services: bar_alert, bar_zone, bar_timer.

Each takes any entity of the bar as its target, needs the bar's matching capability and
a reachable bar, and answers a refusal with a HomeAssistantError that says why.
UNVERIFIED ON HARDWARE.
"""
from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .bar_entity import send_bar_command
from .bar_logic import (
    ALERT_REPEAT_MAX,
    CAP_ALERT,
    CAP_TIMER,
    CAP_ZONE,
    TIMER_MAX_S,
    ZONES,
    alert_command,
    capabilities,
    timer_command,
    zone_command,
)
from .const import DEVICE_KIND_BAR, DOMAIN
from .coordinator import SmartGharCoordinator

BAR_SERVICES = ("bar_alert", "bar_zone", "bar_timer")

_TARGET = {vol.Required("entity_id"): cv.entity_id}


def _color(value):
    """#rrggbb or [r, g, b]; validated again, with a clear message, by bar_logic."""
    if isinstance(value, (str, list, tuple)):
        return value
    raise vol.Invalid("colour must be #rrggbb or [r, g, b]")


ALERT_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Optional("pattern"): cv.string,
    vol.Optional("color"): _color,
    vol.Optional("repeat"): vol.All(vol.Coerce(int), vol.Range(min=1, max=ALERT_REPEAT_MAX)),
    vol.Optional("sound"): cv.boolean,
    vol.Optional("urgent"): cv.boolean,
})
ZONE_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Required("zone"): vol.All(vol.Coerce(int), vol.In(ZONES)),
    vol.Required("value"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
    vol.Optional("color"): _color,
})
TIMER_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Required("seconds"): vol.All(vol.Coerce(int), vol.Range(min=0, max=TIMER_MAX_S)),
})


def _target(hass: HomeAssistant, entity_id: str, cap: str) -> tuple[SmartGharCoordinator, int]:
    """entity_id -> (coordinator, bar device id); refuses a non-bar, an offline bar and a
    bar that does not list `cap`."""
    entry = er.async_get(hass).async_get(entity_id)
    coordinator = (
        hass.data.get(DOMAIN, {}).get(entry.config_entry_id) if entry is not None else None
    )
    if not isinstance(coordinator, SmartGharCoordinator):
        raise HomeAssistantError(f"{entity_id} does not belong to a SmartGhar PlaySync bar")
    device_id = next(
        (d["id"] for d in coordinator.devices if d.get("kind") == DEVICE_KIND_BAR and "id" in d),
        None,
    )
    if device_id is None:
        raise HomeAssistantError(f"{entity_id} does not belong to a SmartGhar PlaySync bar")
    if not coordinator.last_update_success:
        raise HomeAssistantError("The PlaySync bar is not reachable right now")
    if cap not in capabilities(coordinator.info):
        raise HomeAssistantError(
            f"This PlaySync does not support {cap.removeprefix('bar_')} (its firmware does not list {cap})"
        )
    return coordinator, device_id


async def async_register_bar_services(hass: HomeAssistant) -> None:
    """Register bar_alert, bar_zone and bar_timer. Idempotent."""
    if hass.services.has_service(DOMAIN, "bar_alert"):
        return

    async def _alert(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"], CAP_ALERT)
        try:
            params = alert_command(
                call.data.get("pattern"), call.data.get("color"), call.data.get("repeat"),
                call.data.get("sound"), call.data.get("urgent"),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await send_bar_command(coordinator, device_id, "alert", params)

    async def _zone(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"], CAP_ZONE)
        try:
            params = zone_command(call.data["zone"], call.data["value"], call.data.get("color"))
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await send_bar_command(coordinator, device_id, "zone", params)

    async def _timer(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"], CAP_TIMER)
        try:
            params = timer_command(call.data["seconds"])
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await send_bar_command(coordinator, device_id, "timer", params)

    hass.services.async_register(DOMAIN, "bar_alert", _alert, schema=ALERT_SCHEMA)
    hass.services.async_register(DOMAIN, "bar_zone", _zone, schema=ZONE_SCHEMA)
    hass.services.async_register(DOMAIN, "bar_timer", _timer, schema=TIMER_SCHEMA)
