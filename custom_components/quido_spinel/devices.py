"""Parent/child device registry helpers.

A Quido is one physical product: one parent device plus real child devices per input,
output and temperature slot (Home Assistant "composition", never ``via_device``).
Child identifiers are ``<fingerprint>:<kind>:<physical index>`` and independent of
profile, platform, name, language or IP address.
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import CONF_FINGERPRINT, CONF_LOGICAL_ID, DOMAIN, KIND_INPUT, KIND_OUTPUT, KIND_TEMP, MANUFACTURER
from .runtime import Identity


def logical_id_of(data) -> str:
    """The stable Home Assistant identity of an entry: its synthetic logical id.

    An entry created before 0.1.10 has none; it keeps using its physical fingerprint as its identity only so that it
    still loads. Such an entry is UNSUPPORTED for replacement (remove it and add it again); no migration is provided
    or approved (the migration of the owner's disposable development installation is waived)."""
    return data.get(CONF_LOGICAL_ID) or data[CONF_FINGERPRINT]


def parent_identifier(fingerprint: str) -> tuple[str, str]:
    return (DOMAIN, fingerprint)


def child_identifier(fingerprint: str, kind: str, index: int) -> tuple[str, str]:
    return (DOMAIN, f"{fingerprint}:{kind}:{index}")


def parse_child_identifier(identifier: tuple[str, str]) -> tuple[str, str, int] | None:
    """Return (fingerprint, kind, index) for one of our child identifiers."""
    if identifier[0] != DOMAIN or identifier[1].count(":") != 2:
        return None
    fingerprint, kind, index = identifier[1].split(":")
    if kind not in (KIND_INPUT, KIND_OUTPUT, KIND_TEMP) or not index.isdigit():
        return None
    return fingerprint, kind, int(index)


def ensure_parent(hass: HomeAssistant, entry_id: str, ident: Identity, key: str | None = None) -> str:
    reg = dr.async_get(hass)
    parent = reg.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={parent_identifier(key or ident.fingerprint)},
        manufacturer=MANUFACTURER,
        model=ident.model or "Quido",
        name=ident.model or "Quido",
        sw_version=(f"{ident.sw_version}" if ident.sw_version is not None else None),
        hw_version=(f"{ident.hw_version}" if ident.hw_version is not None else None),
        serial_number=f"{ident.product:04d}/{ident.item:04d}",
    )
    return parent.id


def ensure_child(
    hass: HomeAssistant,
    entry_id: str,
    parent_id: str,
    fingerprint: str,
    kind: str,
    index: int,
    hardware_name: str | None,
    fallback_key: str,
) -> str:
    """Create the child on first use only; later calls never rename or move it."""
    reg = dr.async_get(hass)
    ident = child_identifier(fingerprint, kind, index)
    existing = reg.async_get_child_device_by_identifier(ident, entry_id)
    if existing is not None:
        return existing.id
    child = reg.async_get_or_create_child(
        config_entry_id=entry_id,
        identifiers={ident},
        parent_device_id=parent_id,
        name=hardware_name or None,
        translation_key=None if hardware_name else fallback_key,
        translation_placeholders=None if hardware_name else {"index": str(index)},
    )
    return child.id


def gesture_signal(fingerprint: str, channel: int) -> str:
    """Integration-local dispatcher signal carrying the recogniser's GestureEvent of one input of one device."""
    return f"quido_spinel_gesture_{fingerprint}_{channel}"
