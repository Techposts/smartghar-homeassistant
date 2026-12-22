"""Lap G1: pairing with a PixelDisplay that asks for it. Mocked at the HTTP layer; no real display was used.
The fixtures are hand-made from the firmware's pd_auth.c replies (documented), not recorded. The token is a made-up value."""
from __future__ import annotations

import logging

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.smartghar.api import SmartGharHubClient
from custom_components.smartghar.const import CONF_LOCAL_TOKEN, DOMAIN
from custom_components.smartghar.coordinator import SmartGharCoordinator  # noqa: F401  (import check)
from custom_components.smartghar.diagnostics import REDACT_KEYS
from custom_components.smartghar.display_schema import app_choices

from .fixtures import BASE, HOST

TOKEN = "ab" * 32
INFO = {"hub_id": "pd-1234", "hub_name": "Desk display", "auth": {"mode": "paired", "read": False}}


async def _start(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/v1/info", json=INFO)
    aioclient_mock.post(f"{BASE}/api/v1/auth/pair/start", json={"ok": True, "expires_s": 120, "shown_on": "panel"})
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "lan"})
    return await hass.config_entries.flow.async_configure(r["flow_id"], {"host": HOST})


async def test_pair_flow_trades_the_panel_code_for_a_token(hass, aioclient_mock, caplog):
    caplog.set_level(logging.DEBUG)
    r = await _start(hass, aioclient_mock)
    assert r["type"] == FlowResultType.FORM and r["step_id"] == "pair"
    assert [c for c in aioclient_mock.mock_calls if c[0] == "POST" and str(c[1]).endswith("/auth/pair/start")], "the first view asks the display to show a code"
    aioclient_mock.post(f"{BASE}/api/v1/auth/pair", json={"token": TOKEN, "id": 1, "name": "Home Assistant", "shown_once": True})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"code": "123456"})
    assert r["type"] == FlowResultType.CREATE_ENTRY
    assert r["data"][CONF_LOCAL_TOKEN] == TOKEN
    body = [c[2] for c in aioclient_mock.mock_calls if c[0] == "POST" and str(c[1]).endswith("/auth/pair")][0]
    assert body == {"code": "123456", "name": "Home Assistant"}
    assert TOKEN not in caplog.text and "123456" not in caplog.text, "neither the token nor the code is logged"
    assert CONF_LOCAL_TOKEN in REDACT_KEYS, "diagnostics redact the token"


@pytest.mark.parametrize(("error", "status", "key"), [("wrong_code", 403, "wrong_code"), ("pair_locked", 429, "pair_locked"), ("no_code", 409, "no_code"), ("code_expired", 409, "code_expired"), ("clients_full", 409, "clients_full")])
async def test_pair_flow_errors_are_shown_and_nothing_is_stored(hass, aioclient_mock, error, status, key):
    r = await _start(hass, aioclient_mock)
    aioclient_mock.post(f"{BASE}/api/v1/auth/pair", status=status, json={"error": error})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"code": "000000"})
    assert r["type"] == FlowResultType.FORM and r["errors"]["base"] == key
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_open_display_needs_no_pairing(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/v1/info", json={**INFO, "auth": {"mode": "open", "read": False}})
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "lan"})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": HOST})
    assert r["type"] == FlowResultType.CREATE_ENTRY and CONF_LOCAL_TOKEN not in r["data"]


async def test_client_sends_the_bearer_token_and_keeps_it_out_of_errors(hass, aioclient_mock):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from custom_components.smartghar.api import SmartGharInvalidAuth

    client = SmartGharHubClient(HOST, session=async_get_clientsession(hass), token=TOKEN)
    aioclient_mock.post(f"{BASE}/api/v1/push", json={"ok": True})
    await client._post("/api/v1/push", {"slot": "x", "value": 1})
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == f"Bearer {TOKEN}"
    aioclient_mock.post(f"{BASE}/api/v1/devices/1/command", status=401, json={"error": "unauthorized"})
    with pytest.raises(SmartGharInvalidAuth) as exc:
        await client._post("/api/v1/devices/1/command", {"cmd": "clear"})
    assert TOKEN not in str(exc.value)


async def test_a_401_on_the_poll_starts_reauthentication(hass, aioclient_mock):
    from unittest.mock import patch

    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from custom_components.smartghar.api import SmartGharInvalidAuth
    aioclient_mock.get(f"{BASE}/api/v1/info", json=INFO)  # the tokenless probe: this display pairs (0.15 review C1)
    client = SmartGharHubClient(HOST, session=async_get_clientsession(hass), token=TOKEN)
    coord = SmartGharCoordinator(hass, client, "pd-1234")
    with patch.object(client, "get_info", side_effect=SmartGharInvalidAuth("refused")), pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()


def test_cards_are_not_offered_in_the_options_form():
    known = {"card": {"id": "card", "params": [{"k": "template", "t": "enum", "e": ["hero"]}]}, "timer": {"id": "timer", "params": [{"k": "duration_s", "t": "int", "r": [1, 86400]}]}}
    apps = {"rev": 3, "apps": [{"id": "k1", "type": "card"}, {"id": "t1", "type": "timer"}]}
    assert app_choices(apps, known) == {"t1": "t1 (timer)"}
