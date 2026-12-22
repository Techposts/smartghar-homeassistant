"""One Auvra, one device: deal with a stock Wyoming entry for the same unit.

The firmware sends pipeline events to the connection that said `run-satellite`,
so two HA clients on one satellite fight. While an enabled stock `wyoming`
config entry points at this unit, the SmartGhar satellite stays off and a
repair issue offers to remove that entry. Nothing is ever removed without the
user confirming in the repair flow (see repairs.py).
"""
from __future__ import annotations

import logging
import re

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


_INSTANCE_RE = re.compile(r"^(auvra-[0-9a-f]{4})\.", re.IGNORECASE)


@callback
def stock_instance(wy: ConfigEntry) -> str:
    """The Auvra mDNS instance in a stock Wyoming entry's unique_id, or "".

    Core's zeroconf flow stores "<instance>._wyoming._tcp.local._<name>"; a
    hand-added entry has no instance.
    """
    m = _INSTANCE_RE.match(wy.unique_id or "")
    return m.group(1).lower() if m else ""


@callback
def _match(wy: ConfigEntry, host: str, port: int, prefix: str) -> str:
    """How a stock entry matches this unit: "instance", "host" or ""."""
    if wy.disabled_by is not None or wy.data.get("port") != port:
        return ""
    instance = stock_instance(wy)
    if instance and prefix:
        # Made for a known unit: only that unit claims it, even when it sits at
        # this unit's address after an address swap (its own entry moves it).
        return "instance" if instance == prefix else ""
    if wy.data.get("host") == host:
        # No instance (added by hand), or ours is unknown: the address decides.
        return "host"
    return ""


@callback
def find_stock_wyoming(
    hass: HomeAssistant, host: str, port: int, name: str = "", hub_id: str = ""
) -> list[ConfigEntry]:
    """Enabled stock Wyoming entries that drive this unit.

    Match on a stable identity only: the unit's mDNS instance (auvra-xxxx) in the
    entry's unique_id, which survives an address change and a rename, or the same
    host and port. The display name is never used (0.15 review V4: two units
    called "Auvra" claimed and repointed each other's entry). `name` is kept for
    callers; it only labels the repair issue.
    """
    prefix = instance_prefix(hub_id)
    return [
        wy for wy in hass.config_entries.async_entries(WYOMING_DOMAIN)
        if _match(wy, host, port, prefix)
    ]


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
    prefix = instance_prefix(hub_id)
    for wy in hass.config_entries.async_entries(WYOMING_DOMAIN):
        # Only an entry made for this very unit (its mDNS instance) follows it.
        if _match(wy, host, port, prefix) != "instance" or wy.data.get("host") == host:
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
