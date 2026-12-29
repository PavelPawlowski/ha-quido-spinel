"""Quido Spinel: Home Assistant integration for Papouch Quido I/O modules (TCP server mode)."""

from __future__ import annotations

import asyncio
import functools
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HassJob, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .channel_import import consume_suppression
from .config import parse_counter_poll, parse_notification_policy, parse_options, parse_text_counts
from .const import (
    CONF_ADDRESS,
    CONF_COUNTS,
    CONF_FINGERPRINT,
    CONF_HOST,
    CONF_HW,
    CONF_MODEL,
    CONF_PORT,
    CONF_SW,
    DOMAIN,
    KIND_INPUT,
    KIND_OUTPUT,
    KIND_TEMP,
)
from .devices import child_identifier, ensure_child, ensure_parent, logical_id_of, parent_identifier, parse_child_identifier
from .entity import QuidoData
from .issues import clear_issues, sync_issues
from .runtime import DeviceRuntime, Identity, RuntimeConfig
from .storage import QuidoStorage, StoreReadOnly, StoreSaveError

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.LIGHT,
    Platform.FAN,
    Platform.SIREN,
    Platform.VALVE,
    Platform.BUTTON,
    Platform.EVENT,
]
OUTPUT_DOMAINS = ("switch", "light", "fan", "siren", "valve", "button")
FIRST_CONNECT_TIMEOUT = 20.0
_GATE_KEY = f"{DOMAIN}_shutdown_gate"

type QuidoConfigEntry = ConfigEntry[QuidoData]


def _storage_key(entry: ConfigEntry) -> str:
    return f"{DOMAIN}.{entry.entry_id}"


def _valid_generation(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _stabilize_counter_generations(hass: HomeAssistant, entry: ConfigEntry, meters: dict[int, Any]) -> None:
    """Every counter-profile input carries a stable POSITIVE semantic generation (one-time conservative migration).

    Healthy positive options are never touched. Missing/invalid/zero options are NOT trusted by normalising them to a
    constant: they receive a fresh generation that differs from whatever the already-loaded ledger of that channel
    holds (ledger generation + 1, or 1 when there is none), so the runtime sees a mismatch and takes ONE gap baseline
    (all totals retained) instead of an accidental "match". No device I/O, no hardware action, no managed permission.
    Runs after the store is loaded and before the update listener of this setup exists, so it never triggers a reload.
    """
    raw = entry.options.get("inputs") or {}
    fixed: dict[str, Any] = {}
    for key, cfg in raw.items():
        if not isinstance(cfg, dict) or cfg.get("profile") != "counter" or _valid_generation(cfg.get("counter_generation")):
            continue
        rec = meters.get(int(key)) if str(key).isdigit() else None
        known = rec.get("profile_generation") if isinstance(rec, dict) else None
        fresh = (known + 1) if (isinstance(known, int) and not isinstance(known, bool) and known >= 0) else 1
        fixed[key] = {**cfg, "counter_generation": max(fresh, 1)}
    if fixed:
        hass.config_entries.async_update_entry(entry, options={**entry.options, "inputs": {**raw, **fixed}})


_OWNER_KEY = f"{DOMAIN}_physical_owners"


def _owners(hass: HomeAssistant) -> dict[str, str]:
    return hass.data.setdefault(_OWNER_KEY, {})


async def async_setup_entry(hass: HomeAssistant, entry: QuidoConfigEntry) -> bool:
    """One physical Quido is owned by exactly one running entry (claimed synchronously, before any await).

    The Quido accepts a single client, so a second entry for the same physical unit would only fight for the
    session. The config flow already refuses to create it; this claim also covers entries that were restored,
    imported or replaced concurrently."""
    physical = entry.data[CONF_FINGERPRINT]
    owners = _owners(hass)
    holder = owners.get(physical)
    if holder is not None and holder != entry.entry_id:
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="duplicate_device")
    owners[physical] = entry.entry_id

    def release() -> None:
        if owners.get(physical) == entry.entry_id:
            del owners[physical]

    try:
        ok = await _async_setup_entry(hass, entry)
    except BaseException:
        release()
        raise
    if not ok:
        release()
        return ok
    entry.async_on_unload(release)
    return ok


async def _async_setup_entry(hass: HomeAssistant, entry: QuidoConfigEntry) -> bool:
    gate = shutdown_gate(hass)  # synchronous, before the first await
    _refuse_if_stopping(gate, hass)
    d = entry.data
    fingerprint = d[CONF_FINGERPRINT]  # physical: verified against the device by the runtime on every connection
    lid = logical_id_of(d)  # logical: the key of every Home Assistant identity
    n_in, n_out, n_temp = d[CONF_COUNTS]
    storage = QuidoStorage(Store(hass, 1, _storage_key(entry)), fingerprint)
    await storage.async_load()
    if storage.adopted_from:
        # first start after a device replacement: persist the adopted document under the new physical identity. A
        # failed (or silently swallowed) write is harmless: adoption is derived again from the unchanged document.
        try:
            await storage.save(lambda doc: None)
        except (StoreSaveError, StoreReadOnly):
            _LOGGER.warning("The adopted storage document could not be saved yet; it will be adopted again on the next start")
    _refuse_if_stopping(gate, hass)
    _stabilize_counter_generations(hass, entry, storage.doc.meters)  # persisted before the runtime uses the options
    poll, inputs, outputs = parse_options(entry.options, n_in, n_out)

    holder: dict[str, QuidoData] = {}
    cfg = RuntimeConfig(
        host=d[CONF_HOST],
        port=d[CONF_PORT],
        address=d.get(CONF_ADDRESS),
        fingerprint=fingerprint,
        expected_counts=(n_in, n_out, n_temp),
        inputs=inputs,
        outputs=outputs,
        poll_interval=poll,
        counter_poll_interval=parse_counter_poll(entry.options),
        notification_management=parse_notification_policy(entry.options),
        text_counts=parse_text_counts(d),
    )
    dev_reg = dr.async_get(hass)

    def _input_allowed(ch: int) -> bool:
        child = dev_reg.async_get_child_device_by_identifier(child_identifier(lid, KIND_INPUT, ch), entry.entry_id)
        return not (child is not None and child.disabled_by)

    def _output_allowed(ch: int) -> bool:
        child = dev_reg.async_get_child_device_by_identifier(child_identifier(lid, KIND_OUTPUT, ch), entry.entry_id)
        return not (child is not None and child.disabled_by)

    runtime = DeviceRuntime(
        cfg, storage, on_gesture=lambda ch, ev: holder["data"].dispatch_gesture(ch, ev, hass),
        on_gesture_reset=lambda ch: holder["data"].reset_gesture(ch),
        input_allowed=_input_allowed, output_allowed=_output_allowed
    )
    gate.add(runtime)  # gated from the first moment; removed again on unload / failed setup
    entry.async_on_unload(lambda: gate.discard(runtime))
    parent = dev_reg.async_get_device_by_identifier(parent_identifier(lid), entry.entry_id)
    parent_disabled = bool(parent and parent.disabled_by)
    if not parent_disabled:
        _refuse_if_stopping(gate, hass)
        await runtime.start()
        if not await runtime.wait_first(FIRST_CONNECT_TIMEOUT):
            await runtime.stop()
            raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="cannot_connect")
        if gate.down:
            await runtime.stop()
            raise ConfigEntryNotReady("Home Assistant is stopping")
        if runtime.state.fatal:
            code = runtime.state.fatal
            _issue_only(hass, entry, runtime, storage, inputs, outputs, (n_in, n_out, n_temp))
            await runtime.stop()
            raise ConfigEntryError(translation_domain=DOMAIN, translation_key=code)

    ident = runtime.state.identity or Identity(
        product=int(fingerprint.split("-")[0]),
        item=int(fingerprint.split("-")[1]),
        inputs=n_in,
        outputs=n_out,
        thermometers=n_temp,
        model=d.get(CONF_MODEL),
        hw_version=d.get(CONF_HW),
        sw_version=d.get(CONF_SW),
    )
    parent_id = ensure_parent(hass, entry.entry_id, ident, lid)
    data = QuidoData(
        runtime=runtime,
        storage=storage,
        fingerprint=fingerprint,
        logical_id=lid,
        parent_id=parent_id,
        inputs=inputs,
        outputs=outputs,
        counts=(n_in, n_out, n_temp),
    )
    holder["data"] = data
    entry.runtime_data = data
    _create_children(hass, entry, data)
    for kind, idx in list(data.child_ids):
        child = dev_reg.async_get(data.child_ids[(kind, idx)])
        if child is not None and child.disabled_by:
            _apply_child_enabled(data, kind, idx, False)
    migrations = _prepare_output_migration(hass, data)
    entry.async_on_unload(runtime.add_listener(lambda: sync_issues(hass, entry, data)))
    entry.async_on_unload(
        hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, functools.partial(_device_updated, hass, entry, data))
    )
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _finish_output_migration(hass, migrations, data)
    _remove_orphans(hass, entry, data)
    sync_issues(hass, entry, data)
    if parent_disabled:
        await runtime.pause()
    return True


def _issue_only(hass, entry, runtime, storage, inputs, outputs, counts) -> None:
    data = QuidoData(runtime, storage, entry.data[CONF_FINGERPRINT], "", inputs, outputs, counts)
    sync_issues(hass, entry, data)


def _names(data: QuidoData, kind: str, index: int) -> str | None:
    st = data.runtime.state.names
    if (kind, index) in st:
        return st[(kind, index)]
    rec = data.storage.doc.names.get(index if kind == KIND_INPUT else 1000 + index)
    return rec.get("hw") if rec else None


def _create_children(hass: HomeAssistant, entry: ConfigEntry, data: QuidoData) -> None:
    n_in, n_out, n_temp = data.counts
    for i in range(1, n_in + 1):
        data.child_ids[(KIND_INPUT, i)] = ensure_child(
            hass, entry.entry_id, data.parent_id, data.ident_key, KIND_INPUT, i, _names(data, KIND_INPUT, i), "input"
        )
    for o in range(1, n_out + 1):
        key = f"output_{data.outputs[o].type}"
        data.child_ids[(KIND_OUTPUT, o)] = ensure_child(
            hass, entry.entry_id, data.parent_id, data.ident_key, KIND_OUTPUT, o, _names(data, KIND_OUTPUT, o), key
        )
    for t in range(1, n_temp + 1):
        data.child_ids[(KIND_TEMP, t)] = ensure_child(
            hass, entry.entry_id, data.parent_id, data.ident_key, KIND_TEMP, t, None, "temperature"
        )


def _apply_child_enabled(data: QuidoData, kind: str, index: int, enabled: bool) -> None:
    key = (kind, index)
    if enabled:
        data.disabled_children.discard(key)
    else:
        data.disabled_children.add(key)
    if kind == KIND_INPUT:
        data.runtime.set_input_enabled(index, enabled)
    elif kind == KIND_OUTPUT:
        data.runtime.controller.set_enabled(index, enabled)
    if enabled:
        data.runtime._trigger_rebootstrap()  # re-enable: fresh identity and state recovery first


@callback
def _device_updated(hass: HomeAssistant, entry: ConfigEntry, data: QuidoData, event: Event) -> None:
    if event.data.get("action") != "update" or "disabled_by" not in event.data.get("changes", {}):
        return
    device = dr.async_get(hass).async_get(event.data["device_id"])
    if device is None:
        return
    for ident in device.identifiers:
        if ident == parent_identifier(data.ident_key):
            hass.async_create_task(
                data.runtime.pause() if device.disabled_by else data.runtime.resume(), eager_start=False
            )
            return
        parsed = parse_child_identifier(ident)
        if parsed and parsed[0] == data.ident_key:
            _apply_child_enabled(data, parsed[1], parsed[2], device.disabled_by is None)
            data.runtime._publish()
            return


class ShutdownGate:
    """One per Home Assistant instance: the terminal "Home Assistant is stopping" latch plus every live runtime.

    Registered through the public ``async_add_shutdown_job`` the first time the integration is touched (component
    setup or the very first line of an entry setup, before any await), so it exists for every entry setup that is
    still under construction. Shutdown jobs run before ``EVENT_HOMEASSISTANT_STOP`` and ``hass.is_stopping`` is still
    False at that stage (HA 2026.11.0 and 2026.11.3), so the latch is the only signal. A normal unload/reload never
    sets it. Limit: an entry set up for the first time on this instance after HA already launched its shutdown jobs
    (and before STOP) has no signal available.
    """

    def __init__(self) -> None:
        self.down = False
        self.runtimes: set[DeviceRuntime] = set()

    def add(self, runtime: DeviceRuntime) -> None:
        self.runtimes.add(runtime)
        if self.down:
            runtime.begin_shutdown()

    def discard(self, runtime: DeviceRuntime) -> None:
        self.runtimes.discard(runtime)

    @callback
    def begin(self, *_args: Any) -> None:
        """Synchronous, idempotent: gate every runtime (also the ones still starting) before anything can await."""
        self.down = True
        for runtime in list(self.runtimes):
            runtime.begin_shutdown()

    async def close(self) -> None:
        """Close the sockets without waiting for any device (cancels, never awaits a reply)."""
        await asyncio.gather(*(rt.stop() for rt in list(self.runtimes)), return_exceptions=True)


def shutdown_gate(hass: HomeAssistant) -> ShutdownGate:
    gate = hass.data.get(_GATE_KEY)
    if gate is None:
        gate = hass.data[_GATE_KEY] = ShutdownGate()
        hass.async_add_shutdown_job(HassJob(gate.begin, "quido_spinel shutdown gate"))  # callback: runs inline
        hass.async_add_shutdown_job(HassJob(gate.close, "quido_spinel shutdown close"))
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, gate.begin)  # backstop
    return gate


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)  # configured through the UI only; a YAML key is ignored with an error


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    shutdown_gate(hass)  # as early as the integration is loaded
    return True


def _refuse_if_stopping(gate: ShutdownGate, hass: HomeAssistant) -> None:
    if gate.down or hass.is_stopping:
        raise ConfigEntryNotReady("Home Assistant is stopping")


async def _options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if consume_suppression(hass, entry.entry_id):  # a YAML import saved these options and performs its own single reload
        return
    hass.config_entries.async_schedule_reload(entry.entry_id)


def _prepare_output_migration(hass: HomeAssistant, data: QuidoData) -> dict:
    """Output type changed: drop the old-domain entity, remember its user name for the new one."""
    ent_reg = er.async_get(hass)
    pending: dict[tuple[str, str], tuple[str | None, str | None]] = {}
    for ch, cfg in data.outputs.items():
        uid = f"{data.ident_key}_output_{ch}_control"
        for domain in OUTPUT_DOMAINS:
            if domain == cfg.type:
                continue
            eid = ent_reg.async_get_entity_id(domain, DOMAIN, uid)
            if eid:
                reg_entry = ent_reg.async_get(eid)
                pending[(cfg.type, uid)] = (reg_entry.name, reg_entry.area_id)
                ent_reg.async_remove(eid)
    return pending


def _finish_output_migration(hass: HomeAssistant, pending: dict, data: QuidoData) -> None:
    ent_reg = er.async_get(hass)
    for (domain, uid), (name, area) in pending.items():
        eid = ent_reg.async_get_entity_id(domain, DOMAIN, uid)
        if eid and (name or area):
            ent_reg.async_update_entity(eid, name=name, area_id=area)


def _beyond_hardware(data: QuidoData, unique_id: str) -> bool:
    """The entity belongs to a channel the CURRENT hardware does not have (a smaller replacement device).

    It is not provided any more but never deleted automatically: its registry record keeps the entity id, name, area
    and disabled state for a later device that has the channel again. Only the user removes it."""
    prefix = f"{data.ident_key}_"
    if not unique_id.startswith(prefix):
        return False
    parts = unique_id[len(prefix):].split("_", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        return False
    counts = {KIND_INPUT: data.counts[0], KIND_OUTPUT: data.counts[1], KIND_TEMP: data.counts[2]}
    return parts[0] in counts and int(parts[1]) > counts[parts[0]]


def _remove_orphans(hass: HomeAssistant, entry: ConfigEntry, data: QuidoData) -> None:
    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.unique_id not in data.expected_uids and not _beyond_hardware(data, ent.unique_id):
            ent_reg.async_remove(ent.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: QuidoConfigEntry) -> bool:
    data = entry.runtime_data
    data.runtime.prepare_unload()  # synchronous: cancel gestures BEFORE the first blocking await
    try:
        unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    except BaseException:
        data.runtime.cancel_unload()  # still loaded: stay UNARMED, re-arm on a known release
        raise
    if unloaded:
        await data.runtime.stop()  # never switches an output
    else:
        data.runtime.cancel_unload()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Config entry deleted (not reload, not uninstall): forget the persisted targets, send nothing."""
    await Store(hass, 1, _storage_key(entry)).async_remove()
    clear_issues(hass, entry.entry_id)
