"""Test helper: build keyed/nested YAML documents (format_version 1) from flat per-channel rows."""

from __future__ import annotations

from typing import Any

from custom_components.quido_spinel import yaml_io as y

_COMMON_IN = ("name", "area", "profile", "invert")
_COMMON_OUT = ("name", "area", "type")


def key(n: Any) -> str:
    """Canonical key for an int; anything else (strings, bools, floats, None) deliberately becomes a non-canonical key."""
    if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
        return f"channel_{n:03d}"
    return str(n)


def nest_input(row: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if not isinstance(row, dict):
        return key(1), row
    row = dict(row)
    k = key(row.pop("channel", 1))
    rec = {c: row.pop(c) for c in _COMMON_IN if c in row}
    if isinstance(rec.get("profile"), str):
        rec[rec["profile"]] = row  # profile-specific options go into the same-named section
    else:
        rec.update(row)
    return k, rec


def nest_output(row: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if not isinstance(row, dict):
        return key(1), row
    row = dict(row)
    k = key(row.pop("channel", 1))
    rec = {c: row.pop(c) for c in _COMMON_OUT if c in row}
    if isinstance(rec.get("type"), str):
        rec[rec["type"]] = row
    else:
        rec.update(row)
    return k, rec


def keyed(inputs=None, outputs=None, version=1) -> dict[str, Any]:
    d: dict[str, Any] = {"format_version": version}
    if inputs is not None:
        d["inputs"] = dict(nest_input(r) for r in inputs)
    if outputs is not None:
        d["outputs"] = dict(nest_output(r) for r in outputs)
    return d
