"""Keep the pump relay out of Assist, so that voice alone can never start a pump.

Home Assistant exposes every switch to Assist by default, and a manual start on the
hub does not stop at a full tank or when the tank reading is lost. So each pump relay
is taken out of Assist once, before its first state is written. A ledger (HA Store `smartghar.pump_voice`, keyed by unique
id so a rename does not matter) remembers that it was done: an owner who exposes the
pump again by hand keeps that choice.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_should_expose,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.storage import Store

ASSISTANT = "conversation"
STORE_VERSION = 1
STORE_KEY = "smartghar.pump_voice"
_DATA = "smartghar_pump_voice"

# smartghar_<hub>_switch_<addr>_relay (Wi-Fi hub) and <hub>-node<id>-relay (USB hub).
_RELAY_UID = re.compile(r"(_switch_\d+_relay|-node\d+-relay)$")


def is_pump_relay(unique_id: str) -> bool:
    """True for the unique id of a pump relay switch of either hub kind."""
    return bool(_RELAY_UID.search(unique_id))


class _Ledger:
    """The pumps already taken out of Assist. One per Home Assistant."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.store: Store = Store(hass, STORE_VERSION, STORE_KEY)
        self.lock = asyncio.Lock()
        self.pumps: dict[str, dict[str, Any]] | None = None

    async def load(self) -> dict[str, dict[str, Any]]:
        if self.pumps is None:
            self.pumps = (await self.store.async_load() or {}).get("pumps", {})
        return self.pumps

    async def save(self) -> None:
        await self.store.async_save({"pumps": self.pumps})


def _ledger(hass: HomeAssistant) -> _Ledger:
    return hass.data.setdefault(_DATA, _Ledger(hass))


async def async_keep_pump_out_of_voice(entity: Entity) -> None:
    """Take a pump relay out of Assist, once. Call from async_added_to_hass."""
    hass = entity.hass
    uid = entity.unique_id
    ledger = _ledger(hass)
    async with ledger.lock:
        pumps = await ledger.load()
        reg_entry = entity.registry_entry
        stored = (reg_entry.options if reg_entry else {}).get(ASSISTANT, {})
        # No stored choice (a pump paired again) means Home Assistant's default: exposed.
        if uid in pumps and "should_expose" in stored:
            return
        was_exposed = async_should_expose(hass, ASSISTANT, entity.entity_id)
        async_expose_entity(hass, ASSISTANT, entity.entity_id, False)
        pumps[uid] = {
            "entry_id": entity.platform.config_entry.entry_id,
            "was_exposed": was_exposed,
        }
        await ledger.save()


async def async_forget_pumps(hass: HomeAssistant, entry_id: str) -> None:
    """The entry is removed: a pump added again later is taken out of Assist again."""
    ledger = _ledger(hass)
    async with ledger.lock:
        pumps = await ledger.load()
        mine = [uid for uid, rec in pumps.items() if rec.get("entry_id") == entry_id]
        for uid in mine:
            del pumps[uid]
        if mine:
            await ledger.save()
