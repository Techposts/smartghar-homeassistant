"""Shared base for the PixelDisplay entities (mirror of speaker_entity.py).

Every display entity reads one display device's `state` (falling back to
`config`), writes through the flat PUT /api/v1/devices/<id>, lives on the
display's device card (the hub card: standalone topology) and exists only while
/api/v1/info lists its capability. UNVERIFIED ON HARDWARE.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SmartGharApiError
from .confirm import async_confirmed, field_keys
from .const import DEVICE_KIND_DISPLAY, MODEL_DISPLAY
from .coordinator import SmartGharCoordinator
from .device_info import subdevice_device_info
from .display_logic import CAP_DISPLAY, capabilities, display_config, display_state, lookup


def display_ids_with(
    coordinator: SmartGharCoordinator,
    cap: str | None,
    state_key: str | None = None,
    config_key: str | None = None,
) -> list[int]:
    """Display device ids when the hub lists `cap` (None = no capability needed)
    and, if given, the device's `state` carries `state_key` / `config` carries
    `config_key`. Not a display product -> []."""
    if cap is not None and cap not in capabilities(coordinator.info):
        return []
    return [
        dev["id"]
        for dev in coordinator.devices
        if dev.get("kind") == DEVICE_KIND_DISPLAY
        and "id" in dev
        and (state_key is None or state_key in display_state(dev))
        and (config_key is None or config_key in display_config(dev))
    ]


def async_add_display_apps(
    entry: ConfigEntry,
    coordinator: SmartGharCoordinator,
    async_add_entities: AddEntitiesCallback,
    rows: Callable[[dict[str, Any] | None], list[dict[str, Any]]],
    factory: Callable[[SmartGharCoordinator, int, str], Any],
) -> None:
    """One entity per app id the display reports in a state list (timers, counters,
    scores): the ones there now plus any that appear later (the owner adds an app).
    An entity stays registered if the app goes; it reads unavailable then."""
    known: set[tuple[int, str]] = set()

    def _sync() -> None:
        fresh = []
        for device_id in display_ids_with(coordinator, CAP_DISPLAY):
            for row in rows(coordinator.device_by_id(device_id)):
                key = (device_id, row["app"])
                if key not in known:
                    known.add(key)
                    fresh.append(factory(coordinator, device_id, row["app"]))
        if fresh:
            async_add_entities(fresh)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class SmartGharDisplayEntity(CoordinatorEntity[SmartGharCoordinator]):
    """One entity on one PixelDisplay. Subclass sets `_key` and `_capability`."""

    _attr_has_entity_name = True
    _key: str = ""                    # unique_id suffix
    _capability: str | None = None    # None = always (the device exists)

    def __init__(self, coordinator: SmartGharCoordinator, device_id: int) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = (
            f"smartghar_{coordinator.hub_id}_display_{device_id}_{self._key}"
        )

    @property
    def _dev(self) -> dict[str, Any] | None:
        return self.coordinator.device_by_id(self._device_id)

    def _value(self, key: str) -> Any:
        return lookup(self._dev, key)

    @property
    def _state(self) -> dict[str, Any]:
        return display_state(self._dev)

    @property
    def device_info(self) -> DeviceInfo:
        dev = self._dev or {"kind": DEVICE_KIND_DISPLAY, "id": self._device_id}
        return subdevice_device_info(
            self.coordinator, dev,
            sub_model=MODEL_DISPLAY,
            fallback_name=f"Display {self._device_id}",
        )

    @property
    def available(self) -> bool:
        if not super().available or self._dev is None:
            return False
        return self._capability is None or self._capability in capabilities(
            self.coordinator.info
        )

    async def _put(self, fields: dict[str, Any]) -> None:
        async def send(confirm_id: str | None) -> dict[str, Any]:
            return await self.coordinator.client.update_device(
                self._device_id, fields, confirm_id
            )

        try:
            resp = await async_confirmed(self.coordinator, send)
        except SmartGharApiError as err:
            raise HomeAssistantError(
                f"The display did not accept {field_keys(fields)}: {err}"
            ) from err
        if isinstance(resp, dict) and resp.get("rejected"):
            raise HomeAssistantError(
                f"The display rejected {', '.join(map(str, resp['rejected']))}"
            )
        await self.coordinator.async_request_refresh()

    async def _command(self, cmd: str, params: dict[str, Any] | None = None) -> None:
        try:
            await self.coordinator.client.device_command(self._device_id, cmd, params)
        except SmartGharApiError as err:
            raise HomeAssistantError(f"The display did not accept {cmd}: {err}") from err
        await self.coordinator.async_request_refresh()
