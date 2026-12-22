"""Feeding the PixelDisplay's data slots from Home Assistant, plus its services.

The device never calls HA and holds no tokens: HA pushes (POST /api/v1/push).
Per config entry the user maps HA entities to slots (options flow, one line per
slot). This manager pushes each mapped entity's state

  - once at start and whenever the entity changes,
  - at most once per slot per 5 s (a burst is coalesced; the latest value wins),
  - again every ttl/2 so the device never shows a stale dot for a steady value,
  - in full when the display comes back (it restarted: slots are lost).

UNVERIFIED ON HARDWARE: written to DISPLAY_API_SPEC.md draft 2, no firmware yet.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)

from .api import SmartGharApiError, SmartGharCannotConnect
from .const import CONF_DISPLAY_FEEDS, DEVICE_KIND_DISPLAY, DOMAIN
from .coordinator import SmartGharCoordinator
from .display_logic import (
    CARD_ID_RE,
    PUSH_DEFAULT_TTL_S,
    PUSH_MIN_INTERVAL_S,
    advance_history,
    as_number,
    card_body,
    command_body,
    counter_command,
    feed_push_kwargs,
    feed_value,
    message_command,
    push_batch_body,
    push_body,
)

_LOGGER = logging.getLogger(__name__)

DISPLAY_SERVICES = (
    "display_message", "display_clear", "display_push", "display_card",
    "display_counter", "display_command",
)


class DisplayFeed:
    """Pushes mapped HA entities into one display's data slots."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: SmartGharCoordinator,
        feeds: list[dict[str, str]],
    ) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.feeds = feeds
        self._by_entity: dict[str, list[dict[str, str]]] = {}
        for feed in feeds:
            self._by_entity.setdefault(feed["entity_id"], []).append(feed)
        self._last_push: dict[str, float] = {}      # slot -> loop time of last push
        self._pending: dict[str, Callable[[], None]] = {}  # slot -> cancel of a delayed push
        self._unsubs: list[Callable[[], None]] = []
        self._device_up: bool | None = None
        self._history: dict[str, tuple[float | None, float | None]] = {}   # slot -> (previous, current) number
        self._cards_ok = False

    @callback
    def start(self) -> None:
        if not self.feeds:
            return
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, list(self._by_entity), self._on_state_event
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._on_refresh, timedelta(seconds=self.refresh_s)
            )
        )
        self._unsubs.append(self.coordinator.async_add_listener(self._on_coordinator))
        self.hass.async_create_task(self.push_all())

    @property
    def refresh_s(self) -> float:
        """Refresh every ttl/2 of the shortest-lived feed (default ttl 600 s)."""
        ttls = [int(f["ttl"]) for f in self.feeds if str(f.get("ttl", "")).isdigit()]
        return min([PUSH_DEFAULT_TTL_S, *ttls]) / 2

    @callback
    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for cancel in self._pending.values():
            cancel()
        self._pending.clear()

    # -- triggers ---------------------------------------------------------
    @callback
    def _on_state_event(self, event: Event) -> None:
        for feed in self._by_entity.get(event.data["entity_id"], []):
            self._schedule(feed)

    async def _on_refresh(self, _now: Any) -> None:
        await self.push_all()

    @callback
    def _on_coordinator(self) -> None:
        """Re-push everything when the display reappears (it lost its slots)."""
        up = self.coordinator.last_update_success
        came_back = up and self._device_up is False
        self._device_up = up
        if came_back:
            self.hass.async_create_task(self.push_all())

    # -- pushing ----------------------------------------------------------
    def _schedule(self, feed: dict[str, str]) -> None:
        slot = feed["slot"]
        if slot in self._pending:
            return  # a delayed push is queued and will read the latest state
        wait = PUSH_MIN_INTERVAL_S - (self.hass.loop.time() - self._last_push.get(slot, -1e9))
        if wait <= 0:
            self.hass.async_create_task(self.push_one(feed))
            return

        async def _later(_now: Any) -> None:
            self._pending.pop(slot, None)
            await self.push_one(feed)

        self._pending[slot] = async_call_later(self.hass, wait, _later)

    async def push_all(self) -> None:
        await self.ensure_cards()
        for feed in self.feeds:
            await self.push_one(feed)

    async def ensure_cards(self) -> None:
        """A feed line with template=<t> gets a card named like its slot, bound
        main -> slot:<slot>, but only when no app of that id exists yet (an existing
        card or app is never overwritten). Tried again until it works once."""
        wanted = [f for f in self.feeds if f.get("template")]
        if not wanted or self._cards_ok:
            return
        try:
            apps = await self.coordinator.client.get_apps()
            have = {a.get("id") for a in apps.get("apps", []) if isinstance(a, dict)}
            for feed in wanted:
                if feed["slot"] in have:
                    continue
                body = card_body(feed["template"], {"main": f"slot:{feed['slot']}"})
                await async_put_card(self.coordinator, feed["slot"], body)
            self._cards_ok = True
        except (HomeAssistantError, SmartGharApiError, SmartGharCannotConnect, ValueError) as err:
            _LOGGER.debug("Display feed cards not created: %s", err)

    async def push_one(self, feed: dict[str, str]) -> bool:
        """Push one slot from its entity's current state. False if skipped/failed."""
        state = self.hass.states.get(feed["entity_id"])
        attrs = dict(state.attributes) if state else {}
        raw = state.state if state else None
        if feed.get("attr"):
            raw = str(attrs[feed["attr"]]) if feed["attr"] in attrs and attrs[feed["attr"]] is not None else None
        value = feed_value(raw)
        if value is None:
            return False  # unknown/unavailable: leave the old value to go stale
        slot = feed["slot"]
        self._history[slot] = advance_history(self._history.get(slot), as_number(value))
        unit = feed.get("unit") or (state.attributes.get("unit_of_measurement") if state else None)
        label = feed.get("label") or (state.attributes.get("friendly_name") if state else None)
        try:
            body = push_body(
                feed["slot"], value, unit=unit, label=label, icon=feed.get("icon") or None,
                **feed_push_kwargs(feed, attrs, self._history[slot]),
            )
            await self.coordinator.client.push(body)
        except ValueError as err:
            _LOGGER.warning("Display feed %s: %s", feed["slot"], err)
            return False
        except (SmartGharApiError, SmartGharCannotConnect) as err:
            _LOGGER.debug("Display feed %s not pushed: %s", feed["slot"], err)
            return False
        self._last_push[feed["slot"]] = self.hass.loop.time()
        return True


def feeds_from_options(entry: ConfigEntry) -> list[dict[str, str]]:
    raw = entry.options.get(CONF_DISPLAY_FEEDS)
    if not isinstance(raw, list):
        return []
    return [f for f in raw if isinstance(f, dict) and f.get("slot") and f.get("entity_id")]


@callback
def async_setup_display_feed(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: SmartGharCoordinator
) -> None:
    """Start the feed for a display entry; stops on unload. No-op for other products."""
    if coordinator.info.get("product") != "pixeldisplay":
        return
    feed = DisplayFeed(hass, coordinator, feeds_from_options(entry))
    feed.start()
    entry.async_on_unload(feed.stop)


# ─── Services ─────────────────────────────────────────────────────────────────

_TARGET = {vol.Required("entity_id"): cv.entity_id}
MESSAGE_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Required("text"): cv.string,
    vol.Optional("duration"): vol.All(vol.Coerce(int), vol.Range(min=3, max=300)),
    vol.Optional("icon"): cv.string,
    vol.Optional("color"): cv.string,
    vol.Optional("repeat"): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
    vol.Optional("priority"): vol.In(["normal", "urgent"]),
})
CLEAR_SCHEMA = vol.Schema(_TARGET)
def _push_schema(data: dict[str, Any]) -> dict[str, Any]:
    """Either one slot (slot + value) or a batch (items), never both."""
    if "items" in data:
        if "slot" in data or "value" in data:
            raise vol.Invalid("use either slot and value, or items")
    elif "slot" not in data or "value" not in data:
        raise vol.Invalid("slot and value are required (or items for a batch)")
    return data


PUSH_SCHEMA = vol.All(
    vol.Schema({
        **_TARGET,
        vol.Optional("slot"): cv.string,
        vol.Optional("value"): vol.Any(cv.string, vol.Coerce(float)),
        vol.Optional("unit"): cv.string,
        vol.Optional("label"): cv.string,
        vol.Optional("icon"): cv.string,
        vol.Optional("ttl"): vol.All(vol.Coerce(int), vol.Range(min=1, max=604800)),
        vol.Optional("trend"): vol.In(["up", "down", "flat"]),
        vol.Optional("delta"): cv.string,
        vol.Optional("level"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
        vol.Optional("series"): vol.All(cv.ensure_list, [vol.Coerce(float)]),
        vol.Optional("color"): cv.string,
        vol.Optional("items"): vol.All(cv.ensure_list, [dict]),
    }),
    _push_schema,
)
CARD_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Required("id"): cv.string,
    vol.Required("template"): cv.string,
    vol.Optional("bind"): dict,
    vol.Optional("pages"): list,
    vol.Optional("dwell"): vol.Coerce(int),
    vol.Optional("icon"): cv.string,
    vol.Optional("color"): cv.string,
    vol.Optional("enabled"): cv.boolean,
    vol.Optional("schedule"): dict,
    vol.Optional("rules"): dict,
})
COUNTER_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Required("action"): vol.In(["inc", "dec", "set", "reset"]),
    vol.Required("app"): cv.string,
    vol.Optional("value"): vol.Coerce(float),
})
COMMAND_SCHEMA = vol.Schema({
    **_TARGET,
    vol.Required("command"): cv.string,
    vol.Optional("params"): dict,
})


def _target(hass: HomeAssistant, entity_id: str) -> tuple[SmartGharCoordinator, int]:
    """entity_id -> (coordinator, display device id) of the PixelDisplay that owns it."""
    entry = er.async_get(hass).async_get(entity_id)
    coordinator = (
        hass.data.get(DOMAIN, {}).get(entry.config_entry_id) if entry is not None else None
    )
    if not isinstance(coordinator, SmartGharCoordinator):
        raise HomeAssistantError(f"{entity_id} does not belong to a SmartGhar display")
    for dev in coordinator.devices:
        if dev.get("kind") == DEVICE_KIND_DISPLAY and "id" in dev:
            return coordinator, dev["id"]
    raise HomeAssistantError(f"{entity_id} does not belong to a SmartGhar display")


async def async_register_display_services(hass: HomeAssistant) -> None:
    """Register the display services (DISPLAY_SERVICES). Idempotent."""
    if hass.services.has_service(DOMAIN, "display_message"):
        return

    async def _message(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"])
        try:
            body = message_command(
                call.data["text"], call.data.get("duration"), call.data.get("icon"),
                call.data.get("color"), call.data.get("repeat"), call.data.get("priority"),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await _send(coordinator.client.device_command(device_id, "message", body))

    async def _clear(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"])
        await _send(coordinator.client.device_command(device_id, "clear"))

    async def _push(call: ServiceCall) -> None:
        coordinator, _ = _target(hass, call.data["entity_id"])
        try:
            if "items" in call.data:
                body = push_batch_body(call.data["items"])
            else:
                value = call.data["value"]
                if isinstance(value, float) and value.is_integer():
                    value = int(value)
                body = push_body(
                    call.data["slot"], value, call.data.get("unit"), call.data.get("label"),
                    call.data.get("icon"), call.data.get("ttl"), trend=call.data.get("trend"),
                    delta=call.data.get("delta"), level=call.data.get("level"),
                    series=call.data.get("series"), color=call.data.get("color"),
                )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await _send(coordinator.client.push(body))

    async def _card(call: ServiceCall) -> None:
        coordinator, _ = _target(hass, call.data["entity_id"])
        card_id = call.data["id"]
        if not CARD_ID_RE.match(card_id):
            raise HomeAssistantError("id must be 1-15 characters of a-z, 0-9 and _")
        try:
            body = card_body(
                call.data["template"], call.data.get("bind"), pages=call.data.get("pages"),
                dwell_s=call.data.get("dwell"), icon=call.data.get("icon"),
                color=call.data.get("color"), enabled=call.data.get("enabled"),
                schedule=call.data.get("schedule"), rules=call.data.get("rules"),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await async_put_card(coordinator, card_id, body)

    async def _counter(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"])
        try:
            cmd, params = counter_command(
                call.data["action"], call.data["app"], call.data.get("value")
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await _send(coordinator.client.device_command(device_id, cmd, params))

    async def _command(call: ServiceCall) -> None:
        coordinator, device_id = _target(hass, call.data["entity_id"])
        try:
            params = command_body(call.data["command"], call.data.get("params"))
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await _send(coordinator.client.device_command(device_id, call.data["command"], params))

    hass.services.async_register(DOMAIN, "display_message", _message, schema=MESSAGE_SCHEMA)
    hass.services.async_register(DOMAIN, "display_clear", _clear, schema=CLEAR_SCHEMA)
    hass.services.async_register(DOMAIN, "display_push", _push, schema=PUSH_SCHEMA)
    hass.services.async_register(DOMAIN, "display_card", _card, schema=CARD_SCHEMA)
    hass.services.async_register(DOMAIN, "display_counter", _counter, schema=COUNTER_SCHEMA)
    hass.services.async_register(DOMAIN, "display_command", _command, schema=COMMAND_SCHEMA)


async def async_put_card(
    coordinator: SmartGharCoordinator, card_id: str, body: dict[str, Any]
) -> None:
    """PUT /cards/<id> with the app list's `rev`: read it, send, and on 409 stale_rev
    read it once more and retry once (another client changed the list in between)."""
    for attempt in (1, 2):
        try:
            apps = await coordinator.client.get_apps()
            rev = apps.get("rev") if isinstance(apps, dict) else None
            if isinstance(rev, bool) or not isinstance(rev, int):
                raise HomeAssistantError("The display did not report its app list revision")
            await coordinator.client.put_card(card_id, {**body, "rev": rev})
            return
        except SmartGharApiError as err:
            if attempt == 1 and err.status == 409 and err.error == "stale_rev":
                continue
            raise HomeAssistantError(f"The display did not accept the card: {err}") from err
        except SmartGharCannotConnect as err:
            raise HomeAssistantError(f"The display did not accept the card: {err}") from err


async def _send(call: Any) -> None:
    try:
        await call
    except (SmartGharApiError, SmartGharCannotConnect) as err:
        raise HomeAssistantError(f"The display did not accept this: {err}") from err
