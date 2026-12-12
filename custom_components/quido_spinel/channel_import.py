"""Channel configuration export/import against a live config entry (Home Assistant layer).

Flow of an import: parse + structural validation (``yaml_io``, no state read) -> ``build_plan`` (reads the current options, the
device/area registries and the output controller, writes NOTHING) -> the user confirms the rendered preview -> ``apply_plan``
re-builds the plan, refuses to continue when it no longer equals the confirmed one (``token``), then writes.

Write order (HA options and registries are separate stores, this is NOT a transaction and is never reported as one):
 1. output controller transitions (``begin_type_change`` / ``set_authority``: Store only, never a relay command), only for outputs
    whose semantics really change - the same calls the options flow makes;
 2. device-registry names/areas (undone on failure);
 3. config-entry options (``async_update_entry``; HA persists config entries asynchronously, a later disk failure cannot be seen here);
 4. ONE standard reload of the config entry, only when the options really changed. Its outcome is checked and reported.
No hardware write is performed here. The reload may cause the integration's existing, separately opted-in writes
(notification management, managed counter edge, re-applying a stored requested output state) - the preview lists them.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from .config import parse_input, parse_notification_policy, parse_output
from .const import CONF_COUNTS, DOMAIN, KIND_INPUT, KIND_OUTPUT, OPT_INPUTS, OPT_OUTPUTS, PLATFORM_FOR_TYPE
from .controller import CommandRejected, TransitionRequest, TransitionUndo
from .devices import child_identifier, logical_id_of
from .models import PERSISTENT_TYPES, SAME_SEMANTICS
from .yaml_io import (
    ChannelsDocument,
    DocumentError,
    Issue,
    channel_key,
    dump_yaml,
    input_row,
    output_row,
    parse_channels_yaml,
)

_SUPPRESS_KEY = f"{DOMAIN}_import_suppress"
_LOCK_KEY = f"{DOMAIN}_import_locks"
INPUT_DOMAIN = {"binary": "binary_sensor", "counter": "sensor", "gestures": "event"}


def device_classes() -> list[str]:
    return [c.value for c in BinarySensorDeviceClass]


def parse_text(text: Any) -> ChannelsDocument:
    return parse_channels_yaml(text, device_classes())


# ---------------------------------------------------------------- registry views


def _counts(entry: ConfigEntry) -> tuple[int, int]:
    n_in, n_out, _ = entry.data[CONF_COUNTS]
    return n_in, n_out


def _device(hass: HomeAssistant, entry: ConfigEntry, kind: str, ch: int):
    return dr.async_get(hass).async_get_child_device_by_identifier(
        child_identifier(logical_id_of(entry.data), kind, ch), entry.entry_id
    )


def _area_name(hass: HomeAssistant, area_id: str | None) -> str:
    if not area_id:
        return ""
    area = ar.async_get(hass).async_get_area(area_id)
    return area.name if area else ""


def resolve_area(hass: HomeAssistant, name: str) -> tuple[str | None, str | None]:
    """Name -> (area_id, problem). ``problem`` is ``missing`` or ``ambiguous``; an empty name is (None, None)."""
    if not name:
        return None, None
    areas = list(ar.async_get(hass).async_list_areas())
    exact = [a for a in areas if a.name == name]
    if len(exact) == 1:
        return exact[0].id, None
    if len(exact) > 1:
        return None, "ambiguous"
    key = "".join(name.casefold().split())
    loose = [a for a in areas if "".join(a.name.casefold().split()) == key]
    if len(loose) == 1:
        return loose[0].id, None
    return None, "ambiguous" if loose else "missing"


# ---------------------------------------------------------------- export


def export_text(hass: HomeAssistant, entry: ConfigEntry) -> str:
    n_in, n_out = _counts(entry)
    ins_raw, outs_raw = entry.options.get(OPT_INPUTS) or {}, entry.options.get(OPT_OUTPUTS) or {}

    def label(kind: str, ch: int) -> tuple[str, str]:
        dev = _device(hass, entry, kind, ch)
        return (dev.name_by_user or "", _area_name(hass, dev.area_id)) if dev else ("", "")

    return dump_yaml(
        [input_row(i, ins_raw.get(str(i)), *label(KIND_INPUT, i)) for i in range(1, n_in + 1)],
        [output_row(o, outs_raw.get(str(o)), *label(KIND_OUTPUT, o)) for o in range(1, n_out + 1)],
    )


# ---------------------------------------------------------------- plan


@dataclass
class OutputOp:
    channel: int
    old_type: str
    new_type: str
    old_authority: str
    new_authority: str
    semantic: bool  # a type/authority change that needs the controller (epoch/tombstone)


@dataclass
class RegistryChange:
    kind: str
    channel: int
    device_id: str
    name: tuple[str | None, str | None] | None = None  # (old name_by_user, new)
    area: tuple[str | None, str | None] | None = None  # (old area_id, new)


@dataclass
class ChannelLine:
    kind: str
    channel: int
    notes: list[tuple[str, tuple[tuple[str, Any], ...]]] = field(default_factory=list)

    def add(self, code: str, **p: Any) -> None:
        self.notes.append((code, tuple(sorted(p.items()))))


@dataclass
class ImportPlan:
    document: ChannelsDocument
    blocking: list[Issue] = field(default_factory=list)
    lines: list[ChannelLine] = field(default_factory=list)
    unchanged: int = 0
    applied_inputs: int = 0
    applied_outputs: int = 0
    omitted_inputs: list[int] = field(default_factory=list)
    omitted_outputs: list[int] = field(default_factory=list)
    counts: tuple[int, int] = (0, 0)
    new_options: dict[str, Any] = field(default_factory=dict)
    options_changed: bool = False
    registry: list[RegistryChange] = field(default_factory=list)
    ops: list[OutputOp] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)  # hardware / entity consequences
    needs_hardware_confirmation: bool = False
    token: str = ""

    @property
    def has_changes(self) -> bool:
        return self.options_changed or bool(self.registry)


def _canon(value: Any) -> Any:
    return json.loads(json.dumps(value, sort_keys=True, default=str))


def build_plan(hass: HomeAssistant, entry: ConfigEntry, doc: ChannelsDocument) -> ImportPlan:
    """Pure read of the current state: the preview AND the commit-time re-check use this single function."""
    n_in, n_out = _counts(entry)
    plan = ImportPlan(doc, counts=(n_in, n_out))
    data = getattr(entry, "runtime_data", None)
    ctrl = data.runtime.controller if data else None
    options = dict(entry.options)
    new_inputs = {k: dict(v) for k, v in (options.get(OPT_INPUTS) or {}).items()}
    new_outputs = {k: dict(v) for k, v in (options.get(OPT_OUTPUTS) or {}).items()}
    used_areas: dict[str, str | None] = {}
    device_facts: dict[str, Any] = {}

    def area_id_for(name: str, path: str) -> str | None:
        if name not in used_areas:
            area_id, problem = resolve_area(hass, name)
            used_areas[name] = area_id
            if problem:
                plan.blocking.append(Issue("area_" + problem, path, (("area", name),)))
        return used_areas[name]

    def registry_step(kind: str, ch: int, name: str, area: str, line: ChannelLine, path: str) -> None:
        dev = _device(hass, entry, kind, ch)
        want_area = area_id_for(area, path)
        if dev is None:
            device_facts[f"{kind}{ch}"] = None
            if name or area:
                plan.blocking.append(Issue("device_missing", path, ()))
            return
        device_facts[f"{kind}{ch}"] = [dev.id, dev.name_by_user, dev.area_id]
        change = RegistryChange(kind, ch, dev.id)
        if (dev.name_by_user or "") != name:
            change.name = (dev.name_by_user, name or None)
            line.add("name", old=dev.name_by_user or "", new=name)
        if (dev.area_id or None) != want_area and not (area and want_area is None):
            change.area = (dev.area_id, want_area)
            line.add("area", old=_area_name(hass, dev.area_id), new=area)
        if change.name or change.area:
            plan.registry.append(change)

    # ---- inputs
    for ch in sorted(doc.inputs):
        rec = doc.inputs[ch]
        if ch > n_in:
            plan.omitted_inputs.append(ch)
            continue
        plan.applied_inputs += 1
        line = ChannelLine(KIND_INPUT, ch)
        old_raw = (options.get(OPT_INPUTS) or {}).get(str(ch)) or {}
        old_cfg, new_cfg = parse_input(old_raw), parse_input(rec.options)
        if _canon(input_row(ch, old_raw, "", "")) != _canon(input_row(ch, rec.options, "", "")):
            new = dict(rec.options)
            gen = old_raw.get("counter_generation")
            if new["profile"] == "counter" and old_cfg.profile == "counter" and isinstance(gen, int) and not isinstance(gen, bool) and gen >= 1:
                new["counter_generation"] = gen  # same profile: the persisted ledger generation stays valid
            new_inputs[str(ch)] = new
            plan.options_changed = True
            line.add("settings")
            if old_cfg.profile != new_cfg.profile:
                line.add("profile", old=old_cfg.profile, new=new_cfg.profile)
                if INPUT_DOMAIN[old_cfg.profile] != INPUT_DOMAIN[new_cfg.profile]:
                    line.add("domain", old=INPUT_DOMAIN[old_cfg.profile], new=INPUT_DOMAIN[new_cfg.profile])
                if old_cfg.profile == "counter":
                    line.add("counter_kept")
            if new_cfg.profile == "counter" and old_cfg.profile == "counter":
                oc, nc = old_cfg.counter, new_cfg.counter
                if (oc.unit_kind, oc.coefficient) != (nc.unit_kind, nc.coefficient) and (oc.unit_kind or nc.unit_kind):
                    line.add("metrology")
            if new_cfg.profile == "counter" and new_cfg.counter.management == "managed":
                oc = old_cfg.counter
                if not (old_cfg.profile == "counter" and oc.management == "managed" and oc.edge == new_cfg.counter.edge):
                    plan.needs_hardware_confirmation = True
                    line.add("edge_write", edge=new_cfg.counter.edge)
        registry_step(KIND_INPUT, ch, rec.name, rec.area, line, f"inputs.{channel_key(ch)}.area")
        if line.notes:
            plan.lines.append(line)
        else:
            plan.unchanged += 1

    # ---- outputs
    for ch in sorted(doc.outputs):
        rec = doc.outputs[ch]
        if ch > n_out:
            plan.omitted_outputs.append(ch)
            continue
        plan.applied_outputs += 1
        line = ChannelLine(KIND_OUTPUT, ch)
        old_raw = (options.get(OPT_OUTPUTS) or {}).get(str(ch)) or {}
        old_cfg = parse_output(old_raw)
        new = dict(rec.options)
        new["mode_epoch"] = old_cfg.mode_epoch
        if _canon(output_row(ch, old_raw, "", "")) != _canon(output_row(ch, rec.options, "", "")):
            new_outputs[str(ch)] = new
            plan.options_changed = True
            line.add("settings")
            nt, na = new["type"], new["authority"]
            if nt != old_cfg.type:
                line.add("type", old=old_cfg.type, new=nt)
                if PLATFORM_FOR_TYPE[nt] != PLATFORM_FOR_TYPE[old_cfg.type]:
                    line.add("domain", old=PLATFORM_FOR_TYPE[old_cfg.type], new=PLATFORM_FOR_TYPE[nt])
            type_semantic = nt != old_cfg.type and not (old_cfg.type in SAME_SEMANTICS and nt in SAME_SEMANTICS)
            auth_change = na != old_cfg.authority and nt != "button"
            if type_semantic or auth_change:
                plan.ops.append(OutputOp(ch, old_cfg.type, nt, old_cfg.authority, na, type_semantic))
                line.add("output_reset")
        registry_step(KIND_OUTPUT, ch, rec.name, rec.area, line, f"outputs.{channel_key(ch)}.area")
        if line.notes:
            plan.lines.append(line)
        else:
            plan.unchanged += 1

    # ---- preflight of controller transitions (no write)
    if plan.ops:
        if ctrl is None:
            plan.blocking.append(Issue("entry_not_loaded", "", ()))
        else:
            if ctrl.storage.problem:
                plan.blocking.append(Issue("store_problem", "", ()))
            for op in plan.ops:
                if ctrl.view(op.channel).guard_state != "none":
                    plan.blocking.append(Issue("pulse_running", f"outputs.{channel_key(op.channel)}", ()))
                if op.new_authority == "ha" and op.new_type != "button" and op.old_authority != "ha":
                    if not (ctrl.link.online and ctrl.link.identity_ok):
                        plan.blocking.append(Issue("device_offline", f"outputs.{channel_key(op.channel)}", ()))

    plan.new_options = {**options, OPT_INPUTS: new_inputs, OPT_OUTPUTS: new_outputs}
    plan.warnings = _hardware_warnings(plan, entry, ctrl)
    facts = {
        "options": _canon(dict(entry.options)),
        "counts": [n_in, n_out],
        "devices": device_facts,
        "areas": used_areas,
        "ops": [(o.channel, o.old_type, o.new_type, o.old_authority, o.new_authority) for o in plan.ops],
        "warnings": [(w.code, w.path, w.params) for w in plan.warnings],
        "blocking": [(b.code, b.path, b.params) for b in plan.blocking],
        "hw_confirm": plan.needs_hardware_confirmation,
        "state": entry.state.value,
    }
    plan.token = hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()
    return plan


def _hardware_warnings(plan: ImportPlan, entry: ConfigEntry, ctrl: Any) -> list[Issue]:
    """What a reload may make the integration write to the Quido, from the REAL current data (only if a reload will happen)."""
    out: list[Issue] = []
    if not plan.has_changes:
        return out
    if parse_notification_policy(entry.options) == "automatic":
        out.append(Issue("hw_notifications", "", ()))
    managed = []
    for key, raw in sorted((plan.new_options.get(OPT_INPUTS) or {}).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        cfg = parse_input(raw)
        if cfg.profile == "counter" and cfg.counter.management == "managed" and key.isdigit() and int(key) <= plan.counts[0]:
            managed.append(int(key))
    if managed:
        out.append(Issue("hw_counter_edge", "", (("channels", ", ".join(map(str, managed))),)))
    if ctrl is not None:
        changed = {op.channel for op in plan.ops}
        redo = []
        for ch, cfg in sorted(ctrl.cfg.items()):
            if ch in changed or cfg.type not in PERSISTENT_TYPES or cfg.authority != "ha":
                continue
            v = ctrl.view(ch)
            if v.desired is not None and v.state is not None and v.desired != v.state and not (v.conflict or v.suspended):
                redo.append(ch)
        if redo:
            out.append(Issue("hw_output_reapply", "", (("channels", ", ".join(map(str, redo))),)))
    return out


# ---------------------------------------------------------------- apply


@dataclass
class ApplyResult:
    status: str  # done | stale | blocked | failed | saved_reload_failed
    stage: str = ""
    detail: str = ""
    saved: dict[str, Any] = field(default_factory=dict)
    plan: ImportPlan | None = None


def _lock(hass: HomeAssistant, entry_id: str) -> asyncio.Lock:
    return hass.data.setdefault(_LOCK_KEY, {}).setdefault(entry_id, asyncio.Lock())


def consume_suppression(hass: HomeAssistant, entry_id: str) -> bool:
    """Called by the update listener: True once for an options write made by an import that does its own single reload."""
    pending = hass.data.get(_SUPPRESS_KEY)
    if pending and pending.get(entry_id):
        pending[entry_id] = 0
        return True
    return False


def _options_fingerprint(hass: HomeAssistant, entry: ConfigEntry, plan: ImportPlan) -> str:
    devs = []
    for c in plan.registry:
        d = dr.async_get(hass).async_get(c.device_id)
        devs.append([c.device_id, d.name_by_user if d else None, d.area_id if d else None])
    return json.dumps([_canon(dict(entry.options)), devs], sort_keys=True, default=str)


async def apply_import(
    hass: HomeAssistant, entry: ConfigEntry, doc: ChannelsDocument, token: str, *, hardware_confirmed: bool
) -> ApplyResult:
    async with _lock(hass, entry.entry_id):
        plan = build_plan(hass, entry, doc)
        if plan.token != token:
            return ApplyResult("stale", plan=plan)
        if plan.blocking:
            return ApplyResult("blocked", plan=plan)
        if not plan.has_changes:
            return ApplyResult("no_change", plan=plan)
        if plan.needs_hardware_confirmation and not hardware_confirmed:
            return ApplyResult("blocked", "hardware_confirmation", plan=plan)
        try:
            before = _options_fingerprint(hass, entry, plan)
            reg = dr.async_get(hass)
        except Exception as err:  # noqa: BLE001 - nothing has been written yet
            unknown = [f"{c.kind} {c.channel}" for c in plan.registry]
            return ApplyResult("failed", "registry", type(err).__name__, {"registry_unknown": unknown}, plan)
        saved: dict[str, Any] = {"outputs_transitions": [], "registry": 0, "registry_channels": [], "registry_unknown": [], "baselines": [], "options": False}
        data = getattr(entry, "runtime_data", None)
        new_options = json.loads(json.dumps(plan.new_options))  # private copy
        undo: list[Callable[[], None]] = []
        applied_ops: list[OutputOp] = []

        async def fail(stage: str, detail: str) -> ApplyResult:
            """Take back what can be taken back, then describe the REAL state (read from the registries/controller), never a guess."""
            _undo(undo)
            left, unknown = _registry_leftover(hass, plan)
            saved["registry"], saved["registry_channels"], saved["registry_unknown"] = len(left), left, unknown
            if applied_ops:
                try:
                    outcome = await data.runtime.controller.rollback_transitions(
                        [TransitionUndo(o.channel, parse_output(plan_old_outputs.get(str(o.channel))).mode_epoch, o.old_authority) for o in applied_ops]
                    )
                    # a channel without a baseline stays without a requested state (tombstone) until a real hardware read; say which
                    saved["baselines"] = sorted(c for c, st in outcome.items() if st in ("pending_read", "store_failed"))
                except Exception:  # noqa: BLE001 - reported: the markers stay and a reload reconciles them
                    saved["outputs_transitions"] = [o.channel for o in applied_ops]
            return ApplyResult("failed", stage, detail, saved, plan)

        plan_old_outputs = dict(entry.options.get(OPT_OUTPUTS) or {})
        # 1. controller transitions: ONE Store save for all of them (Store only, no relay command); a failure changes nothing
        if plan.ops:
            ctrl = data.runtime.controller
            try:
                epochs = await ctrl.apply_transitions([TransitionRequest(o.channel, o.new_type, o.new_authority) for o in plan.ops])
            except (CommandRejected, ValueError) as err:
                return ApplyResult("failed", "outputs", getattr(err, "reason", type(err).__name__), saved, plan)
            applied_ops = list(plan.ops)
            for op in plan.ops:
                new_options[OPT_OUTPUTS][str(op.channel)]["mode_epoch"] = epochs[op.channel]
        # 2. the world must not have changed while we awaited the controller (options, the touched devices)
        try:
            changed_meanwhile = _options_fingerprint(hass, entry, plan) != before
        except Exception as err:  # noqa: BLE001
            return await fail("registry", type(err).__name__)
        if changed_meanwhile:
            return await fail("concurrent", "")
        # 3. device names/areas (undone on failure; what really stayed is read back and reported)
        try:
            for c in plan.registry:
                dev = reg.async_get(c.device_id)
                if dev is None:
                    raise LookupError(c.device_id)
                kwargs: dict[str, Any] = {}
                if c.name:
                    kwargs["name_by_user"] = c.name[1]
                if c.area:
                    kwargs["area_id"] = c.area[1]
                back = {k: (dev.name_by_user if k == "name_by_user" else dev.area_id) for k in kwargs}
                undo.append(lambda i=c.device_id, b=back: _restore_device(reg, i, b))
                reg.async_update_child_device(c.device_id, **kwargs)
        except Exception as err:  # noqa: BLE001
            return await fail("registry", type(err).__name__)
        # 4. config-entry options (only when they differ); the update listener is told not to reload, we reload once below
        pending = hass.data.setdefault(_SUPPRESS_KEY, {})
        if plan.options_changed:
            pending[entry.entry_id] = 1
            try:
                changed = hass.config_entries.async_update_entry(entry, options=new_options)
            except Exception as err:  # noqa: BLE001
                pending[entry.entry_id] = 0
                return await fail("options", type(err).__name__)
            saved["options"] = bool(changed)
            if not changed:
                pending[entry.entry_id] = 0
        saved["registry"] = len(plan.registry)
        # 5. ONE standard reload for any real change (options and/or names/areas); its result is checked, never assumed
        try:
            await hass.config_entries.async_reload(entry.entry_id)
        except Exception as err:  # noqa: BLE001
            return ApplyResult("saved_reload_failed", "reload", type(err).__name__, saved, plan)
        finally:
            pending[entry.entry_id] = 0
        if entry.state is not ConfigEntryState.LOADED:
            return ApplyResult("saved_reload_failed", "reload", entry.state.value, saved, plan)
        unverified = _unverified_outputs(entry, plan)
        if unverified:
            saved["unverified"] = unverified
            return ApplyResult("done_unverified", "store", "", saved, plan)
        return ApplyResult("done", saved=saved, plan=plan)


def _unverified_outputs(entry: ConfigEntry, plan: ImportPlan) -> list[int]:
    """Output channels of this import that the restarted integration could not take over cleanly (observable, not a guarantee).

    Home Assistant's Store logs a failed disk write and does NOT raise (accepted, documented limit): the tombstone/epoch saved by the
    import may then be missing after the reload and start-up suspends the channel (``mode_epoch_mismatch`` / ``authority_mismatch``).
    This only reports such an observable mismatch; a lost write that leaves no mismatch cannot be detected."""
    data = getattr(entry, "runtime_data", None)
    if data is None or not plan.ops:
        return []
    bad = []
    ctrl = data.runtime.controller
    for op in plan.ops:
        if op.channel in ctrl.cfg and (ctrl.view(op.channel).suspended or op.channel in data.storage.doc.transitions):
            bad.append(op.channel)
    return sorted(bad)


def _restore_device(reg: Any, device_id: str, back: dict[str, Any]) -> None:
    try:
        reg.async_update_child_device(device_id, **back)
    except Exception:  # noqa: BLE001 - try each attribute alone before giving up
        for key, value in back.items():
            try:
                reg.async_update_child_device(device_id, **{key: value})
            except Exception:  # noqa: BLE001
                pass


def _registry_leftover(hass: HomeAssistant, plan: ImportPlan) -> tuple[list[str], list[str]]:
    """Channels whose device still carries the import's name/area (read from the real registry) and channels that cannot be read.

    If the registry itself is unavailable every relevant channel is *unknown* (never "0 changed", never an exception)."""
    left: list[str] = []
    unknown: list[str] = []
    try:
        reg = dr.async_get(hass)
    except Exception:  # noqa: BLE001
        return [], [f"{c.kind} {c.channel}" for c in plan.registry]
    for c in plan.registry:
        label = f"{c.kind} {c.channel}"
        try:
            dev = reg.async_get(c.device_id)
        except Exception:  # noqa: BLE001
            dev = None
        if dev is None:
            unknown.append(label)
        elif (c.name and (dev.name_by_user or None) != (c.name[0] or None)) or (c.area and (dev.area_id or None) != (c.area[0] or None)):
            left.append(label)
    return left, unknown


def _undo(undo: list[Callable[[], None]]) -> None:
    for fn in reversed(undo):
        try:
            fn()
        except Exception:  # noqa: BLE001 - best effort; the real state is read back afterwards
            pass
