"""Config flow — Yale Home (APK key extraction + app-login + lock selection).

Security-transparent: each step tells the user what's happening and why.
Step 1: supply the Yale Home APK — the integration extracts the app's API key
from its own native library (the key never ships in this repo's code).
Step 2: sign in with email + password (stored encrypted by HA).
Step 3: enter the one-time emailed code (HA becomes a trusted device).
Step 4: pick the lock + whether it's a parcel box or a door.
"""
from __future__ import annotations

import logging
import re
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from yalexs.api_async import ApiAsync
from yalexs.const import Brand

_LOGGER = logging.getLogger(__name__)

from .auth import YaleAppAuth, YaleAuthError, expiry_iso, _token_expiry

_KEY_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
from .const import (
    API_BASE_URL, BRAND_VALUE, HEADER_ACCESS_TOKEN, HEADER_API_KEY,
    HEADER_BRANDING, USER_AGENT,
    CONF_ACCESS_TOKEN, CONF_API_KEY, CONF_DEVICE_TYPE, CONF_EMAIL, CONF_HOUSE_ID,
    CONF_INSTALL_ID, CONF_LOCK_ID, CONF_LOCK_NAME, CONF_PASSWORD,
    CONF_TOKEN_EXPIRY, CONF_DELIVERY_PIN, CONF_DELIVERY_PIN_USER_ID, CONF_TRIGGER_ENTITY_ID,
    DEVICE_TYPE_PARCEL, ENDPOINT_PINS, device_labels,
    CONF_IMAP_HOST, CONF_IMAP_PORT, CONF_IMAP_USER, CONF_IMAP_PASSWORD,
    CONF_IMAP_FOLDER, CONF_IMAP_SENDER,
    DEFAULT_IMAP_HOST, DEFAULT_IMAP_PORT, DEFAULT_IMAP_FOLDER, DEFAULT_IMAP_SENDER,
)


def _device_type_selector() -> selector.SelectSelector:
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=[
            selector.SelectOptionDict(value=DEVICE_TYPE_PARCEL,
                                       label="Parcel box / locker (courier deliveries)"),
            selector.SelectOptionDict(value="door",
                                       label="Door (Airbnb / home guest access)"),
        ],
        mode=selector.SelectSelectorMode.DROPDOWN,
    ))


def _title(device_type: str, name: str) -> str:
    noun = device_labels(device_type).noun
    return f"Yale {noun} ({name})" if name else f"Yale {noun}"


class YaleHomeConfigFlow(config_entries.ConfigFlow, domain="yale_home"):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return YaleHomeOptionsFlow()

    async def async_step_reauth(self, entry_data):
        """Token died: HA starts this flow. Reconnect by reading the emailed
        code from the configured Gmail mailbox (or prompt for the app password
        the first time; stored after, so later reconnects are automatic)."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"])
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._reauth_entry
        data = dict(entry.data)
        opts = dict(entry.options)
        errors: dict[str, str] = {}
        imap_user = (user_input or {}).get(CONF_IMAP_USER) or opts.get(CONF_IMAP_USER)
        imap_pw = (user_input or {}).get(CONF_IMAP_PASSWORD) or opts.get(CONF_IMAP_PASSWORD)
        if imap_user and imap_pw:
            imap_cfg = {
                "host": opts.get(CONF_IMAP_HOST, DEFAULT_IMAP_HOST),
                "port": int(opts.get(CONF_IMAP_PORT, DEFAULT_IMAP_PORT)),
                "user": imap_user, "password": imap_pw,
                "folder": opts.get(CONF_IMAP_FOLDER, DEFAULT_IMAP_FOLDER),
                "sender": opts.get(CONF_IMAP_SENDER, DEFAULT_IMAP_SENDER),
            }
            try:
                from .reauth import reverify_with_email_code
                token, expiry = await reverify_with_email_code(
                    self.hass, async_get_clientsession(self.hass),
                    api_key=data[CONF_API_KEY], install_id=data.get(CONF_INSTALL_ID),
                    email=data[CONF_EMAIL], password=data[CONF_PASSWORD],
                    imap_cfg=imap_cfg)
            except YaleAuthError as err:
                errors["base"] = ("invalid_auth"
                                  if err.status in (400, 401, 403, 409)
                                  else "cannot_connect")
            except Exception:  # noqa: BLE001
                errors["base"] = "cannot_connect"
            else:
                self.hass.config_entries.async_update_entry(
                    entry,
                    data={**data, CONF_ACCESS_TOKEN: token,
                          CONF_TOKEN_EXPIRY: expiry_iso(expiry)},
                    options={**opts, CONF_IMAP_USER: imap_user,
                             CONF_IMAP_PASSWORD: imap_pw})
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")
        schema = vol.Schema({
            vol.Required(CONF_IMAP_USER, default=imap_user or ""):
                selector.TextSelector(selector.TextSelectorConfig(
                    type=selector.TextSelectorType.EMAIL)),
            vol.Required(CONF_IMAP_PASSWORD):
                selector.TextSelector(selector.TextSelectorConfig(
                    type=selector.TextSelectorType.PASSWORD)),
        })
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=schema, errors=errors,
            description_placeholders={"email": data.get(CONF_EMAIL, "")})

    async def async_step_user(self, user_input=None):
        """Step 1: paste your Yale Home API key (a UUID)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            key = (user_input.get(CONF_API_KEY) or "").strip()
            if _KEY_RE.fullmatch(key):
                self._api_key = key
                return await self.async_step_credentials()
            errors["base"] = "bad_key"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): str}),
            errors=errors,
        )

    async def async_step_credentials(self, user_input=None):
        """Step 2: email + password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL]
            password = user_input[CONF_PASSWORD]
            session = async_get_clientsession(self.hass)
            auth = YaleAppAuth(session, api_key=self._api_key)
            try:
                result = await auth.signin(email, password)
            except YaleAuthError as err:
                errors["base"] = "invalid_auth" if err.status in (400, 401, 403, 409) else "cannot_connect"
            else:
                self._email = email
                self._password = password
                self._install_id = auth.install_id
                self._auth = auth
                if result.need_verify and "email" in (result.verify_types or []):
                    try:
                        # Send the emailed code; returns the step token the
                        # code-verification step must use.
                        self._step_token = await auth.send_email_code(result.step_token, email)
                    except YaleAuthError:
                        errors["base"] = "cannot_connect"
                    else:
                        return await self.async_step_code()
                elif result.need_verify:
                    errors["base"] = "no_email_verify"
                elif result.access_token:
                    # Device already verified — token came straight from signin.
                    self._token = result.access_token
                    self._expiry = _token_expiry(result.access_token)
                    return await self.async_step_select_lock()
                else:
                    errors["base"] = "invalid_auth"
        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema({
                vol.Required(CONF_EMAIL): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.EMAIL)),
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            }),
            errors=errors,
        )

    async def async_step_code(self, user_input=None):
        """Step 3: one-time emailed verification code."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._token, self._expiry = await self._auth.verify_email(
                    self._step_token, self._email, user_input["code"])
            except YaleAuthError:
                errors["base"] = "invalid_code"
            else:
                return await self.async_step_select_lock()
        return self.async_show_form(
            step_id="code",
            data_schema=vol.Schema({vol.Required("code"): str}),
            errors=errors,
            description_placeholders={"email": self._email},
        )

    async def async_step_select_lock(self, user_input=None):
        """Step 4: pick the lock + parcel/door mode."""
        errors: dict[str, str] = {}
        session = async_get_clientsession(self.hass)
        api = ApiAsync(session, brand=Brand.YALE_GLOBAL)
        try:
            locks = await api.async_get_operable_locks(self._token)
        except Exception:
            locks, errors["base"] = [], "cannot_connect"

        if user_input is not None:
            lid = user_input[CONF_LOCK_ID]
            device_type = user_input.get(CONF_DEVICE_TYPE, DEVICE_TYPE_PARCEL)
            ld = next((l for l in locks if l.device_id == lid), None)
            hid = ld.house_id if ld else user_input.get(CONF_HOUSE_ID, "")
            name = ld.device_name if ld else "Yale Lock"
            dp, du = await self._delivery_pin(session, self._api_key, self._token, lid)
            await self.async_set_unique_id(lid)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=_title(device_type, name),
                data={
                    CONF_API_KEY: self._api_key,
                    CONF_EMAIL: self._email,
                    CONF_PASSWORD: self._password,
                    CONF_INSTALL_ID: self._install_id,
                    CONF_ACCESS_TOKEN: self._token,
                    CONF_TOKEN_EXPIRY: expiry_iso(self._expiry),
                    CONF_HOUSE_ID: hid,
                    CONF_LOCK_ID: lid,
                    CONF_LOCK_NAME: name,
                    CONF_DEVICE_TYPE: device_type,
                    CONF_DELIVERY_PIN: dp,
                    CONF_DELIVERY_PIN_USER_ID: du,
                },
            )

        choices = {l.device_id: (l.device_name or l.device_id) for l in locks}
        schema = (
            vol.Schema({
                vol.Required(CONF_LOCK_ID): vol.In(choices),
                vol.Required(CONF_DEVICE_TYPE, default=DEVICE_TYPE_PARCEL): _device_type_selector(),
            }) if choices else vol.Schema({
                vol.Required(CONF_LOCK_ID): str,
                vol.Required(CONF_HOUSE_ID): str,
                vol.Required(CONF_DEVICE_TYPE, default=DEVICE_TYPE_PARCEL): _device_type_selector(),
            })
        )
        return self.async_show_form(step_id="select_lock", data_schema=schema, errors=errors)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        current = entry.data.get(CONF_DEVICE_TYPE, DEVICE_TYPE_PARCEL)
        current_trigger = entry.data.get(CONF_TRIGGER_ENTITY_ID, "")
        if user_input is not None:
            new_type = user_input[CONF_DEVICE_TYPE]
            new_trigger = user_input.get(CONF_TRIGGER_ENTITY_ID) or None
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_DEVICE_TYPE: new_type,
                            CONF_TRIGGER_ENTITY_ID: new_trigger},
                title=_title(new_type, entry.data.get(CONF_LOCK_NAME, "")),
            )
            await self.hass.config_entries.async_reload(entry.entry_id)
            return self.async_abort(reason="reconfigured")
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema({
                vol.Required(CONF_DEVICE_TYPE, default=current): _device_type_selector(),
                vol.Optional(CONF_TRIGGER_ENTITY_ID, default=current_trigger): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="lock")),
            }),
        )

    async def _delivery_pin(self, session, api_key, token, lock_id):
        headers = {HEADER_API_KEY: api_key, HEADER_BRANDING: BRAND_VALUE,
                   HEADER_ACCESS_TOKEN: token, "User-Agent": USER_AGENT}
        try:
            async with session.get(f"{API_BASE_URL}{ENDPOINT_PINS.format(lock_id=lock_id)}",
                                   headers=headers, timeout=30) as resp:
                resp.raise_for_status()
                data = await resp.json()
        except Exception:
            return None, None
        items = data if isinstance(data, list) else (data.get("pins") or data.get("loaded") or [])
        for d in items:
            if isinstance(d, dict) and d.get("accessType") == "always" and d.get("pin"):
                return str(d["pin"]), d.get("userID") or d.get("UserID")
        return None, None


class YaleHomeOptionsFlow(config_entries.OptionsFlow):
    """Options: the Gmail/IMAP mailbox used to auto-read Yale's emailed code.

    Use a Gmail APP PASSWORD (Google account -> Security -> App passwords), not
    the main password. Leave the user/password blank to keep manual code entry.
    """

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            # Drop blank optionals so defaults apply cleanly.
            data = {k: v for k, v in user_input.items() if v not in (None, "")}
            return self.async_create_entry(title="", data=data)
        o = self.config_entry.options
        schema = vol.Schema({
            vol.Optional(CONF_IMAP_USER, default=o.get(CONF_IMAP_USER, "")):
                selector.TextSelector(selector.TextSelectorConfig(
                    type=selector.TextSelectorType.EMAIL)),
            vol.Optional(CONF_IMAP_PASSWORD, default=o.get(CONF_IMAP_PASSWORD, "")):
                selector.TextSelector(selector.TextSelectorConfig(
                    type=selector.TextSelectorType.PASSWORD)),
            vol.Optional(CONF_IMAP_HOST, default=o.get(CONF_IMAP_HOST, DEFAULT_IMAP_HOST)): str,
            vol.Optional(CONF_IMAP_PORT, default=o.get(CONF_IMAP_PORT, DEFAULT_IMAP_PORT)): int,
            vol.Optional(CONF_IMAP_FOLDER, default=o.get(CONF_IMAP_FOLDER, DEFAULT_IMAP_FOLDER)): str,
            vol.Optional(CONF_IMAP_SENDER, default=o.get(CONF_IMAP_SENDER, DEFAULT_IMAP_SENDER)): str,
        })
        return self.async_show_form(step_id="init", data_schema=schema)
