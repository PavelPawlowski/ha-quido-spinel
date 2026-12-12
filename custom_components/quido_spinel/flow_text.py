"""Presentation of flow results (import result, replacement result, counter confirmation) from translated wording.

Pure. ``texts`` is key -> template (see ``texts.async_load_texts``). Stable internal codes (stage, step, status, edge) are mapped to
translation keys; raw data (exception names, protocol/storage problems, identifiers) is passed through verbatim and never used
as a template. A code without a label is shown as the raw code, so a missing translation never hides a failure."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .text_format import render, template

STAGE = "text_import_stage_"
STEP = "text_replacement_step_"
STEP_VALUE = "text_replacement_stepval_"
STEP_ARG = "text_replacement_stepvalarg_"
STATUS = "text_replacement_status_"
EDGE = "text_edge_"


def none_text(texts: Mapping[str, str]) -> str:
    return template(texts, "text_flow_none")


def yes_no(texts: Mapping[str, str], flag: Any) -> str:
    return template(texts, "text_flow_yes" if flag else "text_flow_no")


def list_text(texts: Mapping[str, str], items: Iterable[Any]) -> str:
    return ", ".join(map(str, items)) or none_text(texts)


def verbatim(texts: Mapping[str, str], raw: str | None) -> str:
    """Raw detail (exception name, protocol or storage problem): shown as is, the empty marker when there is none."""
    return raw or none_text(texts)


def stage_label(texts: Mapping[str, str], stage: str | None) -> str:
    return template(texts, STAGE + stage, stage) if stage else none_text(texts)


def status_label(texts: Mapping[str, str], status: str) -> str:
    return template(texts, STATUS + status, status)


def edge_label(texts: Mapping[str, str], edge: str | None) -> str:
    code = edge or "unknown"
    return template(texts, EDGE + code, code)


def step_value(texts: Mapping[str, str], value: str) -> str:
    known = texts.get(STEP_VALUE + value)
    if isinstance(known, str):
        return known
    code, sep, arg = value.partition(":")
    if sep:
        tpl = texts.get(STEP_ARG + code)
        if isinstance(tpl, str):
            return render(tpl, arg=arg)
    return value


def steps_text(texts: Mapping[str, str], steps: Mapping[str, str]) -> str:
    item = texts.get("text_replacement_step_item")
    parts = []
    for name, value in steps.items():
        if isinstance(item, str):
            parts.append(render(item, name=template(texts, STEP + name, name), value=step_value(texts, value)))
        else:
            parts.append(f"{name}={value}")  # no layout text at all: the raw record, nothing hidden
    return ", ".join(parts) or none_text(texts)
