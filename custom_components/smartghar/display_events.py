"""PixelDisplay device events as Home Assistant bus events.

The display keeps its last 8 events in `state.events` (firmware lap F1). This
listener runs from setup (not from an entity, so a disabled entity never stops an
automation), looks at every coordinator update and fires one bus event per new
`seq`:

    event_type: smartghar_display_event
    data: {entry_id, hub_id, display_id, type, app, seq, ts}

`type` is timer_done | work_break | habit_done | reset_press | alarm_ring |
countdown_zero; `ts` is the display's seconds since boot (not a date). The seq
present when HA starts is not replayed. Needs the WebSocket for sub-second
delivery; with polling only, events arrive within the poll interval.
UNVERIFIED ON HARDWARE.
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import DEVICE_KIND_DISPLAY
from .coordinator import SmartGharCoordinator
from .display_logic import EVENT_BUS_NAME, display_state, new_events


class DisplayEvents:
    """Fires the bus events of one display entry."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, coordinator: SmartGharCoordinator
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self._last_seq: dict[int, int | None] = {}

    @callback
    def seed(self) -> None:
        """Remember the seqs already in the rings; fire nothing."""
        self._scan(fire=False)

    @callback
    def on_update(self) -> None:
        self._scan(fire=True)

    def _scan(self, *, fire: bool) -> None:
        for dev in self.coordinator.devices:
            if dev.get("kind") != DEVICE_KIND_DISPLAY or "id" not in dev:
                continue
            device_id = dev["id"]
            events, newest = new_events(
                display_state(dev).get("events"), self._last_seq.get(device_id)
            )
            self._last_seq[device_id] = newest
            if not fire:
                continue
            for event in events:
                self.hass.bus.async_fire(EVENT_BUS_NAME, {
                    "entry_id": self.entry.entry_id,
                    "hub_id": self.coordinator.hub_id,
                    "display_id": device_id,
                    "type": event["type"],
                    "app": event["app"],
                    "seq": event["seq"],
                    "ts": event["ts"],
                })


@callback
def async_setup_display_events(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: SmartGharCoordinator
) -> None:
    """Start the event listener for a display entry. No-op for other products."""
    if coordinator.info.get("product") != "pixeldisplay":
        return
    events = DisplayEvents(hass, entry, coordinator)
    events.seed()
    entry.async_on_unload(coordinator.async_add_listener(events.on_update))
