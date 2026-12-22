"""HTTP client for the SmartGhar Hub local API.

Implements a thin async wrapper around the protocol v1 spec:
  https://github.com/Techposts/smartghar-homeassistant/blob/main/docs/protocol/v1.md

Bearer-token auth is optional (off by default on hubs). When the user
provides a token in the config flow, every request includes it.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

import aiohttp
from yarl import URL

from .const import DEFAULT_PORT, DEFAULT_TIMEOUT_S

_LOGGER = logging.getLogger(__name__)


class SmartGharApiError(Exception):
    """Base exception for hub API errors.

    `status`, `error` and `retry_s` are read from the device's JSON error body
    (for example 429 {"error": "too_soon", "retry_s": 240}) when there is one.
    """

    def __init__(
        self,
        message: str = "",
        *,
        status: int | None = None,
        error: str | None = None,
        retry_s: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.error = error
        self.retry_s = retry_s


class SmartGharCannotConnect(SmartGharApiError):
    """Raised when the hub is unreachable on the LAN."""


def needs_pairing(info: dict[str, Any] | None) -> bool:
    """/api/v1/info of a device that pairs (DotSync) says auth.mode paired.

    Only such a device has a reauth step (pair again with the code on its panel).
    Auvra and the TankSync hub have no such key: their token is typed in by hand.
    """
    auth = (info or {}).get("auth")
    return isinstance(auth, dict) and auth.get("mode") == "paired"


class SmartGharInvalidAuth(SmartGharApiError):
    """Raised when the local token is rejected."""


class SmartGharBadHost(SmartGharApiError):
    """The device refused the address we used (421 bad_host): it only answers its IP or .local name."""


class SmartGharConfirmRequired(SmartGharApiError):
    """A press-class write answered 202: the request has NOT run.

    Someone must hold the dial on the unit. `confirm_id` is polled with
    get_confirm(); if `resend` is true the identical request is sent again with
    the X-Auvra-Confirm header once the poll says granted. Subclassing the API
    error means a caller that does not know about confirmations fails closed
    instead of reading the 202 as success.
    """

    def __init__(self, body: dict[str, Any]) -> None:
        self.confirm_id = str(body.get("confirm_id") or "")
        self.action = str(body.get("action") or "")
        self.resend = bool(body.get("resend", True))
        self.requester = str(body.get("requester") or "")
        try:
            self.expires_s = max(1, int(body.get("expires_s") or 30))
        except (TypeError, ValueError):
            self.expires_s = 30
        super().__init__(
            f"Press on the speaker needed ({self.action or 'unknown action'})", status=202
        )


CONFIRM_HEADER = "X-Auvra-Confirm"


def _json_or_empty(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class SmartGharHubClient:
    """Async HTTP client for one SmartGhar Hub on the local network.

    Reuses the supplied aiohttp session (HA's shared client session) so we
    don't churn TCP connections.
    """

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        token: str | None = None,
        port: int = DEFAULT_PORT,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self._base = URL.build(scheme="http", host=host, port=port)
        self._session = session
        self._token = token
        self._timeout = aiohttp.ClientTimeout(total=timeout_s)
        # Called with no arguments when the device answers 421 bad_host; the
        # coordinator uses it to raise a repair issue (this client has no hass).
        self.on_bad_host: Callable[[], None] | None = None

    @property
    def host(self) -> str:
        """Return the hub's host (IP or .local hostname)."""
        return self._base.host or ""

    def _headers(self, confirm_id: str | None = None) -> dict[str, str]:
        h = {"Accept": "application/json"}
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        if confirm_id:
            h[CONFIRM_HEADER] = confirm_id
        return h

    async def _check(self, resp: aiohttp.ClientResponse, label: str) -> None:
        """Raise for 401 and every status >= 400, keeping the device's error fields."""
        if resp.status == 401:
            raise SmartGharInvalidAuth(f"Token rejected: {label}")
        if resp.status < 400:
            return
        text = await resp.text()
        body = _json_or_empty(text)
        error = body.get("error") if isinstance(body.get("error"), str) else None
        try:
            retry_s = int(body["retry_s"]) if "retry_s" in body else None
        except (TypeError, ValueError):
            retry_s = None
        msg = f"HTTP {resp.status} for {label}: {text[:200]}"
        if resp.status == 421 and error == "bad_host":
            if self.on_bad_host is not None:
                self.on_bad_host()
            raise SmartGharBadHost(msg, status=421, error=error)
        raise SmartGharApiError(msg, status=resp.status, error=error, retry_s=retry_s)

    @staticmethod
    async def _body(resp: aiohttp.ClientResponse) -> dict[str, Any] | None:
        """The JSON reply. A 202 {"confirm": "press"} is a pending state, never a result."""
        if resp.status == 204:
            return None
        data = await resp.json(content_type=None)
        if (
            resp.status == 202
            and isinstance(data, dict)
            and data.get("confirm") == "press"
        ):
            raise SmartGharConfirmRequired(data)
        if resp.status == 202:
            # Fail closed: every Auvra 202 is a press-to-confirm. Anything else is not a result.
            raise SmartGharApiError(
                "Unexpected 202 reply without a press-to-confirm",
                status=202,
                error="unexpected_202",
            )
        return data

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self._base / path.lstrip("/")
        try:
            async with self._session.get(
                url, headers=self._headers(), timeout=self._timeout, params=params
            ) as resp:
                await self._check(resp, str(url))
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SmartGharCannotConnect(f"Could not reach {url}: {err}") from err

    async def get_info(self) -> dict[str, Any]:
        """Hub identity, firmware, OTA status. Maps to GET /api/v1/info."""
        data = await self._get("/api/v1/info")
        if "hub_id" not in data:
            raise SmartGharApiError(
                "Response missing 'hub_id' — is this really a SmartGhar Hub?"
            )
        return data

    async def pair_start(self) -> None:
        """POST /api/v1/auth/pair/start (PixelDisplay): the display shows a 6-digit code on its own panel. The reply never carries the code."""
        await self._post("/api/v1/auth/pair/start", {})

    async def pair(self, code: str, name: str) -> str:
        """POST /api/v1/auth/pair: trade the panel code for the token (shown once by the display). The token is never logged or put in an error."""
        data = await self._post("/api/v1/auth/pair", {"code": code, "name": name})
        token = data.get("token") if isinstance(data, dict) else None
        if not isinstance(token, str) or len(token) != 64:
            raise SmartGharApiError("The display's pairing answer had no token")
        return token

    async def get_devices(self) -> list[dict[str, Any]]:
        """List of attached devices (tanks, eventually power meters etc.)."""
        data = await self._get("/api/v1/devices")
        return data.get("devices", [])

    async def _put(
        self, path: str, payload: dict[str, Any], confirm_id: str | None = None
    ) -> dict[str, Any]:
        url = self._base / path.lstrip("/")
        try:
            async with self._session.put(
                url, headers=self._headers(confirm_id), json=payload, timeout=self._timeout
            ) as resp:
                await self._check(resp, f"PUT {url}")
                return await self._body(resp) or {}
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SmartGharCannotConnect(f"Could not reach {url}: {err}") from err

    async def _post(
        self,
        path: str,
        payload: dict[str, Any] | None = None,
        confirm_id: str | None = None,
    ) -> dict[str, Any] | None:
        url = self._base / path.lstrip("/")
        try:
            async with self._session.post(
                url, headers=self._headers(confirm_id), json=payload or {}, timeout=self._timeout
            ) as resp:
                await self._check(resp, f"POST {url}")
                return await self._body(resp)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SmartGharCannotConnect(f"Could not reach {url}: {err}") from err

    async def _post_query(self, path: str, params: dict[str, Any]) -> dict[str, Any] | None:
        """POST with query-string params (no JSON body). The Smart Switch
        endpoints read query params, not a body, so this builds the URL with
        `with_query` rather than sending JSON."""
        url = (self._base / path.lstrip("/")).with_query(params)
        try:
            async with self._session.post(
                url, headers=self._headers(), timeout=self._timeout
            ) as resp:
                await self._check(resp, f"POST {url}")
                return await self._body(resp)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SmartGharCannotConnect(f"Could not reach {url}: {err}") from err

    async def update_device(
        self, device_id: int, fields: dict[str, Any], confirm_id: str | None = None
    ) -> dict[str, Any]:
        """Edit one or more device config fields. Maps to PUT /api/v1/devices/<id>.

        May raise SmartGharConfirmRequired (202) for a press-class key; pass the
        granted `confirm_id` to send the identical request again."""
        return await self._put(f"/api/v1/devices/{device_id}", fields, confirm_id)

    async def device_command(
        self, device_id: int, cmd: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Send a momentary command to a device. POST /api/v1/devices/<id>/command
        with body {"cmd": <cmd>, **params}; the device answers {"ok": bool}.

        Used by the Auvra speaker for transport (play / pause / play_pause /
        next / previous / stop) and power (standby / wake). Transport commands
        are relayed to the connected phone and come back ok:false
        when no sender is connected — that is a no-op, not an error.

        Schema 1.2 adds play_url {url, title?, announce?, volume?},
        select_source {source}, radio_play {station_id}, radio_next and
        radio_prev; their parameters travel in `params`."""
        body: dict[str, Any] = {**(params or {}), "cmd": cmd}
        return await self._post(f"/api/v1/devices/{device_id}/command", body)

    # ── PixelDisplay (schema per DISPLAY_API_SPEC.md; unverified on hardware) ──
    async def push(self, body: dict[str, Any]) -> dict[str, Any] | None:
        """Push a value into a data slot. POST /api/v1/push
        {slot, value, unit?, label?, icon?, level?, ttl_s}. Build `body` with
        display_logic.push_body()."""
        return await self._post("/api/v1/push", body)

    async def get_apps(self) -> dict[str, Any]:
        """App list + order + `rev`. GET /api/v1/apps."""
        return await self._get("/api/v1/apps")

    async def put_apps(self, rev: int, apps: list[dict[str, Any]]) -> dict[str, Any]:
        """Replace the whole ordered app list. PUT /api/v1/apps. `rev` must be the
        one last read; a stale one is a 409 the caller re-reads and retries."""
        return await self._put("/api/v1/apps", {"rev": rev, "apps": apps})

    async def get_schema(self) -> dict[str, Any]:
        """App types, their parameters, limits, templates, commands. GET /api/v1/schema."""
        return await self._get("/api/v1/schema")

    async def put_app(self, app_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Edit one app (partial body, e.g. {"rev": n, "params": {...}}).
        PUT /api/v1/apps/<id>; a stale `rev` is a 409 `stale_rev`."""
        return await self._put(f"/api/v1/apps/{app_id}", body)

    async def put_card(self, card_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Create or replace the app of type `card` with this id. PUT /api/v1/cards/<id>.
        `body` is display_logic.card_body() plus `rev` (read it from get_apps(); a stale
        one is a 409 `stale_rev`)."""
        return await self._put(f"/api/v1/cards/{card_id}", body)

    async def get_themes(self) -> dict[str, Any]:
        """Built-in + custom themes and the active one. GET /api/v1/themes."""
        return await self._get("/api/v1/themes")

    async def put_theme(self, theme_id: str) -> dict[str, Any]:
        """Activate a theme. PUT /api/v1/theme {"id": ...}."""
        return await self._put("/api/v1/theme", {"id": theme_id})

    async def put_asset(self, asset_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Upload a small animation asset. PUT /api/v1/assets/<id> (JSON body;
        the wire format of an asset is not fixed in the spec yet)."""
        return await self._put(f"/api/v1/assets/{asset_id}", payload)

    async def get_radio_stations(self) -> Any:
        """Auvra radio stations (schema 1.2, capability `radio`).
        GET /api/v1/radio/stations -> [{id, name, url, codec?, bitrate?}].
        Returned raw; speaker_logic.radio_stations() normalises it."""
        return await self._get("/api/v1/radio/stations")

    # ── Smart Switch (DEV_SWITCH) — polled separately from tanks ──────────────
    async def get_switches(self) -> list[dict[str, Any]]:
        """Paired Smart Switches with telemetry + pump rule. GET /api/switches.
        Returns [] on firmware that predates the Smart Switch feature (the
        coordinator treats an API error here as 'no switches')."""
        data = await self._get("/api/switches")
        return data.get("switches", [])

    async def get_pump_history(self, runs: int = 3) -> dict[str, Any]:
        """Pump run history: daily totals (35 days) + latest runs, newest first.
        GET /api/history/pump?runs=N. Older hubs answer 404 (raised as
        SmartGharApiError), which the coordinator reads as 'no history'."""
        return await self._get("/api/history/pump", {"runs": int(runs)})

    async def set_switch_relay(self, addr: int, on: bool) -> dict[str, Any] | None:
        """Manually drive a switch's relay. Engages the hub's manual-hold so
        automation pauses until resume_switch_auto(). POST /api/switches/manual."""
        return await self._post_query(
            "/api/switches/manual", {"addr": addr, "on": 1 if on else 0}
        )

    async def resume_switch_auto(self, addr: int) -> dict[str, Any] | None:
        """Clear manual-hold so the hub's pump automation takes over again.
        POST /api/switches/resume."""
        return await self._post_query("/api/switches/resume", {"addr": addr})

    async def get_state(self) -> dict[str, Any]:
        """Full legacy device state. GET /api/state.

        Auvra's voice settings live here (`voice {...}`), not on the v1 API.
        """
        return await self._get("/api/state")

    async def set_keys(
        self, fields: dict[str, Any], confirm_id: str | None = None
    ) -> dict[str, Any]:
        """Write legacy settings. POST /api/set {"key": value, ...}.

        Answers {"ok": bool, "rejected": [key, ...]} (same shape as the v1 PUT).
        May raise SmartGharConfirmRequired (202); pass the granted `confirm_id`
        to send the identical request again.
        """
        return await self._post("/api/set", fields, confirm_id) or {}

    async def get_confirm(self, confirm_id: str) -> dict[str, Any]:
        """Poll a press confirmation. GET /api/v1/confirm/<id> ->
        {state: waiting|granted|done|expired|cancelled, expires_s, retry_s?}."""
        return await self._get(f"/api/v1/confirm/{confirm_id}")

    async def get_led(self) -> dict[str, Any]:
        """Hub LED config — count, brightness, per-tank colors."""
        return await self._get("/api/v1/hub/led")

    async def put_led(self, fields: dict[str, Any]) -> dict[str, Any]:
        """Update hub LED config (partial update)."""
        return await self._put("/api/v1/hub/led", fields)

    async def get_buzzer(self) -> dict[str, Any]:
        """Hub buzzer config (rx-v2.8.4+) — master_enable, master_profile,
        quiet hours, critical_overrides_quiet, per-alert enabled flags.
        Returns 404-ish error on older firmware that lacks the endpoint;
        callers should treat that as "buzzer unavailable" rather than error."""
        return await self._get("/api/v1/hub/buzzer")

    async def put_buzzer(self, fields: dict[str, Any]) -> dict[str, Any]:
        """Update hub buzzer config (partial update). Whitelisted server-side;
        unknown fields are dropped silently."""
        return await self._put("/api/v1/hub/buzzer", fields)

    async def test_buzzer(self, event: int, profile: int | None = None) -> None:
        """Preview a buzzer alert pattern. Bypasses master_enable + quiet
        hours on the firmware side (it's a preview, not a real alert).
        `event` is the buzzer_event_t value (0-13); `profile` overrides the
        current master_profile for this one preview (0=Quiet/1=Standard/2=Loud)."""
        payload: dict[str, Any] = {"event": event}
        if profile is not None:
            payload["profile"] = profile
        await self._post("/api/v1/hub/buzzer/test", payload)

    # NOTE: OTA lives under /api/ota/*, NOT the /api/v1/hub/* namespace the
    # rest of this client uses. These two were written against a path that
    # never existed on any shipped firmware, so Install 404'd, fell back to a
    # check that also 404'd, and the button appeared to do nothing at all.
    # Verified against the receiver firmware's registered URIs.
    async def get_ota_state(self) -> dict[str, Any]:
        """Current OTA state: {status, progress, latest_version, error_msg?}.

        status is one of idle / checking / available / downloading / done /
        error. `error_msg` names the failing stage on firmware >= 3.6.9;
        older firmware sends a bare "Download failed".
        """
        return await self._get("/api/ota/state")

    async def trigger_ota_check(self) -> None:
        """Ask the hub to re-fetch the release manifest. Runs in background."""
        await self._post("/api/ota/check")

    async def trigger_ota_install(self) -> None:
        """Trigger an OTA install of the available firmware. Hub responds
        immediately; download + flash + reboot run in background. The hub
        will be unreachable for ~60s during the flash."""
        await self._post("/api/ota/update")

    async def identify_hub(self) -> None:
        """Blink the hub's status LED so the user can find it physically."""
        await self._post("/api/v1/hub/identify")

    async def identify_device(self, device_id: int) -> None:
        """Blink the LED associated with a specific tank/device."""
        await self._post(f"/api/v1/devices/{device_id}/identify")

    async def reboot_hub(self) -> None:
        """Reboot the hub. It will be unreachable for ~30 seconds."""
        await self._post("/api/v1/hub/reboot")

    def ws_url(self, ws_path: str = "/api/v1/stream") -> str:
        """Build the ws:// URL for the given WS path.

        Path comes from `info.stream.ws_path` per smartghar protocol 1.1.
        Default kept for callers that don't have info loaded yet, but the
        coordinator now passes the contract-declared path explicitly.
        """
        return f"ws://{self.host}:{self._base.port or DEFAULT_PORT}{ws_path}"

    async def connect_ws(
        self, ws_path: str = "/api/v1/stream"
    ) -> aiohttp.ClientWebSocketResponse:
        """Open the WebSocket at the contract-declared `ws_path`.

        Caller is responsible for closing.
        """
        headers = {}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return await self._session.ws_connect(
            self.ws_url(ws_path),
            headers=headers,
            heartbeat=20.0,   # ping every 20s; aiohttp closes if no pong
            timeout=10.0,
        )
