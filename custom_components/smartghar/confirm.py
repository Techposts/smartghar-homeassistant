"""Press-to-confirm for Auvra writes (HTTP 202).

A few writes (voice on, unmute, Wi-Fi changes, Away, factory reset, ...) do not
run when the request arrives: the speaker answers 202 and asks the owner to hold
its dial for 2 seconds. This module runs that dance for one service call:

1. raise a persistent notification that names the speaker and the action;
2. poll GET /api/v1/confirm/<id> once a second;
3. on `granted`, send the identical request again with X-Auvra-Confirm (only when
   the 202 said `resend: true`); on `done` (resend false) finish;
4. on expired / cancelled / 429 / 409 / 403 raise a HomeAssistantError that says
   what happened and, where the device tells us, when to try again.

The caller's service call awaits the whole thing, bounded by the device's own
`expires_s` plus a small margin (HA has no time limit on a blocking service
call, and an awaited coroutine does not block the event loop). Awaiting keeps the
outcome where the caller can see it: the UI toggle or the automation step fails
with a clear message instead of "succeeding" while nothing happened. A write is
never retried automatically: a refused or timed-out prompt ends the call.

Nothing here touches entity state. Entities keep the unit's reported state until
the coordinator reads the change back (no optimistic state for press-class keys).
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.translation import async_get_translations

from .api import SmartGharApiError, SmartGharConfirmRequired
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import SmartGharCoordinator

_LOGGER = logging.getLogger(__name__)

POLL_INTERVAL_S = 1.0
# The device's window is `expires_s`; a granted press can be sent within 60 s.
# We wait for the window plus this margin for the last poll to land.
MARGIN_S = 5.0
# An automation that keeps asking for a press nobody gives: 3 refusals in 10 min.
TOO_MANY_LIMIT = 3
TOO_MANY_WINDOW_S = 600.0

TRANSLATION_CATEGORY = "confirm"

# Wire action names (firmware setup_portal/confirm.c ACTION_NAME) -> text key.
# `voice_test_mic` is the settings key that raises mic_stream; kept as an alias.
ACTION_TEXT_KEYS: dict[str, str] = {
    "factory_reset": "action_factory_reset",
    "voice_on": "action_voice_on",
    "mic_stream": "action_mic_stream",
    "unsigned_firmware": "action_unsigned_firmware",
    "firmware_package": "action_firmware_package",
    "wifi_change": "action_wifi_change",
    "away_settings": "action_away_settings",
    "mic_unmute": "action_mic_unmute",
    "voice_talk": "action_voice_talk",
    "voice_peer": "action_voice_peer",
    "host_alias": "action_host_alias",
    "voice_test_mic": "action_mic_stream",
}

# English text, mirrored in strings.json / translations/en.json "confirm" (a test
# keeps the two in step). Used when a translation is missing.
EN: dict[str, str] = {
    "title": "Confirm on {name}",
    "message": "Hold the dial on {name} for 2 seconds to {action}.",
    "message_unknown": "Confirm on the speaker: hold the dial on {name} for 2 seconds.",
    "action_factory_reset": "erase everything and reset it to factory settings",
    "action_voice_on": "turn the voice assistant on",
    "action_mic_stream": "let the microphone stream to Home Assistant",
    "action_unsigned_firmware": "install unsigned firmware",
    "action_firmware_package": "install a signed firmware package or roll back",
    "action_wifi_change": "change its saved Wi-Fi networks",
    "action_away_settings": "change its Away settings",
    "action_mic_unmute": "turn the microphone back on",
    "action_voice_talk": "start listening for a voice request",
    "action_voice_peer": "forget or change the paired voice assistant",
    "action_host_alias": "change the extra name it answers to",
    "unknown_action": "Confirm on the speaker",
}


def action_phrase(action: str, texts: dict[str, str] | None = None) -> str | None:
    """Plain words for a firmware action name; None for a name we do not know."""
    key = ACTION_TEXT_KEYS.get(action)
    if key is None:
        return None
    return (texts or {}).get(key) or EN[key]


def prompt_message(name: str, action: str, texts: dict[str, str] | None = None) -> str:
    """The notification body: what to do, on which speaker, and why."""
    texts = texts or {}
    phrase = action_phrase(action, texts)
    if phrase is None:
        return (texts.get("message_unknown") or EN["message_unknown"]).format(name=name)
    return (texts.get("message") or EN["message"]).format(name=name, action=phrase)


def field_keys(fields: dict[str, Any]) -> str:
    """The written keys only, never their values (a value can be a signed URL)."""
    return ", ".join(sorted(map(str, fields))) or "nothing"


def format_wait(seconds: int | None) -> str:
    """'45 s' under 90 s, else whole minutes rounded up: 'Try again in 5 min'."""
    if not seconds or seconds <= 0:
        return "a few minutes"
    if seconds < 90:
        return f"{int(seconds)} s"
    return f"{math.ceil(seconds / 60)} min"


async def async_load_texts(hass: HomeAssistant) -> dict[str, str]:
    """The integration's `confirm` strings in HA's language ({key: text})."""
    try:
        raw = await async_get_translations(
            hass, hass.config.language, TRANSLATION_CATEGORY, [DOMAIN]
        )
    except Exception:  # noqa: BLE001 — never let a missing translation block a write
        return {}
    prefix = f"component.{DOMAIN}.{TRANSLATION_CATEGORY}."
    return {k[len(prefix):]: v for k, v in raw.items() if k.startswith(prefix)}


def _error(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders={k: str(v) for k, v in placeholders.items()},
    )


def _speaker_name(coordinator: SmartGharCoordinator) -> str:
    from .device_info import hub_device_info  # late: device_info imports the coordinator

    try:
        return str(hub_device_info(coordinator).get("name") or "the speaker")
    except Exception:  # noqa: BLE001
        return "the speaker"


# ── repair issues ──────────────────────────────────────────────────────────────

def bad_host_issue_id(hub_id: str) -> str:
    return f"bad_host_{hub_id}"


def refused_issue_id(hub_id: str) -> str:
    return f"confirm_refused_{hub_id}"


def async_raise_bad_host(hass: HomeAssistant, coordinator: SmartGharCoordinator) -> None:
    """The unit answered 421 bad_host: it only accepts its IP or <name>.local."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        bad_host_issue_id(coordinator.hub_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="bad_host",
        translation_placeholders={
            "name": _speaker_name(coordinator),
            "host": coordinator.client.host,
        },
    )


def async_clear_bad_host(hass: HomeAssistant, hub_id: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, bad_host_issue_id(hub_id))


def _note_too_many(
    hass: HomeAssistant, coordinator: SmartGharCoordinator, now: float | None = None
) -> None:
    """Count a 429 too_many; at TOO_MANY_LIMIT inside the window raise the repair issue."""
    now = time.monotonic() if now is None else now
    stamps = coordinator.confirm_refusals
    stamps.append(now)
    while stamps and now - stamps[0] > TOO_MANY_WINDOW_S:
        stamps.popleft()
    if len(stamps) >= TOO_MANY_LIMIT:
        ir.async_create_issue(
            hass,
            DOMAIN,
            refused_issue_id(coordinator.hub_id),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="confirm_refused",
            translation_placeholders={"name": _speaker_name(coordinator)},
        )


def _note_confirmed(hass: HomeAssistant, coordinator: SmartGharCoordinator) -> None:
    coordinator.confirm_refusals.clear()
    ir.async_delete_issue(hass, DOMAIN, refused_issue_id(coordinator.hub_id))


# ── the flow ───────────────────────────────────────────────────────────────────

def _refusal(
    hass: HomeAssistant, coordinator: SmartGharCoordinator, err: SmartGharApiError, name: str
) -> HomeAssistantError | None:
    """Turn a device refusal (409 / 429 / 403) into a clear error; None if it is not one."""
    if err.error == "prompt_busy":
        return _error("confirm_busy", name=name)
    if err.error == "too_soon":
        return _error("confirm_too_soon", name=name, wait=format_wait(err.retry_s))
    if err.error == "too_many":
        _note_too_many(hass, coordinator)
        return _error("confirm_too_many", name=name)
    if err.error in ("confirm_invalid", "confirm_pending"):
        return _error("confirm_failed", name=name)
    return None


async def async_confirmed(
    coordinator: SmartGharCoordinator,
    send: Callable[[str | None], Awaitable[dict[str, Any] | None]],
) -> dict[str, Any] | None:
    """Run a write that may need a press on the unit.

    `send(confirm_id)` issues the write: `send(None)` first, then, after a grant,
    `send(<id>)` with the same arguments (so the method, URI and body are
    identical, as the firmware requires). Returns the write's reply.
    """
    hass = coordinator.hass
    name = _speaker_name(coordinator)
    try:
        return await send(None)
    except SmartGharConfirmRequired as pending:
        confirm = pending
    except SmartGharApiError as err:
        refusal = _refusal(hass, coordinator, err, name)
        if refusal is not None:
            raise refusal from err
        raise

    # One prompt at a time per speaker: the device would hand back the same id for
    # a repeat, and two awaiting calls would fight over the single-use grant.
    if coordinator.confirm_lock.locked():
        raise _error("confirm_in_progress", name=name)
    async with coordinator.confirm_lock:
        return await _run_prompt(hass, coordinator, confirm, send, name)


async def _run_prompt(
    hass: HomeAssistant,
    coordinator: SmartGharCoordinator,
    pending: SmartGharConfirmRequired,
    send: Callable[[str | None], Awaitable[dict[str, Any] | None]],
    name: str,
) -> dict[str, Any] | None:
    texts = await async_load_texts(hass)
    phrase = action_phrase(pending.action, texts) or texts.get("unknown_action") or EN["unknown_action"]
    notification_id = f"{DOMAIN}_confirm_{coordinator.hub_id}"
    persistent_notification.async_create(
        hass,
        prompt_message(name, pending.action, texts),
        title=(texts.get("title") or EN["title"]).format(name=name),
        notification_id=notification_id,
    )
    client = coordinator.client
    deadline = time.monotonic() + pending.expires_s + MARGIN_S
    try:
        while True:
            await asyncio.sleep(POLL_INTERVAL_S)
            try:
                poll = await client.get_confirm(pending.confirm_id)
            except SmartGharApiError as err:
                # 404: the prompt is gone (another address, or the unit restarted).
                raise _error("confirm_failed", name=name) from err
            state = poll.get("state")
            retry_s = poll.get("retry_s")
            if state == "granted" and pending.resend:
                return await _resend(hass, coordinator, pending, send, name)
            if state == "done":
                if pending.resend:
                    # The only grant that can be used up is ours, and we have not
                    # sent it: do not report a success we cannot vouch for.
                    raise _error("confirm_failed", name=name)
                _note_confirmed(hass, coordinator)
                await coordinator.async_request_refresh()
                return {"ok": True}
            if state in ("expired", "cancelled"):
                if retry_s:
                    raise _error(
                        f"confirm_{state}_retry", name=name, action=phrase,
                        wait=format_wait(int(retry_s)),
                    )
                raise _error(f"confirm_{state}", name=name, action=phrase)
            if time.monotonic() >= deadline:
                raise _error("confirm_expired", name=name, action=phrase)
    finally:
        persistent_notification.async_dismiss(hass, notification_id)


async def _resend(
    hass: HomeAssistant,
    coordinator: SmartGharCoordinator,
    pending: SmartGharConfirmRequired,
    send: Callable[[str | None], Awaitable[dict[str, Any] | None]],
    name: str,
) -> dict[str, Any] | None:
    try:
        reply = await send(pending.confirm_id)
    except SmartGharConfirmRequired as err:
        # Asked for a press again: never loop.
        raise _error("confirm_failed", name=name) from err
    except SmartGharApiError as err:
        refusal = _refusal(hass, coordinator, err, name)
        if refusal is not None:
            raise refusal from err
        raise
    _note_confirmed(hass, coordinator)
    return reply
