"""Auvra voice: settings entities, writes, satellite gate and the stock-Wyoming repair."""
from __future__ import annotations

from datetime import datetime, time
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.smartghar import voice_logic as vl
from custom_components.smartghar.const import DOMAIN
from custom_components.smartghar.voice_migration import find_stock_wyoming

from .conftest import calls
from .fixtures import HOST, V12_INFO, v12_devices

VOICE = {
    "mic": True, "enabled": True, "muted": False, "state": "idle",
    "ha_connected": False, "duck_db": 12, "wake_sens": "normal",
    "advertise": True, "tone": True, "tone_style": "A", "follow_up": "off",
}


def _state(**over):
    return {"voice": {**VOICE, **over}}


@pytest.fixture(autouse=True)
def _expose_nothing_by_default(hass, core_loaded):
    """So a test sees what voice-ready itself does, not HA's per-domain defaults."""
    hass.data["homeassistant.exposed_entities"].async_set_expose_new_entities("conversation", False)


def _eid(hass, platform, suffix):
    reg = er.async_get(hass)
    for e in reg.entities.values():
        if e.platform == DOMAIN and e.domain == platform and e.unique_id.endswith(f"_voice_{suffix}"):
            return e.entity_id
    return None


# ---------------------------------------------------------------- pure logic

def test_voice_supported_needs_mic():
    assert vl.voice_supported({"mic": True})
    assert not vl.voice_supported({"mic": False})
    assert not vl.voice_supported({})
    assert not vl.voice_supported(None)


def test_voice_port_default_and_reported():
    assert vl.voice_port({}) == 10700
    assert vl.voice_port({"port": 10800}) == 10800
    assert vl.voice_port({"port": "x"}) == 10700
    assert vl.voice_port({"port": True}) == 10700


def test_local_phrase_is_local_not_utc():
    ist = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 11, 25, 9, 0, tzinfo=ist)
    when = datetime(2026, 11, 25, 2, 30, tzinfo=ZoneInfo("UTC")).astimezone(ist)
    assert vl.local_phrase(when, now) == "today at 8:00 AM"
    assert vl.local_phrase(datetime(2026, 11, 24, 18, 40, tzinfo=ist), now) == "yesterday at 6:40 PM"
    assert vl.local_phrase(datetime(2026, 11, 23, 19, 5, tzinfo=ist), now) == "Mon 23 Nov at 7:05 PM"
    assert vl.local_phrase(datetime(2026, 11, 26, 0, 5, tzinfo=ist), now) == "tomorrow at 12:05 AM"


def test_arrival_times():
    assert vl.parse_arrival_times("18:00, 06:30; bad, 25:99x") == [time(6, 30), time(18, 0)]
    ist = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 11, 25, 19, 0, tzinfo=ist)
    nxt = vl.next_arrival([time(6, 30), time(18, 0)], now)
    assert nxt == datetime(2026, 11, 26, 6, 30, tzinfo=ist)
    assert vl.next_arrival([], now) is None


def test_aliases_single_vs_many_tanks():
    assert "water level" in vl.level_aliases("Main", single=True)
    assert "water level" not in vl.level_aliases("Main", single=False)
    assert vl.speaker_aliases("Auvra Bedroom")[:3] == ["Auvra Bedroom", "speaker", "स्पीकर"]
    assert "Auvra" in vl.speaker_aliases("Auvra Bedroom")
    assert vl.dedupe_aliases(["Speaker"], ["speaker", "Auvra"]) == ["Auvra"]


# ----------------------------------------------------------------- entities

async def test_no_voice_entities_without_voice_block(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices())
    assert _eid(hass, "switch", "mic_mute") is None
    assert _eid(hass, "assist_satellite", "satellite") is None


async def test_voice_entities_and_writes(hass, setup_auvra, aioclient_mock):
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    mute = _eid(hass, "switch", "mic_mute")
    assert mute and hass.states.get(mute).state == "off"
    assert _eid(hass, "switch", "voice_aec") is None  # firmware has no aec key
    follow = hass.states.get(_eid(hass, "select", "follow_up"))
    assert follow.state == "off"
    assert hass.states.get(_eid(hass, "number", "duck_db")).state == "12.0"

    await hass.services.async_call("switch", "turn_on", {"entity_id": mute}, blocking=True)
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": _eid(hass, "select", "tone_style"), "option": "C"}, blocking=True,
    )
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": _eid(hass, "number", "duck_db"), "value": 20}, blocking=True,
    )
    assert calls(aioclient_mock, "POST", "/api/set") == [
        {"wyoming_advertise": False},  # setup: stop stock Wyoming discovery
        {"mic_mute": True}, {"voice_tone_style": "C"}, {"duck_db": 20},
    ]


async def test_wake_word_select_from_unit_list(hass, setup_auvra, aioclient_mock):
    words = [{"id": "jarvis", "phrase": "Hey Jarvis"}, {"id": "hey_auvra", "phrase": "Hey Auvra (beta)"}]
    await setup_auvra(V12_INFO, v12_devices(), state=_state(wake_word="jarvis", wake_words=words))
    eid = _eid(hass, "select", "wake_word")
    assert eid and hass.states.get(eid).state == "jarvis"
    assert hass.states.get(eid).attributes["options"] == ["jarvis", "hey_auvra"]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": eid, "option": "hey_auvra"}, blocking=True
    )
    assert {"wake_word": "hey_auvra"} in calls(aioclient_mock, "POST", "/api/set")


async def test_no_wake_word_select_on_older_firmware(hass, setup_auvra):
    # Older firmware reports `wake_word` as the phrase and has no list: no select.
    await setup_auvra(V12_INFO, v12_devices(), state=_state(wake_word="Jarvis"))
    assert _eid(hass, "select", "wake_word") is None


async def test_optional_aec_appears_when_reported(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices(), state=_state(aec=False))
    assert _eid(hass, "switch", "voice_aec")


async def test_rejected_key_raises(hass, setup_auvra, aioclient_mock):
    from homeassistant.exceptions import HomeAssistantError

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    with patch(
        "custom_components.smartghar.api.SmartGharHubClient.set_keys",
        return_value={"ok": False, "rejected": ["mic_mute"]},
    ), pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": _eid(hass, "switch", "mic_mute")}, blocking=True
        )


async def test_on_the_auvra_device(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    reg = er.async_get(hass)
    mute = reg.async_get(_eid(hass, "switch", "mic_mute"))
    sat = reg.async_get(_eid(hass, "assist_satellite", "satellite"))
    media = next(e for e in reg.entities.values() if e.domain == "media_player")
    assert mute.device_id == sat.device_id == media.device_id


# --------------------------------------------------------- stock wyoming gate

def _stock(hass, host=HOST, port=10700, title="Auvra Bedroom", **kw):
    e = MockConfigEntry(domain="wyoming", title=title, data={"host": host, "port": port}, **kw)
    e.add_to_hass(hass)
    return e


async def test_find_stock_wyoming_matches(hass):
    a = _stock(hass)
    _stock(hass, host="1.2.3.4", title="Other", port=10700)
    _stock(hass, port=10300)  # a different port: another satellite
    off = _stock(hass, disabled_by=__import__("homeassistant.config_entries", fromlist=["x"]).ConfigEntryDisabler.USER)
    found = find_stock_wyoming(hass, HOST, 10700, "Auvra Bedroom")
    assert found == [a]
    assert off not in found


async def test_conflict_raises_repair_and_blocks_satellite(hass, setup_auvra):
    stock = _stock(hass)
    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"stock_wyoming_{entry.entry_id}")
    assert issue and issue.is_fixable
    # never auto-deleted
    assert hass.config_entries.async_get_entry(stock.entry_id) is not None
    sat = hass.states.get(_eid(hass, "assist_satellite", "satellite"))
    assert sat.state == "unavailable"


async def test_repair_flow_removes_only_on_confirm(hass, setup_auvra):
    from custom_components.smartghar.repairs import async_create_fix_flow

    stock = _stock(hass)
    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    iid = f"stock_wyoming_{entry.entry_id}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, iid)
    flow = await async_create_fix_flow(hass, iid, issue.data)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["type"] == "form"
    assert hass.config_entries.async_get_entry(stock.entry_id) is not None
    done = await flow.async_step_confirm({})
    assert done["type"] == "create_entry"
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(stock.entry_id) is None
    assert ir.async_get(hass).async_get_issue(DOMAIN, iid) is None


# ------------------------------------------------------------- advertising

async def test_advertise_turned_off_once_and_restored_on_untick(hass, setup_auvra, aioclient_mock):
    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    assert calls(aioclient_mock, "POST", "/api/set") == [{"wyoming_advertise": False}]

    # untick "Voice assistant in this integration": advertising is given back
    hass.config_entries.async_update_entry(
        entry, options={"voice_satellite": False}
    )
    await hass.async_block_till_done()
    assert calls(aioclient_mock, "POST", "/api/set")[-1] == {"wyoming_advertise": True}


async def test_advertise_left_alone_when_already_off(hass, setup_auvra, aioclient_mock):
    await setup_auvra(V12_INFO, v12_devices(), state=_state(advertise=False))
    assert calls(aioclient_mock, "POST", "/api/set") == []


# -------------------------------------------------------------- voice-ready

def _speaker_entity(hass):
    reg = er.async_get(hass)
    return next(e for e in reg.entities.values() if e.domain == "media_player")


async def test_voice_ready_exposes_speaker_with_aliases(hass, setup_auvra):
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    ent = _speaker_entity(hass)
    assert async_should_expose(hass, "conversation", ent.entity_id)
    assert {"speaker", "Auvra", "Auvra Bedroom"} <= set(ent.aliases)


async def test_voice_ready_never_exposes_settings(hass, setup_auvra):
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    assert not async_should_expose(hass, "conversation", _eid(hass, "switch", "mic_mute"))


async def test_voice_ready_untick_reverts_and_keeps_user_aliases(hass, setup_auvra):
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    reg = er.async_get(hass)
    eid = _speaker_entity(hass).entity_id
    reg.async_update_entity(eid, aliases=set(reg.async_get(eid).aliases) | {"my box"})

    hass.config_entries.async_update_entry(entry, options={"voice_ready": False})
    await hass.async_block_till_done()

    ent = reg.async_get(eid)
    assert not async_should_expose(hass, "conversation", eid)
    assert {a for a in ent.aliases if isinstance(a, str)} == {"my box"}


async def test_voice_ready_off_from_the_start_touches_nothing(hass, setup_auvra):
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    await setup_auvra(V12_INFO, v12_devices(), state=_state(), options={"voice_ready": False})
    ent = _speaker_entity(hass)
    assert not async_should_expose(hass, "conversation", ent.entity_id)
    assert not [a for a in ent.aliases if isinstance(a, str)]


async def test_user_unexpose_survives_reload(hass, setup_auvra):
    from homeassistant.components.homeassistant.exposed_entities import (
        async_expose_entity,
        async_should_expose,
    )

    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    eid = _speaker_entity(hass).entity_id
    async_expose_entity(hass, "conversation", eid, False)  # the user's choice
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not async_should_expose(hass, "conversation", eid)


async def test_removal_reverts_and_restores_advertise(hass, setup_auvra, aioclient_mock):
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    eid = _speaker_entity(hass).entity_id
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not async_should_expose(hass, "conversation", eid)
    assert calls(aioclient_mock, "POST", "/api/set")[-1] == {"wyoming_advertise": True}


# ------------------------------------------------------------- options flow

async def test_options_flow_defaults_on(hass, setup_auvra):
    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    keys = {str(k): k.default() for k in result["data_schema"].schema}
    assert keys == {"voice_ready": True, "voice_satellite": True}
    done = await hass.config_entries.options.async_configure(
        result["flow_id"], {"voice_ready": False, "voice_satellite": True}
    )
    assert done["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options["voice_ready"] is False


async def test_default_exposed_settings_are_hidden_from_assist(hass, setup_auvra):
    """HA exposes switches by default; the mic mute must not be voice-controllable."""
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    hass.data["homeassistant.exposed_entities"].async_set_expose_new_entities("conversation", True)
    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state())
    mute = _eid(hass, "switch", "mic_mute")
    assert not async_should_expose(hass, "conversation", mute)
    assert async_should_expose(hass, "conversation", _speaker_entity(hass).entity_id)
    # untick: back to HA's default for them
    hass.config_entries.async_update_entry(entry, options={"voice_ready": False})
    await hass.async_block_till_done()
    assert async_should_expose(hass, "conversation", mute)


# ---------------------------------------------------------------- satellite

def _satellite(hass):
    from homeassistant.components.assist_satellite import DOMAIN as AS_DOMAIN

    return hass.data[AS_DOMAIN].get_entity(_eid(hass, "assist_satellite", "satellite"))


class _FakeClient:
    def __init__(self):
        self.events = []

    async def write_event(self, event):
        self.events.append(event)


async def test_satellite_is_available_when_voice_on(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    assert hass.states.get(_eid(hass, "assist_satellite", "satellite")).state == "idle"


async def test_satellite_unavailable_when_voice_off(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices(), state=_state(enabled=False))
    assert hass.states.get(_eid(hass, "assist_satellite", "satellite")).state == "unavailable"


async def test_satellite_option_off_means_no_satellite(hass, setup_auvra):
    await setup_auvra(
        V12_INFO, v12_devices(), state=_state(), options={"voice_satellite": False}
    )
    assert _eid(hass, "assist_satellite", "satellite") is None
    assert _eid(hass, "select", "pipeline") is None
    assert _eid(hass, "switch", "mic_mute")  # settings entities stay


async def test_pipeline_events_become_wyoming_events(hass, setup_auvra):
    from homeassistant.components.assist_pipeline import PipelineEvent, PipelineEventType

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    sat._client = _FakeClient()
    sat.on_pipeline_event(PipelineEvent(PipelineEventType.STT_START, {"metadata": {"language": "en"}}))
    sat.on_pipeline_event(PipelineEvent(PipelineEventType.STT_VAD_START, {"timestamp": 100}))
    sat.on_pipeline_event(PipelineEvent(PipelineEventType.STT_VAD_END, {"timestamp": 900}))
    sat.on_pipeline_event(PipelineEvent(PipelineEventType.STT_END, {"stt_output": {"text": "tank level"}}))
    await hass.async_block_till_done()
    assert [e.type for e in sat._client.events] == [
        "transcribe", "voice-started", "voice-stopped", "transcript",
    ]
    assert sat._client.events[3].data["text"] == "tank level"


async def test_timer_events_are_forwarded(hass, setup_auvra):
    from unittest.mock import MagicMock

    from homeassistant.components import intent

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    sat._client = _FakeClient()
    timer = MagicMock(id="t1", seconds=300, is_active=True, start_hours=None,
                      start_minutes=5, start_seconds=None)
    timer.name = "tea"
    for kind in (intent.TimerEventType.STARTED, intent.TimerEventType.UPDATED,
                 intent.TimerEventType.CANCELLED, intent.TimerEventType.FINISHED):
        sat._handle_timer(kind, timer)
    await hass.async_block_till_done()
    assert [e.type for e in sat._client.events] == [
        "timer-started", "timer-updated", "timer-cancelled", "timer-finished",
    ]


async def test_timer_handler_registered_for_the_auvra_device(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    with patch(
        "custom_components.smartghar.assist_satellite.intent.async_register_timer_handler",
        return_value=lambda: None,
    ) as reg:
        sat._register_timer_handler()
    assert reg.call_args.args[1] == sat.registry_entry.device_id


@pytest.mark.real_satellite
async def test_satellite_connects_and_speaks_wyoming(hass, setup_auvra, socket_enabled):
    """A fake Wyoming satellite on localhost sees run-satellite, then describe."""
    import asyncio
    from unittest.mock import PropertyMock

    from wyoming.event import async_read_event

    seen: list[str] = []
    got_two = asyncio.Event()

    async def handle(reader, writer):
        while len(seen) < 2:
            ev = await async_read_event(reader)
            if ev is None:
                break
            seen.append(ev.type)
        got_two.set()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    with patch(
        "custom_components.smartghar.assist_satellite.SmartGharAssistSatellite._host",
        new_callable=PropertyMock, return_value="127.0.0.1",
    ):
        await setup_auvra(V12_INFO, v12_devices(), state=_state(port=port))
        await asyncio.wait_for(got_two.wait(), 5)
        await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
        await hass.async_block_till_done()
    server.close()
    assert seen == ["run-satellite", "describe"]


async def test_stock_wyoming_follows_the_unit_to_a_new_address(hass, setup_auvra):
    """HA core never rewrites a Wyoming host after an IP change: we repoint it (17 Dec 2026)."""
    from unittest.mock import AsyncMock

    from custom_components.smartghar.voice_migration import find_stock_wyoming as find

    stale = _stock(
        hass, host="192.168.0.189", title="Some renamed satellite",
        unique_id="auvra-0848._wyoming._tcp.local._Renamed",
    )
    other = _stock(hass, host="192.168.0.50", title="Other room",
                   unique_id="auvra-9999._wyoming._tcp.local._Other")
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        await setup_auvra(V12_INFO, v12_devices(), state=_state())
        await hass.async_block_till_done()
    assert stale.data["host"] == HOST          # followed
    assert other.data["host"] == "192.168.0.50"  # another unit: untouched
    assert stale.entry_id in [c.args[0] for c in reload.await_args_list]
    assert find(hass, HOST, 10700, "", "auvra_b81f3fd80848") == [stale]


async def test_two_same_named_auvras_never_claim_each_others_stock_entry(hass):
    """0.15 review V4: the name alone never claims or repoints; the mDNS instance or host decides."""
    from unittest.mock import AsyncMock

    from custom_components.smartghar.voice_migration import async_sync_stock_wyoming

    a = MockConfigEntry(domain=DOMAIN, title="Auvra", data={})
    b = MockConfigEntry(domain=DOMAIN, title="Auvra", data={})
    a.add_to_hass(hass)
    b.add_to_hass(hass)
    stock_b = _stock(hass, host="192.168.0.51", title="Auvra",
                     unique_id="auvra-2222._wyoming._tcp.local._Auvra")
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        for _ in range(3):
            conflict_a = async_sync_stock_wyoming(hass, a, "192.168.0.50", 10700, "Auvra", "auvra_aaaaaaaa1111")
            conflict_b = async_sync_stock_wyoming(hass, b, "192.168.0.51", 10700, "Auvra", "auvra_bbbbbbbb2222")
            await hass.async_block_till_done()
    assert stock_b.data["host"] == "192.168.0.51"
    assert reload.await_count == 0
    assert conflict_a is False
    assert conflict_b is True


async def test_stock_entry_without_instance_matches_on_host_only(hass):
    """A hand-added stock entry (no mDNS instance) is this unit's only if it points at its address."""
    _stock(hass, host="192.168.0.77", title="Auvra Bedroom", unique_id=None)
    assert find_stock_wyoming(hass, HOST, 10700, "Auvra Bedroom", "auvra_b81f3fd80848") == []
    here = _stock(hass, title="Kitchen", unique_id=None)
    assert find_stock_wyoming(hass, HOST, 10700, "Auvra Bedroom", "auvra_b81f3fd80848") == [here]


async def test_another_units_stock_entry_at_our_address_is_not_claimed(hass):
    """V4: after an address swap, unit B's stock entry (its own instance) at A's IP is not A's."""
    from unittest.mock import AsyncMock

    from custom_components.smartghar.voice_migration import async_sync_stock_wyoming

    a = MockConfigEntry(domain=DOMAIN, title="Auvra", data={})
    a.add_to_hass(hass)
    stock_b = _stock(hass, host="192.168.0.50", title="Auvra",
                     unique_id="auvra-2222._wyoming._tcp.local._Auvra")
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        conflict = async_sync_stock_wyoming(hass, a, "192.168.0.50", 10700, "Auvra", "auvra_aaaaaaaa1111")
        await hass.async_block_till_done()
    assert conflict is False
    assert reload.await_count == 0
    assert stock_b.data["host"] == "192.168.0.50"
