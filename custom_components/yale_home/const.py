"""Constants for the Yale Home integration."""
from __future__ import annotations

from types import SimpleNamespace

DOMAIN = "yale_home"

# Yale Global backend (public brand). The API key is NOT shipped in this repo —
# each user pastes their own Yale Home app API key at setup, so Yale's key stays
# out of the public code (see the README for how to obtain it).
API_BASE_URL = "https://api.aaecosystem.com"
HEADER_API_KEY = "x-api-key"
HEADER_ACCESS_TOKEN = "x-access-token"
HEADER_STEP_TOKEN = "x-step-token"
HEADER_BRANDING = "x-branding"
BRAND_VALUE = "yale"
USER_AGENT = "YaleHome/2026.7.0 Android"
SMS_HASH = "ND83fRplcC3"

# Auth flow endpoints.
ENDPOINT_SIGNIN = "/v2/session/signin"
ENDPOINT_VALIDATION_EMAIL = "/v2/validation/email"  # send/request the emailed code
ENDPOINT_VALIDATE_EMAIL = "/v2/validate/email"      # submit the entered code

# Lock / house endpoints.
ENDPOINT_LOCK_INFO = "/locks/{lock_id}"
ENDPOINT_PINS = "/locks/{lock_id}/pins"
ENDPOINT_LOCK_OPERATE = "/remoteoperate/{lock_id}/{action}"
ENDPOINT_ACTIVITIES = "/houses/{house_id}/activities"
ENDPOINT_GUESTLIST = "/houses/{house_id}/guestlist"
ENDPOINT_CREDENTIALS = "/locks/{lock_id}/credentials"
ENDPOINT_GUEST_CREDENTIAL = "/locks/{lock_id}/users/{other_user_id}/credentials"
ENDPOINT_ADD_USER = "/locks/adduser/{lock_id}/{other_user_id}/{type}"
ENDPOINT_REMOVE_USER = "/locks/{lock_id}/users/{other_user_id}"
# Unverified method/shape — found as a string constant in the APK, no
# confirmed live call or traced Retrofit annotation yet. Carries
# volume/language/ringtone/indicator-light/isDeliveryBoxModeEnabled.
ENDPOINT_UNITY_SETTINGS = "/locks/{lock_id}/users/settings"
# Verified from the decompiled Retrofit interface (AAEcosystemRESTApi) —
# confirms there is NO settings/Unity endpoint anywhere in the real REST API
# surface at all (final confirmation Delivery Box Mode is BLE-only).
ENDPOINT_GUEST_CREDENTIAL_READ = "/locks/{lock_id}/users/{other_user_id}/credential"
ENDPOINT_MANAGED_DEVICES = "/houses/{house_id}/manageduser/{user_id}"
ENDPOINT_KEYPAD_INFO = "/keypads/{keypad_id}"
# UNVERIFIED body shape — the real Rule model (Kotlin, Joda DateTime +
# biweekly RecurrenceRule) needs custom Gson adapters we haven't observed
# serializing live. Field names below are our best-effort guess from the
# decompiled property names; test against the real API and adjust from
# the actual error before trusting this.
ENDPOINT_CREATE_SCHEDULE_RULE = "rules/rulewithuser/{lock_id}/{user_id}"

SCAN_INTERVAL = 60

# Config entry fields.
CONF_HOUSE_ID = "house_id"
CONF_LOCK_ID = "lock_id"
CONF_LOCK_NAME = "lock_name"
CONF_DELIVERY_PIN = "delivery_pin"
# Optional: a local-push lock entity (e.g. yalexs_ble, or core yale) for the
# SAME physical lock. When its state changes, immediately request a
# coordinator refresh instead of waiting for the next poll interval -
# combines yalexs_ble's instant local BLE state push with this
# integration's cloud activity/PIN data for near-instant + attributed
# updates.
CONF_TRIGGER_ENTITY_ID = "trigger_entity_id"
CONF_DELIVERY_PIN_USER_ID = "delivery_pin_user_id"
CONF_DEVICE_TYPE = "device_type"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_INSTALL_ID = "install_id"
CONF_ACCESS_TOKEN = "access_token"
CONF_TOKEN_EXPIRY = "token_expiry"
CONF_API_KEY = "api_key"

DEVICE_TYPE_PARCEL = "parcel_box"
DEVICE_TYPE_DOOR = "door"

EVENT_ACTIVITY = "yale_home_activity"

# PIN command actions (POST /locks/{id}/pins).
ACTION_LOAD = "load"
ACTION_ENABLE = "enable"
ACTION_DISABLE = "disable"
ACTION_DELETE = "delete"
# Lock remote operate actions (PUT /remoteoperate/{id}/{action}).
ACTION_LOCK = "lock"
ACTION_UNLOCK = "unlock"
ACTION_UNLATCH = "unlatch"
ACTION_STATUS = "status"


def device_labels(device_type: str | None) -> SimpleNamespace:
    """Words that vary by how the lock is used.

    A Yale/August lock can be a parcel box (couriers drop deliveries) or a
    regular door (Airbnb / home guest access). Returns a SimpleNamespace with
    .noun (the thing), .code (the always-on PIN), .access (the enable/disable
    concept) and .actor (who uses the code).
    """
    if device_type == DEVICE_TYPE_DOOR:
        return SimpleNamespace(
            noun="Door Lock",
            code="guest PIN",
            access="guest access",
            actor="guest",
        )
    return SimpleNamespace(
        noun="Parcel Box",
        code="delivery PIN",
        access="delivery mode",
        actor="courier",
    )


# --- IMAP mailbox for auto-reading Yale's emailed verification code ----------
# Optional; set via the integration's Configure (options). Use a Gmail APP
# PASSWORD, never the main account password. Lets yale_home.reauth complete
# Yale's email verification with no code typed by hand.
CONF_IMAP_HOST = "imap_host"
CONF_IMAP_PORT = "imap_port"
CONF_IMAP_USER = "imap_user"
CONF_IMAP_PASSWORD = "imap_password"
CONF_IMAP_FOLDER = "imap_folder"
CONF_IMAP_SENDER = "imap_sender"

DEFAULT_IMAP_HOST = "imap.gmail.com"
DEFAULT_IMAP_PORT = 993
DEFAULT_IMAP_FOLDER = "INBOX"
DEFAULT_IMAP_SENDER = "yale"
