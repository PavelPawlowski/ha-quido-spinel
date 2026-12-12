"""Persistent records for outputs, pulse guards, mode transitions.

Requested state (``TargetRecord.desired``) is never the hardware readback; pulse protection is RAM-only (0.1.3); counters live in
``metering.MeterLedger``; gestures are never persisted.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any

OUTPUT_TYPES = ("switch", "light", "fan", "siren", "valve", "button")
PERSISTENT_TYPES = ("switch", "light", "fan", "siren", "valve")
# Persistent boolean output domains share ON/OFF semantics (valve: explicit mapping ON=open, OFF=closed),
# so a presentation change between them preserves the stored target. Only pulse<->persistent and an
# authority change are semantic changes (new epoch + fresh baseline).
SAME_SEMANTICS = frozenset({"switch", "light", "fan", "siren", "valve"})
AUTHORITY_HA = "ha"
AUTHORITY_DEVICE = "device"
AUTHORITIES = (AUTHORITY_HA, AUTHORITY_DEVICE)
PULSE_MODES = ("wait", "restart")  # per pulse output; wait is the compatible default


def _check(cls_name: str, data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{cls_name}: not a mapping")
    return data


def _int(v: Any, name: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"{name} must be int")
    return v


def _opt_bool(v: Any, name: str) -> bool | None:
    if v is not None and not isinstance(v, bool):
        raise ValueError(f"{name} must be bool or null")
    return v


def _bool(v: Any, name: str) -> bool:
    if not isinstance(v, bool):
        raise ValueError(f"{name} must be bool")
    return v


def _str(v: Any, name: str, allowed: tuple[str, ...] | None = None) -> str:
    if not isinstance(v, str) or (allowed and v not in allowed):
        raise ValueError(f"{name} invalid")
    return v


@dataclass
class TargetRecord:
    channel: int
    mode_epoch: int = 1
    authority: str = AUTHORITY_HA
    desired: bool | None = None  # None = no valid requested state (never an implicit OFF)
    generation: int = 0
    conflict: bool = False  # latched until explicit user retry
    suspended: bool = False
    suspend_reason: str | None = None

    @classmethod
    def from_dict(cls, d: Any) -> TargetRecord:
        d = _check("TargetRecord", d)
        return cls(
            channel=_int(d["channel"], "channel"),
            mode_epoch=_int(d.get("mode_epoch", 1), "mode_epoch"),
            authority=_str(d.get("authority", AUTHORITY_HA), "authority", AUTHORITIES),
            desired=_opt_bool(d.get("desired"), "desired"),
            generation=_int(d.get("generation", 0), "generation"),
            conflict=_bool(d.get("conflict", False), "conflict"),
            suspended=_bool(d.get("suspended", False), "suspended"),
            suspend_reason=d.get("suspend_reason") if isinstance(d.get("suspend_reason"), str) else None,
        )


@dataclass
class Transition:
    """Marker written before a ConfigEntry type change so a crash between the two is detectable."""

    channel: int
    from_type: str
    to_type: str
    new_epoch: int

    @classmethod
    def from_dict(cls, d: Any) -> Transition:
        d = _check("Transition", d)
        return cls(
            channel=_int(d["channel"], "channel"),
            from_type=_str(d["from_type"], "from_type", OUTPUT_TYPES),
            to_type=_str(d["to_type"], "to_type", OUTPUT_TYPES),
            new_epoch=_int(d["new_epoch"], "new_epoch"),
        )


@dataclass
class StoreDoc:
    outputs: dict[int, TargetRecord] = field(default_factory=dict)
    # Legacy (<= 0.1.2) persisted pulse guards: NEVER read as current state and never written by 0.1.3 on its own account.
    # Kept verbatim (whatever shape) so the next unrelated save does not destroy a payload an older version could read.
    legacy_guards: Any = field(default_factory=dict)
    meters: dict[int, dict[str, Any]] = field(default_factory=dict)
    transitions: dict[int, Transition] = field(default_factory=dict)
    # per-channel flag: gesture-free metadata that survives restarts (e.g. imported hardware names)
    names: dict[int, dict[str, Any]] = field(default_factory=dict)
    # device replacement in progress: {"from": old fingerprint, "to": new fingerprint}; the document still belongs to "from"
    # until an entry for "to" adopts it (see storage.QuidoStorage.async_load)
    replacement: dict[str, str] | None = None


def doc_to_dict(doc: StoreDoc) -> dict[str, Any]:
    out = {
        "outputs": {str(k): asdict(v) for k, v in doc.outputs.items()},
        "guards": doc.legacy_guards,
        "meters": {str(k): dict(v) for k, v in doc.meters.items()},
        "transitions": {str(k): asdict(v) for k, v in doc.transitions.items()},
        "names": {str(k): dict(v) for k, v in doc.names.items()},
    }
    if doc.replacement is not None:  # absent otherwise: documents without a replacement stay byte-identical to 0.1.9
        out["replacement"] = dict(doc.replacement)
    return out


def doc_from_dict(data: dict[str, Any]) -> StoreDoc:
    def table(key: str, build) -> dict[int, Any]:
        raw = data.get(key, {})
        if not isinstance(raw, dict):
            raise ValueError(f"{key} must be a mapping")
        out = {}
        for k, v in raw.items():
            out[int(k)] = build(v)
        return out

    def plain(v: Any) -> dict[str, Any]:
        if not isinstance(v, dict):
            raise ValueError("record must be a mapping")
        return dict(v)

    marker = data.get("replacement")
    if marker is not None and not (
        isinstance(marker, dict) and isinstance(marker.get("from"), str) and isinstance(marker.get("to"), str)
    ):
        raise ValueError("replacement marker invalid")
    return StoreDoc(
        replacement=None if marker is None else {"from": marker["from"], "to": marker["to"]},
        outputs=table("outputs", TargetRecord.from_dict),
        legacy_guards=copy.deepcopy(data.get("guards", {})),
        meters=table("meters", plain),
        transitions=table("transitions", Transition.from_dict),
        names=table("names", plain),
    )


