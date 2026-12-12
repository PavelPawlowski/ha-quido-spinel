"""Replacement preview as pure data: channel matching and the physical effects of the reload that follows.

No Home Assistant objects and no I/O: the plan is built from the entry's stored data/options, the stored document and
the identity a read-only probe returned. Nothing here (or in the wizard preview) writes to a Quido.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .config import parse_input, parse_output
from .models import AUTHORITY_HA, PERSISTENT_TYPES, StoreDoc
from .runtime import Identity

MAX_COUNTER_INPUT = 60  # hardware pulse counters exist on inputs 1..60 (see protocol.md)


@dataclass(frozen=True)
class ChannelDiff:
    """Channels are matched by direction and physical index: 1..min(old, new) are common."""

    common: int
    new: tuple[int, ...] = ()  # exist only on the target: created as a newly added device with normal defaults
    missing: tuple[int, ...] = ()  # exist only on the current device: no longer provided, never deleted from Home Assistant


def diff(old: int, new: int) -> ChannelDiff:
    return ChannelDiff(min(old, new), tuple(range(old + 1, new + 1)), tuple(range(new + 1, old + 1)))


@dataclass(frozen=True)
class ReplacementPlan:
    old_fp: str
    new_fp: str
    old_counts: tuple[int, int, int]
    new_counts: tuple[int, int, int]
    old_model: str | None
    new_model: str | None
    same_model: bool
    inputs: ChannelDiff
    outputs: ChannelDiff
    temperatures: ChannelDiff
    restore_outputs: tuple[tuple[int, bool], ...]  # (channel, requested ON) the reload may re-apply on the target
    notifications_automatic: bool
    managed_counters: tuple[int, ...]  # managed counter edge: the reload may write 0x6A on the target
    counter_inputs: tuple[int, ...]  # counters that will take a fresh baseline on the target
    counter_missing: tuple[int, ...]  # counter ledgers of channels the target lacks (kept, baseline again on return)
    host: str
    port: int
    blocked: str | None
    token: str


def build_plan(
    data: Mapping[str, Any], options: Mapping[str, Any], doc: StoreDoc, ident: Identity, host: str, port: int
) -> ReplacementPlan:
    old_counts = tuple(data["counts"])
    new_counts = (ident.inputs, ident.outputs, ident.thermometers)
    ins_raw = options.get("inputs") or {}
    outs_raw = options.get("outputs") or {}
    restore: list[tuple[int, bool]] = []
    for ch in range(1, ident.outputs + 1):
        cfg = parse_output(outs_raw.get(str(ch)))
        rec = doc.outputs.get(ch)
        if (
            rec is not None
            and rec.desired is not None
            and cfg.type in PERSISTENT_TYPES
            and cfg.authority == AUTHORITY_HA
            and not rec.suspended
            and not rec.conflict
        ):
            restore.append((ch, bool(rec.desired)))
    parsed = {i: parse_input(ins_raw.get(str(i))) for i in range(1, ident.inputs + 1)}
    managed = tuple(
        i for i, c in parsed.items() if i <= MAX_COUNTER_INPUT and c.profile == "counter" and c.counter.management == "managed"
    )
    counters = tuple(i for i, c in parsed.items() if i <= MAX_COUNTER_INPUT and c.profile == "counter")
    ledgers = {int(k) for k in doc.meters}
    configured = {
        int(k) for k, v in ins_raw.items() if str(k).isdigit() and isinstance(v, Mapping) and v.get("profile") == "counter"
    }
    cmissing = tuple(sorted(k for k in ledgers | configured if k > ident.inputs))
    old_fp = data["fingerprint"]
    blocked = "same_device" if ident.fingerprint == old_fp else None
    relevant = {
        "data": {k: data[k] for k in sorted(data)},
        "options": options,
        "ident": [ident.fingerprint, new_counts, ident.model, ident.sw_version, ident.hw_version, ident.address],
        "target": [host, port],
        "outputs": {
            str(ch): [r.desired, r.conflict, r.suspended, r.authority, r.mode_epoch] for ch, r in sorted(doc.outputs.items())
        },
    }
    token = hashlib.sha256(json.dumps(relevant, sort_keys=True, default=str).encode()).hexdigest()
    return ReplacementPlan(
        old_fp=old_fp,
        new_fp=ident.fingerprint,
        old_counts=old_counts,  # type: ignore[arg-type]
        new_counts=new_counts,
        old_model=data.get("model"),
        new_model=ident.model,
        same_model=data.get("model") == ident.model and old_counts == new_counts,
        inputs=diff(old_counts[0], ident.inputs),
        outputs=diff(old_counts[1], ident.outputs),
        temperatures=diff(old_counts[2], ident.thermometers),
        restore_outputs=tuple(restore),
        notifications_automatic=options.get("notification_management") == "automatic",
        managed_counters=managed,
        counter_inputs=counters,
        counter_missing=cmissing,
        host=host,
        port=port,
        blocked=blocked,
        token=token,
    )
