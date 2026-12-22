"""Select entities — hub buzzer volume profile (rx-v2.8.4+) and the Auvra
speaker's output channel + EQ preset (schema 1.2).

Single hub-level select exposing the global Quiet / Standard / Loud
profile. Applies uniformly to every alert — per-alert profiles
were dropped in rx-v2.8.0 in favor of a single global volume knob.

Auvra: `channel` (stereo / left / right / mono; for a stereo pair set one
speaker Left and one Right, then pick both in your phone's speaker list) and `eq_preset`.
Both exist only when /api/v1/info lists the `eq` capability.
"""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .bar_entity import SmartGharBarEntity, bar_ids_with
from .bar_logic import (
    BUZZER_LEVELS,
    CAP_BAR,
    CAP_BUZZER,
    MODES,
    WRITABLE_MODES,
    buzzer_of,
    mode_of,
)
from .const import DOMAIN
from .coordinator import SmartGharCoordinator
from .device_info import hub_device_info
from .display_entity import SmartGharDisplayEntity, display_ids_with
from .display_logic import (
    CAP_APPS,
    CAP_DISPLAY,
    TOUCH_MODELS,
    app_options,
    app_put_value,
    current_app,
    theme_options,
    touch_model,
)
from .speaker_entity import SmartGharSpeakerConfigEntity, speaker_ids_with
from .speaker_logic import CAP_EQ, CHANNEL_OPTIONS, current_eq_preset, eq_preset_ids
from .voice_entity import (
    SmartGharPipelineSelect,
    SmartGharVadSelect,
    VoiceSelect,
    voice_entities_wanted,
    voice_settings_for,
)
from .voice_options import voice_satellite_enabled

# Profile labels must match the firmware enum (buzzer_profile_t in buzzer.h):
#   0 = BUZZ_PROFILE_QUIET
#   1 = BUZZ_PROFILE_STANDARD
#   2 = BUZZ_PROFILE_LOUD
BUZZER_PROFILES = ["Quiet", "Standard", "Loud"]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SmartGharCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SelectEntity] = []
    if coordinator.buzzer_available:
        entities.append(SmartGharHubBuzzerVolume(coordinator))
    for device_id in speaker_ids_with(coordinator, "channel"):
        entities.append(SmartGharSpeakerChannel(coordinator, device_id))
    for device_id in speaker_ids_with(coordinator, CAP_EQ):
        entities.append(SmartGharSpeakerEqPreset(coordinator, device_id))
    for device_id in display_ids_with(coordinator, CAP_APPS):
        entities.append(SmartGharDisplayApp(coordinator, device_id))
        # Theme: only when the device lists themes (config/state `themes`).
        if theme_options(coordinator.device_by_id(device_id)):
            entities.append(SmartGharDisplayTheme(coordinator, device_id))
    for device_id in display_ids_with(coordinator, CAP_DISPLAY, config_key="touch_model"):
        entities.append(SmartGharDisplayTouchModel(coordinator, device_id))
    for device_id in bar_ids_with(coordinator, CAP_BAR):
        entities.append(SmartGharBarMode(coordinator, device_id))
    for device_id in bar_ids_with(coordinator, CAP_BUZZER):
        entities.append(SmartGharBarBuzzer(coordinator, device_id))
    entities.extend(VoiceSelect(coordinator, s) for s in voice_settings_for(coordinator, "select"))
    if voice_entities_wanted(coordinator) and voice_satellite_enabled(entry):
        entities.append(SmartGharPipelineSelect(hass, coordinator))
        entities.append(SmartGharVadSelect(hass, coordinator))
    async_add_entities(entities)


class SmartGharHubBuzzerVolume(
    CoordinatorEntity[SmartGharCoordinator], SelectEntity
):
    """Global volume profile for the hub buzzer."""

    _attr_has_entity_name = True
    _attr_translation_key = "buzzer_volume"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:volume-high"
    _attr_options = BUZZER_PROFILES

    def __init__(self, coordinator: SmartGharCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"smartghar_{coordinator.hub_id}_buzzer_volume"

    @property
    def device_info(self) -> DeviceInfo:
        return hub_device_info(self.coordinator)

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.buzzer_available

    @property
    def current_option(self) -> str | None:
        prof_idx = self.coordinator.buzzer.get("master_profile")
        if prof_idx is None:
            return None
        try:
            return BUZZER_PROFILES[int(prof_idx)]
        except (IndexError, ValueError):
            return None

    async def async_select_option(self, option: str) -> None:
        try:
            prof_idx = BUZZER_PROFILES.index(option)
        except ValueError:
            return  # ignore unknown options (HA shouldn't send any)
        await self.coordinator.client.put_buzzer({"master_profile": prof_idx})
        await self.coordinator.async_request_refresh()


class SmartGharSpeakerChannel(SmartGharSpeakerConfigEntity, SelectEntity):
    """Which channel this speaker plays: stereo, left, right or mono."""

    _key = "channel"
    _capability = "channel"
    _attr_translation_key = "channel"
    _attr_icon = "mdi:speaker-multiple"
    _attr_options = CHANNEL_OPTIONS

    @property
    def current_option(self) -> str | None:
        value = self._value("channel")
        if isinstance(value, str) and value.lower() in CHANNEL_OPTIONS:
            return value.lower()
        return None

    async def async_select_option(self, option: str) -> None:
        await self._put({"channel": option})


class SmartGharSpeakerEqPreset(SmartGharSpeakerConfigEntity, SelectEntity):
    """EQ preset (Flat, Bass, Vocal, Bookshelf, Soundbar, Night, ...)."""

    _key = "eq_preset"
    _capability = CAP_EQ
    _attr_translation_key = "eq_preset"
    _attr_icon = "mdi:equalizer"

    @property
    def options(self) -> list[str]:
        opts = eq_preset_ids(self._state)
        current = current_eq_preset(self._state)
        # A preset outside the list ("custom" after a manual bass change) is
        # shown rather than blanked.
        if current and current not in opts:
            opts = [*opts, current]
        return opts

    @property
    def current_option(self) -> str | None:
        return current_eq_preset(self._state)

    async def async_select_option(self, option: str) -> None:
        await self._put({"eq": {"preset": option}})


# ─── PixelDisplay selects (capability-gated; unverified on hardware) ──────────


class SmartGharDisplayApp(SmartGharDisplayEntity, SelectEntity):
    """The app on the panel. Picking one holds it for 60 s, then the rotation
    resumes; "rotation" resumes it now."""

    _key = "app"
    _capability = CAP_APPS
    _attr_translation_key = "display_app"
    _attr_icon = "mdi:apps"

    @property
    def options(self) -> list[str]:
        return app_options(self._dev)

    @property
    def current_option(self) -> str | None:
        return current_app(self._dev)

    async def async_select_option(self, option: str) -> None:
        await self._put({"app": app_put_value(option)})


class SmartGharDisplayTheme(SmartGharDisplayEntity, SelectEntity):
    """Colour theme (ids as the device lists them)."""

    _key = "theme"
    _capability = CAP_APPS
    _attr_translation_key = "display_theme"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:palette"

    @property
    def options(self) -> list[str]:
        return theme_options(self._dev)

    @property
    def current_option(self) -> str | None:
        value = self._value("theme")
        return value if isinstance(value, str) and value else None

    async def async_select_option(self, option: str) -> None:
        await self._put({"theme": option})


class SmartGharDisplayTouchModel(SmartGharDisplayEntity, SelectEntity):
    """How the touch pads behave: `apps` (an interactive app owns the Centre pad,
    chord Left + Right = screen on/off) or `classic` (the lap 6 behaviour). Config,
    disabled by default: the owner changes it once, if ever."""

    _key = "touch_model"
    _capability = CAP_DISPLAY
    _attr_translation_key = "display_touch_model"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:gesture-tap-button"
    _attr_options = list(TOUCH_MODELS)

    @property
    def current_option(self) -> str | None:
        return touch_model(self._dev)

    async def async_select_option(self, option: str) -> None:
        await self._put({"touch_model": option})


# ─── PlaySync selects (capability-gated; unverified on hardware) ──────────────


class SmartGharBarMode(SmartGharBarEntity, SelectEntity):
    """What the bar shows: Light, Level, Status bar, Game or Off. Home Assistant never
    starts a game (that is done on the bar), so "game" is shown but cannot be chosen."""

    _key = "mode"
    _capability = CAP_BAR
    _attr_translation_key = "bar_mode"
    _attr_icon = "mdi:led-strip"
    _attr_options = list(MODES)

    @property
    def current_option(self) -> str | None:
        return mode_of(self._dev)

    async def async_select_option(self, option: str) -> None:
        if option not in WRITABLE_MODES:
            raise HomeAssistantError(
                "Home Assistant cannot start a game. Start it on the bar; "
                "choose Light, Level, Status bar or Off here."
            )
        await self._put({"mode": option})


class SmartGharBarBuzzer(SmartGharBarEntity, SelectEntity):
    """How loud the bar's buzzer is: Off, Low or Normal."""

    _key = "buzzer"
    _capability = CAP_BUZZER
    _attr_translation_key = "bar_buzzer"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:volume-medium"
    _attr_options = list(BUZZER_LEVELS)

    @property
    def current_option(self) -> str | None:
        return buzzer_of(self._dev)

    async def async_select_option(self, option: str) -> None:
        await self._put({"buzzer": option})
