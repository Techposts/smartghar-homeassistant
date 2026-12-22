"""Config flow for SmartGhar.

Two paths:
  1. Auto-discovery via zeroconf — hub broadcasts _smartghar._tcp on LAN.
  2. Manual entry — user types hub IP.

Both paths probe /api/v1/info to validate the hub speaks the protocol and
to capture hub_id for unique-id stability across reboots.
"""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import (
    SmartGharApiError,
    SmartGharCannotConnect,
    SmartGharHubClient,
    SmartGharInvalidAuth,
    needs_pairing,
)
from .const import (
    CONF_CONNECTION,
    CONF_DISPLAY_FEEDS,
    CONF_HUB_ID,
    CONF_LOCAL_TOKEN,
    CONF_SERIAL_PORT,
    CONNECTION_USB,
    DOMAIN,
)
from .display_logic import format_feed_slots, parse_feed_slots
from .display_schema import (
    app_choices,
    build_params,
    field_specs,
    help_text,
    to_form_value,
    types_by_id,
)
from .serial_link import (
    SerialCoordinatorLink,
    SerialLinkError,
    SerialProtocolMismatch,
)
from .voice_logic import voice_supported
from .voice_options import (
    CONF_ARRIVAL_TIMES,
    CONF_VOICE_READY,
    CONF_VOICE_SATELLITE,
)

_LOGGER = logging.getLogger(__name__)

CONF_EDIT_APP = "edit_app"  # options form only, never stored


_PAIR_ERRORS = {"wrong_code": "wrong_code", "pair_locked": "pair_locked", "no_code": "no_code", "code_expired": "code_expired", "bad_code": "wrong_code", "clients_full": "clients_full"}


_needs_pairing = needs_pairing   # one rule for the coordinator's 401 and the reauth step (0.15 review C1)


class SmartGharConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for SmartGhar."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry) -> SmartGharOptionsFlow:
        return SmartGharOptionsFlow()

    def __init__(self) -> None:
        self._pair_host: str | None = None                  # lap G1: the display being paired, its /info, and the entry being re-authenticated
        self._pair_info: dict[str, Any] | None = None
        self._reauth_entry: config_entries.ConfigEntry | None = None
        self._discovered_host: str | None = None
        self._discovered_hub_id: str | None = None
        self._discovered_name: str | None = None

    async def _probe_hub(
        self, host: str, token: str | None
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Probe /api/v1/info; returns (info, error_code)."""
        session = async_get_clientsession(self.hass)
        client = SmartGharHubClient(host, session=session, token=token)
        try:
            info = await client.get_info()
        except SmartGharCannotConnect:
            return None, "cannot_connect"
        except SmartGharInvalidAuth:
            return None, "invalid_token"
        except SmartGharApiError as err:
            _LOGGER.warning("SmartGhar probe failed: %s", err)
            return None, "cannot_connect"
        return info, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Entry point: choose how the hub is connected."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["lan", "usb"],
        )

    async def async_step_lan(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manual hub entry (WiFi/LAN hub — the original path)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            info, err = await self._probe_hub(
                user_input[CONF_HOST], user_input.get(CONF_LOCAL_TOKEN)
            )
            if err:
                errors["base"] = err
            elif info and _needs_pairing(info) and not user_input.get(CONF_LOCAL_TOKEN):
                self._pair_host, self._pair_info = user_input[CONF_HOST], info      # lap G1: a PixelDisplay that asks for pairing: trade the code on its panel for a token
                return await self.async_step_pair()
            elif info:
                await self.async_set_unique_id(info["hub_id"])
                # A new token typed in for a unit already added replaces the old
                # one: the recovery when a hand-typed token changed (0.15 review C1).
                self._abort_if_unique_id_configured(
                    updates={
                        CONF_HOST: user_input[CONF_HOST],
                        **(
                            {CONF_LOCAL_TOKEN: user_input[CONF_LOCAL_TOKEN]}
                            if user_input.get(CONF_LOCAL_TOKEN)
                            else {}
                        ),
                    }
                )
                return self.async_create_entry(
                    title=info["hub_name"],
                    data={
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_HUB_ID: info["hub_id"],
                        **(
                            {CONF_LOCAL_TOKEN: user_input[CONF_LOCAL_TOKEN]}
                            if user_input.get(CONF_LOCAL_TOKEN)
                            else {}
                        ),
                    },
                )

        return self.async_show_form(
            step_id="lan",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Optional(CONF_LOCAL_TOKEN): str,
                }
            ),
            errors=errors,
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Pair with a display that asks for it (lap G1). The 6 digits are on the display's own panel; this step trades them for a token and stores it like the other local token.
        The first view asks the display to show a code (it only does so for the first pairing, or when a paired phone pressed "Pair another phone")."""
        errors: dict[str, str] = {}
        host = self._pair_host or ""
        client = SmartGharHubClient(host, session=async_get_clientsession(self.hass))
        if user_input is not None:
            try:
                token = await client.pair(str(user_input.get("code", "")).strip(), "Home Assistant")
            except SmartGharCannotConnect:
                errors["base"] = "cannot_connect"
            except SmartGharApiError as err:
                errors["base"] = _PAIR_ERRORS.get(err.error or "", "pair_failed")
            else:
                info = self._pair_info or {}
                if self._reauth_entry is not None:
                    return self.async_update_reload_and_abort(
                        self._reauth_entry, data={**self._reauth_entry.data, CONF_LOCAL_TOKEN: token}, reason="reauth_successful"
                    )
                await self.async_set_unique_id(info.get("hub_id"))
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                return self.async_create_entry(
                    title=info.get("hub_name", "DotSync"),
                    data={CONF_HOST: host, CONF_HUB_ID: info.get("hub_id"), CONF_LOCAL_TOKEN: token},
                )
        else:
            try:
                await client.pair_start()
            except SmartGharApiError:
                pass          # a paired display only starts a pairing for a paired phone: its page has "Pair another phone"
        return self.async_show_form(step_id="pair", data_schema=vol.Schema({vol.Required("code"): str}), errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        """The display refused the stored token (revoked, or the display was reset): pair again."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        self._pair_host = entry_data.get(CONF_HOST)
        info, err = await self._probe_hub(self._pair_host or "", None)
        if err or not info or not _needs_pairing(info):
            return self.async_abort(reason="reauth_unsupported")
        self._pair_info = info
        return await self.async_step_pair()

    async def async_step_usb(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """USB-CDC coordinator ("HA stick") — hub plugged into the HA machine.

        The port is a device path (prefer /dev/serial/by-id/…, stable across
        re-enumeration) or any pyserial URL — socket://host:port works for
        ser2net / remote-bridge setups. Validated by a real proto-v1 handshake.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            port = user_input[CONF_SERIAL_PORT].strip()
            link = None
            try:
                link = await SerialCoordinatorLink.open(port)
                info = await link.start()
            except SerialProtocolMismatch:
                errors["base"] = "proto_mismatch"
            except (SerialLinkError, OSError, ValueError) as err:
                _LOGGER.warning("Serial hub probe on %s failed: %s", port, err)
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(info.device_id)
                self._abort_if_unique_id_configured(
                    updates={CONF_SERIAL_PORT: port})
                return self.async_create_entry(
                    title=f"TankSync Coordinator {info.device_id[-4:]}",
                    data={
                        CONF_CONNECTION: CONNECTION_USB,
                        CONF_SERIAL_PORT: port,
                        CONF_HUB_ID: info.device_id,
                    },
                )
            finally:
                if link:
                    await link.close()

        return self.async_show_form(
            step_id="usb",
            data_schema=vol.Schema({vol.Required(CONF_SERIAL_PORT): str}),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> FlowResult:
        """Handle zeroconf-discovered hub."""
        # Extract hub_id from TXT records — populated by hub firmware mDNS.
        props = discovery_info.properties or {}
        hub_id = props.get("hub_id")
        if not hub_id:
            return self.async_abort(reason="missing_hub_id")

        # Prefer the resolved IP over the mDNS hostname. Reasons:
        #  - aiohttp's hostname resolution uses the OS resolver, which is
        #    unreliable for `.local` names in HAOS-on-Proxmox, Docker bridge
        #    networking, and various corporate VLAN setups. Storing the IP
        #    avoids a per-request mDNS lookup that frequently times out.
        #  - DHCP resilience is preserved a different way: zeroconf re-discovery
        #    fires automatically when the hub re-broadcasts (boot, WiFi
        #    reconnect, or periodic mDNS announce). The handler below
        #    auto-updates the stored host via `_abort_if_unique_id_configured(
        #    updates={CONF_HOST: ...})` — so a rotated IP is handled
        #    transparently within ~1 hour without any user action.
        ip_str = discovery_info.host or (
            str(discovery_info.ip_address) if discovery_info.ip_address else ""
        )
        hostname = (discovery_info.hostname or "").rstrip(".")
        self._discovered_host = ip_str or hostname

        self._discovered_hub_id = hub_id
        # Prefer the mDNS HOSTNAME (unique per hub, e.g. "tanksync-5704") for the
        # display name. Firmware broadcasts a constant service INSTANCE name
        # ("TankSync Water Monitor"), so using discovery_info.name made every hub
        # look identical and collide as "…-2" — a regression from the unique
        # tanksync-XXXX label that the hostname still carries. Fall back to the
        # instance name (disambiguated by hub_id) only if no hostname is present.
        host_label = (discovery_info.hostname or "").rstrip(".")
        if host_label.lower().endswith(".local"):
            host_label = host_label[: -len(".local")]
        instance = (
            discovery_info.name.split(".")[0].replace("\\032", " ")
            if discovery_info.name
            else ""
        )
        short = hub_id[-4:] if hub_id else ""
        if host_label:
            self._discovered_name = host_label
        elif instance and short and short.lower() not in instance.lower():
            self._discovered_name = f"{instance} ({short})"
        elif instance:
            self._discovered_name = instance
        elif short:
            self._discovered_name = f"SmartGhar Hub {short}"
        else:
            self._discovered_name = None

        await self.async_set_unique_id(hub_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._discovered_host})

        # Show a confirmation step so the user clicks "Submit" once.
        self.context["title_placeholders"] = {
            "name": self._discovered_name or "SmartGhar Hub",
        }
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm a zeroconf-discovered hub."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Probe to confirm the hub really speaks the protocol.
            info, err = await self._probe_hub(self._discovered_host or "", None)
            if err:
                errors["base"] = err
            elif info and _needs_pairing(info):
                self._pair_host, self._pair_info = self._discovered_host or "", info
                return await self.async_step_pair()
            elif info:
                return self.async_create_entry(
                    title=info["hub_name"],
                    data={
                        CONF_HOST: self._discovered_host,
                        CONF_HUB_ID: info["hub_id"],
                    },
                )

        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": self._discovered_name or "SmartGhar Hub",
                "host": self._discovered_host or "",
            },
            errors=errors,
        )


class SmartGharOptionsFlow(config_entries.OptionsFlow):
    """Voice options. Both checkboxes default ON; unticking undoes them."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        opts = self.config_entry.options
        errors: dict[str, str] = {}
        edit_app = ""
        if user_input is not None and CONF_EDIT_APP in user_input:
            edit_app = user_input[CONF_EDIT_APP] or ""
            user_input = {k: v for k, v in user_input.items() if k != CONF_EDIT_APP}
        if user_input is not None and CONF_DISPLAY_FEEDS in user_input:
            # PixelDisplay: the multi-line text becomes the stored slot list.
            feeds, bad_lines = parse_feed_slots(user_input[CONF_DISPLAY_FEEDS])
            if bad_lines:
                errors[CONF_DISPLAY_FEEDS] = "invalid_feeds"
            else:
                user_input = {**user_input, CONF_DISPLAY_FEEDS: feeds}
        if user_input is not None and not errors:
            if edit_app and await self._load_app_form(edit_app):
                self._pending_options = user_input
                return await self.async_step_app_params()
            return self.async_create_entry(data=user_input)
        schema: dict[Any, Any] = {
            vol.Optional(
                CONF_VOICE_READY, default=opts.get(CONF_VOICE_READY, True)
            ): bool,
        }
        info = getattr(coordinator, "info", {}) or {}
        if coordinator is not None and voice_supported(getattr(coordinator, "voice", None)):
            schema[
                vol.Optional(CONF_VOICE_SATELLITE, default=opts.get(CONF_VOICE_SATELLITE, True))
            ] = bool
        if info.get("product") == "tanksync":
            schema[
                vol.Optional(CONF_ARRIVAL_TIMES, default=opts.get(CONF_ARRIVAL_TIMES, ""))
            ] = str
        if info.get("product") == "pixeldisplay":
            current = (
                user_input[CONF_DISPLAY_FEEDS]
                if user_input is not None
                else format_feed_slots(opts.get(CONF_DISPLAY_FEEDS))
            )
            schema[vol.Optional(CONF_DISPLAY_FEEDS, default=current)] = str
            choices = await self._editable_apps(coordinator)
            if choices:
                schema[vol.Optional(CONF_EDIT_APP, default="")] = selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[{"value": "", "label": "-"}]
                        + [{"value": k, "label": v} for k, v in choices.items()],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(schema), errors=errors
        )

    # -- PixelDisplay: app parameters, generated from the device's GET /schema --------------
    _pending_options: dict[str, Any]
    _app_id: str
    _app_type: dict[str, Any]
    _app_params: dict[str, Any]
    _schema_cache: dict[str, Any] | None = None

    async def _schema(self, coordinator: Any) -> dict[str, dict[str, Any]]:
        if self._schema_cache is None:
            self._schema_cache = types_by_id(await coordinator.client.get_schema())
        return self._schema_cache

    async def _editable_apps(self, coordinator: Any) -> dict[str, str]:
        """Apps with at least one parameter; {} when the device lacks the routes."""
        if coordinator is None:
            return {}
        try:
            known = await self._schema(coordinator)
            return app_choices(await coordinator.client.get_apps(), known)
        except Exception:  # noqa: BLE001 - a nicety: the options form must open whatever the display says
            _LOGGER.debug("PixelDisplay app list/schema unavailable for the options form", exc_info=True)
            return {}

    async def _load_app_form(self, app_id: str) -> bool:
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        try:
            known = await self._schema(coordinator)
            apps = await coordinator.client.get_apps()
        except (SmartGharApiError, SmartGharCannotConnect, AttributeError):
            return False
        for a in apps.get("apps", []) if isinstance(apps, dict) else []:
            if isinstance(a, dict) and a.get("id") == app_id and a.get("type") in known:
                self._app_id = app_id
                self._app_type = known[a["type"]]
                params = a.get("params")
                self._app_params = params if isinstance(params, dict) else {}
                return True
        return False

    async def async_step_app_params(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            params, field_errors = build_params(self._app_type, user_input)
            errors = dict(field_errors)
            if not errors:
                coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
                err = await self._save_app(coordinator, params)
                if err:
                    errors["base"] = err
                else:
                    return self.async_create_entry(data=self._pending_options)
        schema: dict[Any, Any] = {}
        for spec in field_specs(self._app_type):
            current = (
                user_input[spec["key"]]
                if user_input is not None and spec["key"] in user_input
                else to_form_value(spec, self._app_params.get(spec["key"]))
            )
            marker = vol.Required if spec["required"] else vol.Optional
            key = marker(spec["key"], default=current) if current not in (None, "") else marker(spec["key"])
            schema[key] = self._selector_for(spec)
        return self.async_show_form(
            step_id="app_params",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={
                "app": self._app_id,
                "help": help_text(self._app_type),
            },
        )

    @staticmethod
    def _selector_for(spec: dict[str, Any]) -> Any:
        kind = spec["kind"]
        if kind == "bool":
            return selector.BooleanSelector()
        if kind == "int":
            return selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=spec["min"], max=spec["max"], step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            )
        if kind == "enum" and spec["options"]:
            opts = [{"value": o, "label": o} for o in spec["options"]]
            if not spec["required"]:
                opts.insert(0, {"value": "", "label": "-"})  # unset (e.g. no icon)
            return selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=opts, mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        return selector.TextSelector()

    async def _save_app(self, coordinator: Any, params: dict[str, Any]) -> str | None:
        """PUT /apps/<id> with the list `rev`; one re-read and retry on 409 stale_rev.
        Returns an error key for the form, or None when the device accepted it."""
        for attempt in (1, 2):
            try:
                apps = await coordinator.client.get_apps()
                rev = apps.get("rev") if isinstance(apps, dict) else None
                if isinstance(rev, bool) or not isinstance(rev, int):
                    return "app_save_failed"
                await coordinator.client.put_app(self._app_id, {"rev": rev, "params": params})
                return None
            except SmartGharApiError as err:
                if attempt == 1 and err.status == 409 and err.error == "stale_rev":
                    continue
                return "app_rejected" if err.status == 400 else "app_save_failed"
            except SmartGharCannotConnect:
                return "cannot_connect"
        return "app_save_failed"
