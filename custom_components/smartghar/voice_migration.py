"""One Auvra, one device: deal with a stock Wyoming entry for the same unit.

The firmware sends pipeline events to the connection that said `run-satellite`,
so two HA clients on one satellite fight. While an enabled stock `wyoming`
config entry points at this unit, the SmartGhar satellite stays off and a
repair issue offers to remove that entry. Nothing is ever removed without the
user confirming in the repair flow (see repairs.py).
"""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

WYOMING_DOMAIN = "wyoming"
ISSUE_PREFIX = "stock_wyoming_"


def issue_id(entry: ConfigEntry) -> str:
    return f"{ISSUE_PREFIX}{entry.entry_id}"


@callback
def instance_prefix(hub_id: str) -> str:
    """The unit's mDNS instance, auvra-<last 4 of the MAC>, as its firmware advertises it.

    HA core's Wyoming flow builds its unique_id as "<mDNS instance>_<satellite name>"
    (homeassistant/components/wyoming/config_flow.py), so the instance survives a
    rename of the unit and an address change.
    """
    tail = (hub_id or "")[-4:].lower()
    return f"auvra-{tail}" if len(tail) == 4 else ""


@callback
def find_stock_wyoming(
    hass: HomeAssistant, host: str, port: int, name: str, hub_id: str = ""
) -> list[ConfigEntry]:
    """Enabled stock Wyoming entries that drive this unit.

    Match: same host and port, or the same title (the satellite name HA took from
    the unit) on the same port, or the same mDNS instance in the entry's unique_id.
    The last two cover a stored IP that no longer matches the unit's address.
    """
    prefix = instance_prefix(hub_id)
    found = []
    for wy in hass.config_entries.async_entries(WYOMING_DOMAIN):
        if wy.disabled_by is not None or wy.data.get("port") != port:
            continue
        same_host = wy.data.get("host") == host
        same_name = bool(name) and wy.title.casefold() == name.casefold()
        same_instance = bool(prefix) and (wy.unique_id or "").casefold().startswith(prefix)
        if same_host or same_name or same_instance:
            found.append(wy)
    return found


@callback
def async_follow_stock_wyoming(
    hass: HomeAssistant, host: str, port: int, name: str, hub_id: str = ""
) -> int:
    """Point a stock Wyoming entry at the unit's current address.

    HA core never rewrites a Wyoming entry's host after the unit gets a new address
    (its zeroconf step has no `updates=`), so the satellite goes unavailable for good.
    Our own entry follows the unit already; here the stock one follows ours. Returns
    how many entries were repointed (each is reloaded).
    """
    moved = 0
    for wy in find_stock_wyoming(hass, host, port, name, hub_id):
        if wy.data.get("host") == host:
            continue
        old = wy.data.get("host")
        hass.config_entries.async_update_entry(wy, data={**wy.data, "host": host})
        hass.async_create_task(hass.config_entries.async_reload(wy.entry_id))
        _LOGGER.info("Wyoming entry %s followed the unit from %s to %s", wy.title, old, host)
        moved += 1
    return moved


@callback
def async_sync_stock_wyoming(
    hass: HomeAssistant, entry: ConfigEntry, host: str, port: int, name: str, hub_id: str = ""
) -> bool:
    """Create or clear the repair issue. True while a conflicting entry exists."""
    async_follow_stock_wyoming(hass, host, port, name, hub_id)
    conflicts = find_stock_wyoming(hass, host, port, name, hub_id)
    iid = issue_id(entry)
    if not conflicts:
        ir.async_delete_issue(hass, DOMAIN, iid)
        return False

    ent_reg = er.async_get(hass)
    stock_satellites = [
        e.entity_id
        for wy in conflicts
        for e in er.async_entries_for_config_entry(ent_reg, wy.entry_id)
        if e.domain == "assist_satellite"
    ]
    ir.async_create_issue(
        hass,
        DOMAIN,
        iid,
        is_fixable=True,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="stock_wyoming",
        translation_placeholders={"name": name or host},
        data={
            "entry_id": entry.entry_id,
            "wyoming_entry_ids": [wy.entry_id for wy in conflicts],
            "stock_satellite_entity_ids": stock_satellites,
        },
    )
    return True
