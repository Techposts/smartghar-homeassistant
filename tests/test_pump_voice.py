"""The pump relay is kept out of Assist, on Home Assistant's own exposure rules."""
from __future__ import annotations

import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_should_expose,
)
from homeassistant.const import CONF_HOST
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.smartghar.const import (
    CONF_CONNECTION,
    CONF_HUB_ID,
    CONF_SERIAL_PORT,
    CONNECTION_USB,
    DOMAIN,
)
from custom_components.smartghar.serial_link import Node

from .conftest import mock_device
from .fixtures import BASE, HOST, HUB_ID, V11_INFO

USB_HUB = "usbhub01"
WIFI_UID = f"smartghar_{HUB_ID}_switch_1_relay"
USB_UID = f"{USB_HUB}-node3-relay"


def _node(node_id):
    return Node(node_id=node_id, device_type="switch", name=f"Pump {node_id}", online=True,
                sensors={"relay": {"unit": "", "value": 0}})


@pytest.fixture
def link():
    fake = MagicMock()
    fake.info = SimpleNamespace(device_id=USB_HUB, fw="1", model="Stick", transports=[],
                                max_nodes=8)
    fake.nodes = {3: _node(3)}
    fake.start = AsyncMock(return_value=fake.info)
    for name in ("refresh_nodes", "ping", "close"):
        setattr(fake, name, AsyncMock())
    fake._writer.is_closing.return_value = False
    base = "custom_components.smartghar.serial_coordinator."
    with patch(f"{base}SerialCoordinatorLink.open", AsyncMock(return_value=fake)), patch(
        f"{base}SmartGharSerialCoordinator._preimport_serial"
    ):
        yield fake


@pytest.fixture(params=["wifi", "usb"])
def pump(request, hass, aioclient_mock, link):
    """(unique id of the relay, function that sets the hub up) for both hub kinds."""
    if request.param == "wifi":
        info = {**copy.deepcopy(V11_INFO), "product": "tanksync", "capabilities": []}
        mock_device(aioclient_mock, info, {"devices": []})
        aioclient_mock.clear_requests()
        # Registered first, so it answers instead of the helper's "no switches" 404.
        aioclient_mock.get(f"{BASE}/api/switches", json={"switches": [
            {"address": 1, "name": "Borewell", "relay_on": False, "state": "online"}]})
        with patch.object(aioclient_mock, "clear_requests"):
            mock_device(aioclient_mock, info, {"devices": []})
        uid, data = WIFI_UID, {CONF_HOST: HOST, CONF_HUB_ID: HUB_ID}
        unique = HUB_ID
    else:
        uid, unique = USB_UID, USB_HUB
        data = {CONF_CONNECTION: CONNECTION_USB, CONF_SERIAL_PORT: "/dev/x", CONF_HUB_ID: USB_HUB}

    async def _setup():
        entry = MockConfigEntry(domain=DOMAIN, unique_id=unique, data=data)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return uid, _setup


def _eid(hass, uid):
    entity_id = er.async_get(hass).async_get_entity_id("switch", DOMAIN, uid)
    assert entity_id
    return entity_id


def _exposed(hass, entity_id):
    return async_should_expose(hass, "conversation", entity_id)


async def test_home_assistant_would_expose_the_pump(hass):
    """The premise: a plain switch is exposed to Assist by default."""
    ent = er.async_get(hass).async_get_or_create("switch", "demo", "x")
    assert _exposed(hass, ent.entity_id)


async def test_fresh_install_hidden_before_the_first_state(hass, pump):
    uid, setup = pump
    seen = []

    def _on_state(event):
        if event.data["entity_id"].startswith("switch.") and event.data["old_state"] is None:
            seen.append(_exposed(hass, event.data["entity_id"]))

    hass.bus.async_listen("state_changed", _on_state)
    entry = await setup()
    assert seen == [False]
    assert not _exposed(hass, _eid(hass, uid))
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_update_takes_it_out_once_and_respects_the_owner(hass, pump, hass_storage):
    uid, setup = pump
    old = er.async_get(hass).async_get_or_create("switch", DOMAIN, uid)
    assert _exposed(hass, old.entity_id)  # what every earlier version left behind

    entry = await setup()
    assert not _exposed(hass, old.entity_id)
    # The same record 0.15 reads, so that update does not undo the owner's choice.
    assert hass_storage["smartghar.pump_voice"]["data"]["pumps"][uid]["was_exposed"] is True

    async_expose_entity(hass, "conversation", old.entity_id, True)
    for restart in (False, True):
        if restart:
            hass.data.pop("smartghar_pump_voice")  # read back from disk
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert _exposed(hass, old.entity_id)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage["smartghar.pump_voice"]["data"]["pumps"] == {}


async def test_pump_paired_later_on_a_usb_hub(hass, link):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USB_HUB, data={
        CONF_CONNECTION: CONNECTION_USB, CONF_SERIAL_PORT: "/dev/x", CONF_HUB_ID: USB_HUB})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    link.nodes[4] = _node(4)
    link.on_node(link.nodes[4])
    await hass.async_block_till_done()
    assert not _exposed(hass, _eid(hass, f"{USB_HUB}-node4-relay"))
    assert await hass.config_entries.async_unload(entry.entry_id)
