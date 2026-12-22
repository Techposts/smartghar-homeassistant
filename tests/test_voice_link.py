"""0.15 review V1-V5: the satellite's connection loop on a dropped link and on teardown.

The fake client below plays a satellite that starts an utterance and then drops the
link; the fake pipeline records whether the cut-off utterance reached the intent stage.
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.components.assist_pipeline import PipelineEvent, PipelineEventType
from homeassistant.components.assist_satellite.entity import AssistSatelliteState
from wyoming.audio import AudioChunk
from wyoming.pipeline import PipelineStage, RunPipeline

from .fixtures import V12_INFO, v12_devices
from .test_voice import _FakeClient, _satellite, _state

_PIPELINE = "homeassistant.components.assist_satellite.entity.async_pipeline_from_audio_stream"


class _DroppingClient(_FakeClient):
    """Sends RunPipeline and one audio chunk, then the link drops (read gives None)."""

    def __init__(self, events):
        super().__init__()
        self._reads = list(events)
        self.disconnected = False

    async def read_event(self):
        await asyncio.sleep(0)
        return self._reads.pop(0) if self._reads else None

    async def disconnect(self):
        self.disconnected = True


def _utterance():
    return [
        RunPipeline(start_stage=PipelineStage.ASR, end_stage=PipelineStage.TTS).event(),
        AudioChunk(rate=16000, width=2, channels=1, audio=b"\0" * 2048).event(),
    ]


def _fake_pipeline(intent_ran: list):
    async def run(hass, *, stt_stream, event_callback, **_kw):
        event_callback(PipelineEvent(PipelineEventType.STT_START, {"metadata": {"language": "en"}}))
        async for _chunk in stt_stream:
            pass
        # The audio stream ended normally: a real pipeline would transcribe it now
        # and run the intent on whatever was heard.
        intent_ran.append(True)
        event_callback(PipelineEvent(PipelineEventType.RUN_END))
    return run


async def _run_once(hass, sat, client):
    async def connect():
        sat._client = client

    async def restart():
        sat.is_running = False

    sat.is_running = True
    with patch.object(sat, "_connect", connect), patch.object(sat, "on_restart", restart):
        await asyncio.wait_for(sat.run(), 5)
    await hass.async_block_till_done()


async def test_dropped_link_mid_utterance_runs_no_command(hass, setup_auvra):
    """V1: a link cut mid-utterance cancels the run; the partial audio is never handled."""
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    intent_ran: list = []
    with patch(_PIPELINE, _fake_pipeline(intent_ran)):
        await _run_once(hass, sat, _DroppingClient(_utterance()))
        for _ in range(5):
            await asyncio.sleep(0)
        await hass.async_block_till_done()
    assert intent_ran == []
    assert sat._is_pipeline_running is False


async def test_dropped_link_while_responding_returns_to_idle(hass, setup_auvra):
    """V2: TTS started, then the link dropped: the state does not stick on responding."""
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    sat._internal_on_pipeline_event(PipelineEvent(PipelineEventType.TTS_START, {"tts_input": "hi"}))
    assert sat.state == AssistSatelliteState.RESPONDING
    sat._client = None  # the link is gone
    sat._internal_on_pipeline_event(PipelineEvent(PipelineEventType.TTS_END, {"tts_output": {"token": "x"}}))
    sat._internal_on_pipeline_event(PipelineEvent(PipelineEventType.RUN_END))
    await hass.async_block_till_done()
    assert sat.state == AssistSatelliteState.IDLE


async def test_disconnect_in_run_clears_responding(hass, setup_auvra):
    """V2: the error path of run() finishes a response that was playing."""
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    sat._internal_on_pipeline_event(PipelineEvent(PipelineEventType.TTS_START, {"tts_input": "hi"}))
    await _run_once(hass, sat, _DroppingClient([]))
    assert sat.state == AssistSatelliteState.IDLE


async def test_stop_cancels_a_running_utterance(hass, setup_auvra):
    """V1 on teardown: stopping the satellite (unload, conflict) never runs the partial command."""
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    intent_ran: list = []
    with patch(_PIPELINE, _fake_pipeline(intent_ran)):
        sat._client = _FakeClient()
        sat._run_pipeline_once(RunPipeline(start_stage=PipelineStage.ASR, end_stage=PipelineStage.TTS))
        sat._audio_queue.put_nowait(b"\0" * 2048)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        sat.stop_satellite()
        await hass.async_block_till_done()
    assert intent_ran == []


@pytest.mark.real_satellite
async def test_unload_sends_pause_before_closing(hass, setup_auvra, socket_enabled):
    """V5: on unload the satellite is told to pause (as core does), then the socket closes."""
    from unittest.mock import PropertyMock

    from wyoming.event import async_read_event

    seen: list[str] = []
    closed = asyncio.Event()
    two = asyncio.Event()

    async def handle(reader, writer):
        while True:
            ev = await async_read_event(reader)
            if ev is None:
                break
            seen.append(ev.type)
            if len(seen) >= 2:
                two.set()
        closed.set()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    with patch(
        "custom_components.smartghar.assist_satellite.SmartGharAssistSatellite._host",
        new_callable=PropertyMock, return_value="127.0.0.1",
    ):
        entry = await setup_auvra(V12_INFO, v12_devices(), state=_state(port=port))
        await asyncio.wait_for(two.wait(), 5)
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await asyncio.wait_for(closed.wait(), 10)
    server.close()
    assert "pause-satellite" in seen
    assert seen[-1] == "pause-satellite"


# --------------------------------------------------- V3: availability + Voice link

_NOW = "custom_components.smartghar.assist_satellite._now"


def _sat_state(hass, sat):
    return hass.states.get(sat.entity_id).state


async def test_satellite_unavailable_when_the_voice_link_stays_down(hass, setup_auvra):
    """V3: HTTP up but the voice port refused: idle during the grace period, then unavailable."""
    import time

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    assert _sat_state(hass, sat) == "idle"  # start-up grace
    with patch(_NOW, return_value=time.monotonic() + 120):
        sat.async_write_ha_state()
        assert _sat_state(hass, sat) == "unavailable"


async def test_brief_reconnect_does_not_flap(hass, setup_auvra):
    """V3: connected, a drop, back within the grace period: the entity never goes unavailable."""
    import time

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    sat = _satellite(hass)
    seen: list[str] = []
    hass.bus.async_listen(
        "state_changed",
        lambda ev: ev.data["entity_id"] == sat.entity_id and seen.append(ev.data["new_state"].state),
    )
    base = time.monotonic() + 120  # well past the start-up grace
    with patch(_NOW, return_value=base):
        sat._set_link(True)
    with patch(_NOW, return_value=base + 1):
        sat._set_link(False)
    with patch(_NOW, return_value=base + 15):
        sat.async_write_ha_state()
        sat._set_link(True)
    await hass.async_block_till_done()
    assert "unavailable" not in seen
    with patch(_NOW, return_value=base + 20):
        sat._set_link(False)
    with patch(_NOW, return_value=base + 200):
        sat.async_write_ha_state()
        await hass.async_block_till_done()
    assert _sat_state(hass, sat) == "unavailable"


async def test_voice_link_sensor_follows_the_satellite(hass, setup_auvra):
    from homeassistant.helpers import entity_registry as er

    from custom_components.smartghar.const import DOMAIN

    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id("binary_sensor", DOMAIN, "smartghar_auvra_b81f3fd80848_voice_link")
    assert eid
    ent = reg.async_get(eid)
    assert ent.entity_category == "diagnostic"
    st = hass.states.get(eid)
    assert st.attributes["device_class"] == "connectivity"
    assert st.attributes["friendly_name"].endswith("Voice link")
    assert st.state == "off"
    sat = _satellite(hass)
    assert ent.device_id == sat.registry_entry.device_id
    sat._set_link(True)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "on"
    sat._set_link(False)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "off"


async def test_voice_link_sensor_uses_the_unit_when_no_satellite_runs(hass, setup_auvra):
    """Satellite option off (a stock Wyoming client drives the unit): the unit's own flag."""
    await setup_auvra(
        V12_INFO, v12_devices(), state=_state(ha_connected=True), options={"voice_satellite": False}
    )
    from homeassistant.helpers import entity_registry as er

    from custom_components.smartghar.const import DOMAIN

    eid = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, "smartghar_auvra_b81f3fd80848_voice_link"
    )
    assert hass.states.get(eid).state == "on"


async def test_no_voice_link_sensor_without_voice(hass, setup_auvra):
    from homeassistant.helpers import entity_registry as er

    from custom_components.smartghar.const import DOMAIN

    await setup_auvra(V12_INFO, v12_devices())
    assert er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, "smartghar_auvra_b81f3fd80848_voice_link"
    ) is None


def test_voice_link_is_named_in_english_and_hindi():
    import json
    from pathlib import Path

    root = Path(__file__).parents[1] / "custom_components" / "smartghar"
    for f in ("strings.json", "translations/en.json", "translations/hi.json"):
        names = json.loads((root / f).read_text())["entity"]["binary_sensor"]
        assert names["voice_link"]["name"], f
