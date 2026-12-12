"""Wording of the import findings and the preview. Pure: the words come from the translations (``texts`` = key -> template,
loaded by ``texts.async_load_texts``); this module only decides which template applies and fills in the values."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .text_format import render, template
from .yaml_io import Issue

ISSUE_PREFIX = "text_import_issue_"
NOTE_PREFIX = "text_import_note_"
LABEL_PREFIX = "text_import_label_"


def lang(code: str | None) -> str:
    """Language rule for backend flows (they only know Home Assistant's configured language): ``cs*`` -> cs, everything else -> en."""
    return "cs" if (code or "").lower().startswith("cs") else "en"


def _t(texts: Mapping[str, str], key: str) -> str:
    return template(texts, key)


def issue_text(issue: Issue, texts: Mapping[str, str]) -> str:
    tpl = template(texts, ISSUE_PREFIX + issue.code, issue.code)  # no wording for the code: the code itself
    params = {"path": issue.path or _t(texts, "text_import_document"), "line": 0, **issue.p()}
    return render(tpl, **params)


def issues_text(issues: list[Issue], texts: Mapping[str, str], limit: int = 25) -> str:
    lines = [f"• {issue_text(i, texts)}" for i in issues[:limit]]
    if len(issues) > limit:
        lines.append(render(_t(texts, "text_import_more"), count=len(issues) - limit))
    return "\n".join(lines)


def _list(nums: list[int]) -> str:
    return ", ".join(map(str, nums)) or "-"


def preview_text(plan: Any, texts: Mapping[str, str]) -> str:
    none = _t(texts, LABEL_PREFIX + "none")
    n_in, n_out = plan.counts
    out: list[str] = [
        render(_t(texts, "text_import_applies"), inputs=plan.applied_inputs, outputs=plan.applied_outputs, unchanged=plan.unchanged)
    ]
    if plan.omitted_inputs or plan.omitted_outputs:
        out.append(
            render(
                _t(texts, "text_import_omitted"),
                n_in=n_in,
                n_out=n_out,
                omitted_inputs=_list(plan.omitted_inputs),
                omitted_outputs=_list(plan.omitted_outputs),
            )
        )
    for line in plan.lines:
        parts = []
        for code, params in line.notes:
            p = dict(params)
            for k in ("old", "new"):
                if k in p and p[k] == "":
                    p[k] = none
            parts.append(render(_t(texts, NOTE_PREFIX + code), **p))
        out.append(render(_t(texts, "text_import_line"), kind=_t(texts, LABEL_PREFIX + line.kind), channel=line.channel, notes="; ".join(parts)))
    for w in plan.warnings:
        out.append(render(_t(texts, "text_import_warning"), text=issue_text(w, texts)))
    out.append(_t(texts, "text_import_reload" if plan.has_changes else "text_import_nothing"))
    return "\n".join(out)
