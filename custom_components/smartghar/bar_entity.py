"""Shared base for the PlaySync bar entities (mirror of display_entity.py).

Every bar entity reads one bar device's `state` (falling back to `config`), writes
through the flat PUT /api/v1/devices/<id>, lives on the bar's device card (the hub
card: standalone topology) and exists only while /api/v1/info lists its capability.
It reads unavailable while the bar is unreachable. UNVERIFIED ON HARDWARE.
"""
from __future__ import annotations

from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SmartGharApiError
from .bar_logic import bar_state, capabilities, lookup, playsync_model
from .confirm import async_confirmed, field_keys
from .const import DEVICE_KIND_BAR
from .coordinator import SmartGharCoordinator
from .device_info import subdevice_device_info


def bar_ids_with(
    coordinator: SmartGharCoordinator,
    cap: str | None,
    state_key: str | None = None,
) -> list[int]:
    """Bar device ids when the hub lists `cap` (None = no capability needed) and, if
    given, the device's `state` carries `state_key`. Not a bar -> []."""
    if cap is not None and cap not in capabilities(coordinator.info):
        return []
    return [
        dev["id"]
        for dev in coordinator.devices
        if dev.get("kind") == DEVICE_KIND_BAR
        and "id" in dev
        and (state_key is None or state_key in bar_state(dev))
    ]


async def send_bar_write(
    coordinator: SmartGharCoordinator, device_id: int, fields: dict[str, Any]
) -> None:
    """PUT flat fields to the bar; a refused key or a transport error is a HomeAssistantError."""
    async def send(confirm_id: str | None) -> dict[str, Any]:
        return await coordinator.client.update_device(device_id, fields, confirm_id)

    try:
        resp = await async_confirmed(coordinator, send)
    except SmartGharApiError as err:
        raise HomeAssistantError(
            f"The bar did not accept {field_keys(fields)}: {err}"
        ) from err
    if isinstance(resp, dict) and resp.get("rejected"):
        raise HomeAssistantError(
            f"The bar rejected {', '.join(map(str, resp['rejected']))}"
        )
    await coordinator.async_request_refresh()


async def send_bar_command(
    coordinator: SmartGharCoordinator,
    device_id: int,
    cmd: str,
    params: dict[str, Any] | None = None,
) -> None:
    """POST a command; `{"ok": false, "msg"}` from the bar is a HomeAssistantError."""
    try:
        resp = await coordinator.client.device_command(device_id, cmd, params)
    except SmartGharApiError as err:
        raise HomeAssistantError(f"The bar did not accept {cmd}: {err}") from err
    if isinstance(resp, dict) and resp.get("ok") is False:
        msg = resp.get("msg") or "refused"
        raise HomeAssistantError(f"The bar refused {cmd}: {msg}")
    await coordinator.async_request_refresh()


class SmartGharBarEntity(CoordinatorEntity[SmartGharCoordinator]):
    """One entity on one PlaySync bar. Subclass sets `_key` and `_capability`."""

    _attr_has_entity_name = True
    _key: str = ""                    # unique_id suffix
    _capability: str | None = None    # None = always (the device exists)

    def __init__(self, coordinator: SmartGharCoordinator, device_id: int) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = (
            f"smartghar_{coordinator.hub_id}_bar_{device_id}_{self._key}"
        )

    @property
    def _dev(self) -> dict[str, Any] | None:
        return self.coordinator.device_by_id(self._device_id)

    def _value(self, key: str) -> Any:
        return lookup(self._dev, key)

    @property
    def device_info(self) -> DeviceInfo:
        dev = self._dev or {"kind": DEVICE_KIND_BAR, "id": self._device_id}
        return subdevice_device_info(
            self.coordinator, dev,
            sub_model=playsync_model(self.coordinator.info),
            fallback_name=f"PlaySync {self._device_id}",
        )

    @property
    def available(self) -> bool:
        if not super().available or self._dev is None:
            return False
        return self._capability is None or self._capability in capabilities(
            self.coordinator.info
        )

    async def _put(self, fields: dict[str, Any]) -> None:
        await send_bar_write(self.coordinator, self._device_id, fields)

    async def _command(self, cmd: str, params: dict[str, Any] | None = None) -> None:
        await send_bar_command(self.coordinator, self._device_id, cmd, params)
