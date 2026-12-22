"""0.15 review C1: a refused token starts reauth only on a device that pairs (DotSync).

An Auvra or TankSync with a hand-entered local token has no reauth step; on a 401 it
must behave as in v0.13.2: entities unavailable, polling retries, entry not stopped.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.smartghar.api import SmartGharHubClient, SmartGharInvalidAuth
from custom_components.smartghar.const import CONF_HUB_ID, CONF_LOCAL_TOKEN, DOMAIN
from custom_components.smartghar.coordinator import SmartGharCoordinator

from .conftest import mock_device
from .fixtures import BASE, HOST, HUB_ID, V12_INFO, v12_devices

TOKEN = "cd" * 32


def _entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=HUB_ID, title="Auvra Bedroom",
        data={CONF_HOST: HOST, CONF_HUB_ID: HUB_ID, CONF_LOCAL_TOKEN: TOKEN},
    )
    entry.add_to_hass(hass)
    return entry


async def test_401_on_a_token_auvra_is_update_failed(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/v1/info", json=V12_INFO)  # no auth block: does not pair
    client = SmartGharHubClient(HOST, session=async_get_clientsession(hass), token=TOKEN)
    coord = SmartGharCoordinator(hass, client, HUB_ID)
    with patch.object(client, "get_info", side_effect=SmartGharInvalidAuth("refused")), \
            pytest.raises(UpdateFailed):
        await coord._async_update_data()


async def test_401_on_a_running_token_entry_keeps_it_loaded(hass, aioclient_mock):
    mock_device(aioclient_mock, V12_INFO, v12_devices())
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coord = hass.data[DOMAIN][entry.entry_id]
    with patch.object(coord.client, "get_info", side_effect=SmartGharInvalidAuth("refused")), \
            patch.object(type(entry), "async_start_reauth") as reauth:
        await coord.async_refresh()
        await hass.async_block_till_done()
    reauth.assert_not_called()
    assert entry.state is ConfigEntryState.LOADED
    assert coord.last_update_success is False
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []
    # and it recovers on the next good poll
    await coord.async_refresh()
    assert coord.last_update_success is True


async def test_401_at_setup_on_a_token_entry_retries(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/v1/info", status=401, json={"error": "unauthorized"})
    aioclient_mock.get(f"{BASE}/api/v1/devices", status=401, json={"error": "unauthorized"})
    entry = _entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []


async def test_401_on_a_paired_display_still_starts_reauth(hass, aioclient_mock):
    info = {"hub_id": "pd-1234", "hub_name": "Desk display", "auth": {"mode": "paired", "read": False}}
    aioclient_mock.get(f"{BASE}/api/v1/info", json=info)
    client = SmartGharHubClient(HOST, session=async_get_clientsession(hass), token=TOKEN)
    coord = SmartGharCoordinator(hass, client, "pd-1234")
    with patch.object(client, "get_info", side_effect=SmartGharInvalidAuth("refused")), \
            pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()


async def test_adding_the_unit_again_with_a_new_token_updates_the_entry(hass, aioclient_mock):
    """The recovery for a changed token: add the unit again; the entry keeps its ids and takes the token."""
    from homeassistant import config_entries

    mock_device(aioclient_mock, V12_INFO, v12_devices())
    entry = _entry(hass)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "lan"})
    r = await hass.config_entries.flow.async_configure(
        r["flow_id"], {CONF_HOST: HOST, CONF_LOCAL_TOKEN: "ef" * 32}
    )
    assert r["reason"] == "already_configured"
    assert entry.data[CONF_LOCAL_TOKEN] == "ef" * 32


async def test_401_uses_the_fresh_probe_not_the_cached_info(hass, aioclient_mock):
    """The device stopped pairing (reset to open): no reauth, which would only abort and stop the entry."""
    aioclient_mock.get(f"{BASE}/api/v1/info", json=V12_INFO)
    client = SmartGharHubClient(HOST, session=async_get_clientsession(hass), token=TOKEN)
    coord = SmartGharCoordinator(hass, client, "pd-1234")
    coord.data = {"info": {"hub_id": "pd-1234", "auth": {"mode": "paired"}}}
    with patch.object(client, "get_info", side_effect=SmartGharInvalidAuth("refused")), \
            pytest.raises(UpdateFailed):
        await coord._async_update_data()
