"""Device replacement: apply step (Home Assistant side). The preview/plan is ``replacement_plan``, the wording ``replacement_text``.

The replacement keeps the entry, its logical id and therefore every Home Assistant identity; only the PHYSICAL
identity (fingerprint, counts, model, address) moves to the new device. It runs only after the user's explicit
confirmation and sends nothing to a Quido. The reload that follows applies the existing reconnect policies to the new,
verified device (output restore, opt-in notification/counter management), exactly as if the configuration were re-applied.

Two persistent stores are involved (the entry in Home Assistant's config-entry store, this integration's Store). They
cannot be changed atomically, so the order is chosen so that every interruption is recoverable and truthfully reported:

1. claim the target fingerprint (synchronously: two concurrent replacements or a new entry cannot both win);
2. pause the entry's runtime (closes the socket; no more saves, no commands), keep the claim only while needed;
3. save ONE marker "from -> to" into the document that still belongs to the old device (a failure here changes nothing);
4. update the entry (new physical identity) and schedule exactly one reload; the new entry adopts the document lazily.

If 4 never persisted (crash), the old entry still owns a valid document and works; a leftover marker is harmless.
``Store.async_save`` swallows disk write errors inside Home Assistant (logged only), so a "saved" step is no durability
guarantee; this is the accepted, documented limitation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    CONF_ADDRESS,
    CONF_COUNTS,
    CONF_FINGERPRINT,
    CONF_HOST,
    CONF_HW,
    CONF_LOGICAL_ID,
    CONF_MODEL,
    CONF_PORT,
    CONF_SW,
    DOMAIN,
)
from .channel_import import _SUPPRESS_KEY
from .devices import logical_id_of
from .replacement_plan import ReplacementPlan
from .runtime import Identity
from .storage import QuidoStorage, StoreReadOnly, StoreSaveError

_LOGGER = logging.getLogger(__name__)
_OWNER_KEY = f"{DOMAIN}_physical_owners"  # shared with __init__: physical fingerprint -> entry id that owns/claims it


@dataclass
class Outcome:
    """status: done | saved_reload_failed | saved_storage_unusable | blocked | store_problem | store_failed. ``steps`` is the truthful per-step record."""

    status: str
    detail: str = ""
    steps: dict[str, str] = field(default_factory=dict)


def target_owner(hass: HomeAssistant, entry: ConfigEntry, new_fp: str) -> str | None:
    """Why this physical device cannot become the target of ``entry``, or None. Synchronous on purpose."""
    holder = hass.data.get(_OWNER_KEY, {}).get(new_fp)
    if holder is not None and holder != entry.entry_id:
        return "target_owned"
    for other in hass.config_entries.async_entries(DOMAIN, include_ignore=True):
        if other.entry_id != entry.entry_id and new_fp in (other.data.get(CONF_FINGERPRINT), other.unique_id):
            return "target_owned"
    if hass.config_entries.flow.async_progress_by_handler(DOMAIN, match_context={"unique_id": new_fp}):
        return "target_in_progress"
    return None


async def load_storage(hass: HomeAssistant, entry: ConfigEntry) -> QuidoStorage:
    """The entry's storage: the running one, or a fresh read of the same document when the entry is not loaded."""
    if entry.state is ConfigEntryState.LOADED and getattr(entry, "runtime_data", None) is not None:
        return entry.runtime_data.storage
    storage = QuidoStorage(Store(hass, 1, f"{DOMAIN}.{entry.entry_id}"), entry.data[CONF_FINGERPRINT])
    await storage.async_load()
    return storage


def new_entry_data(entry: ConfigEntry, ident: Identity, host: str, port: int) -> dict[str, Any]:
    return {
        **entry.data,
        CONF_LOGICAL_ID: logical_id_of(entry.data),  # unsupported entries without one (see devices.logical_id_of) just keep their fingerprint identity
        CONF_HOST: host,
        CONF_PORT: port,
        CONF_ADDRESS: ident.address,
        CONF_FINGERPRINT: ident.fingerprint,
        CONF_COUNTS: [ident.inputs, ident.outputs, ident.thermometers],
        CONF_MODEL: ident.model,
        CONF_SW: ident.sw_version,
        CONF_HW: ident.hw_version,
    }


async def apply(hass: HomeAssistant, entry: ConfigEntry, plan: ReplacementPlan, ident: Identity) -> Outcome:
    """Perform the confirmed replacement (see the module docstring for the order and the failure semantics)."""
    steps: dict[str, str] = {}
    owners: dict[str, str] = hass.data.setdefault(_OWNER_KEY, {})
    # --- 1. synchronous re-check + claim (no await between the check and the claim)
    if plan.blocked:
        return Outcome("blocked", plan.blocked, steps)
    why = target_owner(hass, entry, plan.new_fp)
    if why:
        return Outcome("blocked", why, steps)
    owners[plan.new_fp] = entry.entry_id
    steps["claim"] = "taken"
    storage: QuidoStorage | None = None
    runtime = None
    committed = False
    try:
        storage = await load_storage(hass, entry)
        if storage.problem:
            steps["store"] = f"unusable:{storage.problem}"
            return Outcome("store_problem", storage.problem, steps)
        # --- 2. stop the live runtime: nothing can save or send from here on
        data = getattr(entry, "runtime_data", None) if entry.state is ConfigEntryState.LOADED else None
        if data is not None:
            runtime = data.runtime
            await runtime.pause()
            steps["runtime"] = "paused"
        else:
            steps["runtime"] = "not_running"
        # --- 3. durable marker in the document of the OLD device
        try:
            await storage.begin_replacement(plan.new_fp)
        except (StoreSaveError, StoreReadOnly) as err:
            steps["store_marker"] = "failed"
            return Outcome("store_failed", str(err), steps)
        steps["store_marker"] = "saved"
        # --- 4. entry takes the new physical identity; one reload
        pending = hass.data.setdefault(_SUPPRESS_KEY, {})
        pending[entry.entry_id] = 1  # the update listener must not add a second reload: this step reloads once itself
        try:
            hass.config_entries.async_update_entry(
                entry, data=new_entry_data(entry, ident, plan.host, plan.port), unique_id=plan.new_fp
            )
        except BaseException:
            pending[entry.entry_id] = 0
            raise
        committed = True
        steps["entry"] = "updated"
        try:
            await hass.config_entries.async_reload(entry.entry_id)
        except Exception as err:  # noqa: BLE001 - reported, never hidden: the entry already points at the new device
            steps["reload"] = f"failed:{type(err).__name__}"
            return Outcome("saved_reload_failed", type(err).__name__, steps)
        finally:
            pending[entry.entry_id] = 0
        if entry.state is not ConfigEntryState.LOADED:
            steps["reload"] = f"not_loaded:{entry.state.value}"
            return Outcome("saved_reload_failed", entry.state.value, steps)
        steps["reload"] = "ok"
        data_after = getattr(entry, "runtime_data", None)
        problem = data_after.storage.problem if data_after is not None else None
        if problem:  # a silently lost marker write (or other damage) is visible here: do not report "done"
            steps["storage"] = problem
            return Outcome("saved_storage_unusable", problem, steps)
        return Outcome("done", "", steps)
    finally:
        if not committed:  # error, refusal or cancellation: nothing changed in the entry; the connection comes back
            if owners.get(plan.new_fp) == entry.entry_id:
                del owners[plan.new_fp]
            if runtime is not None and steps.get("runtime") == "paused":
                steps["runtime"] = "resumed"
                if entry.state is ConfigEntryState.LOADED:
                    hass.async_create_task(runtime.resume())
