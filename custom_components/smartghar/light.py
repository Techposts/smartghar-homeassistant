"""Light platform: the PlaySync bar as one light (on/off, brightness, RGB colour, effects).

Created only for a bar whose /api/v1/info lists capability `bar`. UNVERIFIED ON HARDWARE.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .bar_entity import SmartGharBarEntity, bar_ids_with
from .bar_logic import (
    CAP_BAR,
    brightness_pct,
    current_effect,
    effect_list,
    is_on,
    light_fields,
    pct_to_ha,
    rgb_of,
)
from .const import DOMAIN
from .coordinator import SmartGharCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SmartGharCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        SmartGharBarLight(coordinator, device_id)
        for device_id in bar_ids_with(coordinator, CAP_BAR)
    )


class SmartGharBarLight(SmartGharBarEntity, LightEntity):
    """The bar's own light. Turning it on makes it lit; the mode select says what it shows."""

    _key = "light"
    _capability = CAP_BAR
    _attr_name = None            # the light is the device's main entity
    _attr_icon = "mdi:led-strip-variant"
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_color_mode = ColorMode.RGB
    _attr_supported_features = LightEntityFeature.EFFECT

    @property
    def is_on(self) -> bool | None:
        return is_on(self._dev)

    @property
    def brightness(self) -> int | None:
        return pct_to_ha(brightness_pct(self._dev))

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return rgb_of(self._dev)

    @property
    def effect_list(self) -> list[str]:
        return effect_list(self._dev)

    @property
    def effect(self) -> str | None:
        return current_effect(self._dev)

    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            fields = light_fields(
                brightness=kwargs.get(ATTR_BRIGHTNESS),
                rgb=kwargs.get(ATTR_RGB_COLOR),
                effect=kwargs.get(ATTR_EFFECT),
                effects=effect_list(self._dev),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await self._put(fields)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._put({"on": False})
