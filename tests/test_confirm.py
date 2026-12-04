"""Auvra press-to-confirm (HTTP 202): parsing, the poll and re-send flow, errors, repairs."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.smartghar import confirm
from custom_components.smartghar.api import (
    CONFIRM_HEADER,
    SmartGharApiError,
    SmartGharConfirmRequired,
    SmartGharHubClient,
)
from custom_components.smartghar.const import DOMAIN

from .fixtures import BASE, HOST, HUB_ID, V12_INFO, v12_devices
from .test_voice import _eid, _state

CID = "a" * 32
PACKAGE = Path(__file__).parent.parent / "custom_components" / "smartghar"


def _pending(action="mic_unmute", resend=True, expires_s=30):
    return {
        "ok": False, "confirm": "press", "confirm_id": CID, "action": action,
        "requester": "192.168.0.10", "resend": resend, "expires_s": expires_s,
    }


def replace_mock(aioclient_mock, method, url, **kwargs):
    """Register a response that wins over the one conftest.mock_device registered."""
    aioclient_mock._mocks = [
        m for m in aioclient_mock._mocks
        if not (m.method == method.lower() and str(m._url) == url)
    ]
    getattr(aioclient_mock, method.lower())(url, **kwargs)


def mock_press(aioclient_mock, polls, *, body=None, after=None):
    """POST /api/set answers 202 until the request carries X-Auvra-Confirm, then `after`.
    GET /api/v1/confirm/<id> answers the `polls` in order (the last one repeats)."""
    body = body or _pending()
    seq = list(polls)

    async def post(method, url, data):
        headers = aioclient_mock.mock_calls[-1][3] or {}
        if CONFIRM_HEADER in headers:
            return AiohttpClientMockResponse(method, url, json=after or {"ok": True, "rejected": []})
        return AiohttpClientMockResponse(method, url, status=202, json=body)

    async def poll(method, url, data):
        item = seq.pop(0) if len(seq) > 1 else seq[0]
        return AiohttpClientMockResponse(method, url, json={"ok": True, **item})

    replace_mock(aioclient_mock, "POST", f"{BASE}/api/set", side_effect=post)
    aioclient_mock.get(f"{BASE}/api/v1/confirm/{CID}", side_effect=poll)


def set_calls(aioclient_mock):
    return [
        (data, headers)
        for (m, url, data, headers) in aioclient_mock.mock_calls
        if m.upper() == "POST" and str(url) == f"{BASE}/api/set"
    ]


@pytest.fixture(autouse=True)
def fast_poll():
    with patch.object(confirm, "POLL_INTERVAL_S", 0):
        yield


@pytest.fixture
def notes():
    with patch.object(confirm, "persistent_notification") as pn:
        yield pn


async def _muted_switch(hass, setup_auvra):
    entry = await setup_auvra(V12_INFO, v12_devices(), state=_state(muted=True))
    return entry, _eid(hass, "switch", "mic_mute")


async def _unmute(hass, entity_id):
    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)


# ---------------------------------------------------------------- api.py

async def test_202_press_is_pending_not_success(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/api/set", status=202, json=_pending("voice_on", resend=False))
    client = SmartGharHubClient(HOST, async_get_clientsession(hass))
    with pytest.raises(SmartGharConfirmRequired) as err:
        await client.set_keys({"voice_enabled": 1})
    p = err.value
    assert isinstance(p, SmartGharApiError)  # unaware callers fail closed
    assert (p.confirm_id, p.action, p.resend, p.expires_s, p.requester) == (
        CID, "voice_on", False, 30, "192.168.0.10",
    )


async def test_unexpected_202_fails_closed(hass, aioclient_mock):
    # Every Auvra 202 is a press-to-confirm; any other 202 is an error, never a result.
    aioclient_mock.post(f"{BASE}/api/set", status=202, json={"ok": True})
    client = SmartGharHubClient(HOST, async_get_clientsession(hass))
    with pytest.raises(SmartGharApiError) as err:
        await client.set_keys({"x": 1})
    assert not isinstance(err.value, SmartGharConfirmRequired)
    assert (err.value.status, err.value.error) == (202, "unexpected_202")


async def test_2xx_stays_success(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/api/set", status=200, json={"ok": True})
    client = SmartGharHubClient(HOST, async_get_clientsession(hass))
    assert await client.set_keys({"x": 1}) == {"ok": True}


def test_field_keys_never_shows_values():
    fields = {"url": "https://cdn.example/a.mp3?sig=SECRET123", "volume": 40}
    text = confirm.field_keys(fields)
    assert text == "url, volume"
    assert "SECRET123" not in text and "40" not in text


async def test_refused_write_message_names_keys_not_values(hass, setup_auvra):
    await setup_auvra(V12_INFO, v12_devices(), state=_state())
    with patch(
        "custom_components.smartghar.api.SmartGharHubClient.set_keys",
        side_effect=SmartGharApiError("HTTP 400 for /api/set: bad", status=400, error="bad"),
    ), pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": _eid(hass, "switch", "mic_mute")}, blocking=True
        )
    msg = str(err.value)
    assert "mic_mute" in msg
    assert "{" not in msg and "True" not in msg and "False" not in msg


async def test_error_fields_are_kept(hass, aioclient_mock):
    aioclient_mock.post(
        f"{BASE}/api/set", status=429, json={"ok": False, "error": "too_soon", "retry_s": 240}
    )
    client = SmartGharHubClient(HOST, async_get_clientsession(hass))
    with pytest.raises(SmartGharApiError) as err:
        await client.set_keys({"mic_mute": False})
    assert (err.value.status, err.value.error, err.value.retry_s) == (429, "too_soon", 240)


# ---------------------------------------------------------------- the flow

async def test_granted_resends_the_identical_request_with_the_header(
    hass, setup_auvra, aioclient_mock, notes
):
    _, mute = await _muted_switch(hass, setup_auvra)
    mock_press(aioclient_mock, [{"state": "waiting"}, {"state": "granted"}])
    await _unmute(hass, mute)

    sent = set_calls(aioclient_mock)[1:]  # the first POST is setup's wyoming_advertise
    assert [d for d, _ in sent] == [{"mic_mute": False}, {"mic_mute": False}]
    assert CONFIRM_HEADER not in (sent[0][1] or {})
    assert sent[1][1][CONFIRM_HEADER] == CID
    # Entity state is the device's, not ours: it did not flip on the write.
    assert hass.states.get(mute).state == "on"
    kwargs = notes.async_create.call_args
    assert "Hold the dial" in kwargs.args[1] and "for 2 seconds" in kwargs.args[1]
    assert "turn the microphone back on" in kwargs.args[1]
    notes.async_dismiss.assert_called_once()


async def test_done_without_resend_finishes_and_never_resends(
    hass, setup_auvra, aioclient_mock, notes
):
    _, mute = await _muted_switch(hass, setup_auvra)
    mock_press(
        aioclient_mock,
        [{"state": "waiting"}, {"state": "granted"}, {"state": "done"}],
        body=_pending("mic_stream", resend=False),
    )
    await _unmute(hass, mute)
    sent = set_calls(aioclient_mock)[1:]
    assert len(sent) == 1 and CONFIRM_HEADER not in (sent[0][1] or {})
    notes.async_dismiss.assert_called_once()


async def test_expired_raises_with_retry_and_never_resends(
    hass, setup_auvra, aioclient_mock, notes
):
    _, mute = await _muted_switch(hass, setup_auvra)
    mock_press(aioclient_mock, [{"state": "waiting"}, {"state": "expired", "retry_s": 300}])
    with pytest.raises(HomeAssistantError) as err:
        await _unmute(hass, mute)
    assert err.value.translation_key == "confirm_expired_retry"
    assert err.value.translation_placeholders["wait"] == "5 min"
    assert len(set_calls(aioclient_mock)[1:]) == 1
    notes.async_dismiss.assert_called_once()


async def test_cancelled_without_retry(hass, setup_auvra, aioclient_mock, notes):
    _, mute = await _muted_switch(hass, setup_auvra)
    mock_press(aioclient_mock, [{"state": "cancelled"}])
    with pytest.raises(HomeAssistantError) as err:
        await _unmute(hass, mute)
    assert err.value.translation_key == "confirm_cancelled"


async def test_429_too_soon_raises_with_wait(hass, setup_auvra, aioclient_mock, notes):
    _, mute = await _muted_switch(hass, setup_auvra)
    replace_mock(
        aioclient_mock, "POST", f"{BASE}/api/set", status=429,
        json={"ok": False, "error": "too_soon", "retry_s": 45},
    )
    with pytest.raises(HomeAssistantError) as err:
        await _unmute(hass, mute)
    assert err.value.translation_key == "confirm_too_soon"
    assert err.value.translation_placeholders["wait"] == "45 s"
    notes.async_create.assert_not_called()


async def test_409_prompt_busy(hass, setup_auvra, aioclient_mock, notes):
    _, mute = await _muted_switch(hass, setup_auvra)
    replace_mock(
        aioclient_mock, "POST", f"{BASE}/api/set", status=409,
        json={"ok": False, "error": "prompt_busy"},
    )
    with pytest.raises(HomeAssistantError) as err:
        await _unmute(hass, mute)
    assert err.value.translation_key == "confirm_busy"


async def test_resend_answering_202_again_does_not_loop(hass, setup_auvra, aioclient_mock, notes):
    _, mute = await _muted_switch(hass, setup_auvra)
    mock_press(aioclient_mock, [{"state": "granted"}])
    replace_mock(aioclient_mock, "POST", f"{BASE}/api/set", status=202, json=_pending())  # always 202
    with pytest.raises(HomeAssistantError) as err:
        await _unmute(hass, mute)
    assert err.value.translation_key == "confirm_failed"
    assert len(set_calls(aioclient_mock)[1:]) == 2  # the request and one re-send


async def test_second_prompt_while_one_waits_is_refused(hass, setup_auvra, aioclient_mock, notes):
    entry, mute = await _muted_switch(hass, setup_auvra)
    mock_press(aioclient_mock, [{"state": "waiting"}])
    await hass.data[DOMAIN][entry.entry_id].confirm_lock.acquire()
    with pytest.raises(HomeAssistantError) as err:
        await _unmute(hass, mute)
    assert err.value.translation_key == "confirm_in_progress"


async def test_unknown_action_falls_back_to_confirm_on_the_speaker(
    hass, setup_auvra, aioclient_mock, notes
):
    _, mute = await _muted_switch(hass, setup_auvra)
    mock_press(aioclient_mock, [{"state": "granted"}], body=_pending("some_future_action"))
    await _unmute(hass, mute)
    assert "Confirm on the speaker" in notes.async_create.call_args.args[1]


# ---------------------------------------------------------------- action names

FIRMWARE_ACTIONS = [
    "factory_reset", "mic_stream", "unsigned_firmware", "voice_on", "voice_peer",
    "mic_unmute", "voice_talk", "firmware_package", "wifi_change", "away_settings",
    "host_alias",
]


@pytest.mark.parametrize("action", FIRMWARE_ACTIONS + ["voice_test_mic"])
def test_every_firmware_action_has_plain_words(action):
    phrase = confirm.action_phrase(action)
    assert phrase and phrase == confirm.EN[confirm.ACTION_TEXT_KEYS[action]]
    msg = confirm.prompt_message("Auvra Bedroom", action)
    assert msg == f"Hold the dial on Auvra Bedroom for 2 seconds to {phrase}."


@pytest.mark.parametrize("action", ["", "nope", "FACTORY_RESET"])
def test_unknown_action_uses_the_fallback(action):
    assert confirm.action_phrase(action) is None
    assert confirm.prompt_message("Auvra Bedroom", action).startswith("Confirm on the speaker")


def test_translations_agree_with_the_code():
    def load(rel):
        return json.loads((PACKAGE / rel).read_text(encoding="utf-8"))

    strings, en, hi = load("strings.json"), load("translations/en.json"), load("translations/hi.json")
    assert strings == en
    assert strings["confirm"] == confirm.EN
    for key in confirm.ACTION_TEXT_KEYS.values():
        assert key in hi["confirm"]
    assert set(hi["confirm"]) == set(en["confirm"])
    assert set(hi["exceptions"]) == set(en["exceptions"])
    for issue in ("bad_host", "confirm_refused"):
        assert set(hi["issues"][issue]) == set(en["issues"][issue])
    # Every error key the flow can raise exists, with the placeholders it passes.
    for key in ("confirm_expired", "confirm_expired_retry", "confirm_cancelled",
                "confirm_cancelled_retry", "confirm_busy", "confirm_too_soon",
                "confirm_too_many", "confirm_in_progress", "confirm_failed"):
        assert key in en["exceptions"]


def test_format_wait():
    assert confirm.format_wait(45) == "45 s"
    assert confirm.format_wait(240) == "4 min"
    assert confirm.format_wait(301) == "6 min"
    assert confirm.format_wait(None) == "a few minutes"


# ---------------------------------------------------------------- repairs

async def test_421_bad_host_raises_a_repair_issue_and_clears(hass, setup_auvra, aioclient_mock):
    entry, _ = await _muted_switch(hass, setup_auvra)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    registry = ir.async_get(hass)
    issue_id = confirm.bad_host_issue_id(HUB_ID)
    assert registry.async_get_issue(DOMAIN, issue_id) is None

    replace_mock(
        aioclient_mock, "GET", f"{BASE}/api/v1/info", status=421,
        json={"ok": False, "error": "bad_host", "msg": "Open Auvra by its IP address"},
    )
    await coordinator.async_refresh()
    issue = registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None and not issue.is_fixable
    assert issue.translation_key == "bad_host"
    assert issue.translation_placeholders["host"] == HOST

    replace_mock(aioclient_mock, "GET", f"{BASE}/api/v1/info", json=V12_INFO)
    await coordinator.async_refresh()
    assert registry.async_get_issue(DOMAIN, issue_id) is None


async def test_repeated_too_many_raises_a_repair_issue_a_confirm_clears_it(
    hass, setup_auvra, aioclient_mock, notes
):
    _, mute = await _muted_switch(hass, setup_auvra)
    registry = ir.async_get(hass)
    issue_id = confirm.refused_issue_id(HUB_ID)
    replace_mock(
        aioclient_mock, "POST", f"{BASE}/api/set", status=429,
        json={"ok": False, "error": "too_many"},
    )
    for n in range(1, 4):
        with pytest.raises(HomeAssistantError) as err:
            await _unmute(hass, mute)
        assert err.value.translation_key == "confirm_too_many"
        assert (registry.async_get_issue(DOMAIN, issue_id) is not None) == (n == 3)
    issue = registry.async_get_issue(DOMAIN, issue_id)
    assert issue.translation_key == "confirm_refused" and not issue.is_fixable

    mock_press(aioclient_mock, [{"state": "granted"}])
    await _unmute(hass, mute)
    assert registry.async_get_issue(DOMAIN, issue_id) is None


async def test_too_many_outside_the_window_does_not_count(hass, setup_auvra):
    entry, _ = await _muted_switch(hass, setup_auvra)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    registry = ir.async_get(hass)
    for t in (0.0, 100.0, 1000.0):  # the first two age out before the third
        confirm._note_too_many(hass, coordinator, now=t)
    assert registry.async_get_issue(DOMAIN, confirm.refused_issue_id(HUB_ID)) is None
