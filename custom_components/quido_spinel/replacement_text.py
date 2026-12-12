"""Wording of the replacement preview. Pure: the words come from the translations (``texts`` = key -> template,
loaded by ``texts.async_load_texts``); this module only decides which template applies and fills in the values."""

from __future__ import annotations

from collections.abc import Mapping

from .replacement_plan import ChannelDiff, ReplacementPlan
from .text_format import render, template

PREFIX = "text_replacement_"
PRODUCT = "Quido"  # product name used when the model is unknown (not translated)


def _list(items) -> str:
    return ", ".join(str(i) for i in items) or "-"


def preview_text(plan: ReplacementPlan, texts: Mapping[str, str]) -> str:
    def t(name: str) -> str:
        return template(texts, PREFIX + name)

    lines = [
        render(
            t("head"),
            model_old=plan.old_model or PRODUCT, old_in=plan.old_counts[0], old_out=plan.old_counts[1], old_t=plan.old_counts[2],
            model_new=plan.new_model or PRODUCT, host=plan.host, port=plan.port,
            new_in=plan.new_counts[0], new_out=plan.new_counts[1], new_t=plan.new_counts[2],
        ),
        t("same") if plan.same_model else t("different"),
    ]
    for key, diff in (("kind_in", plan.inputs), ("kind_out", plan.outputs), ("kind_t", plan.temperatures)):
        assert isinstance(diff, ChannelDiff)
        lines.append(render(t("common"), kind=t(key), n=diff.common))
        if diff.new:
            lines.append(render(t("new"), kind=t(key), chs=_list(diff.new)))
        if diff.missing:
            lines.append(render(t("missing"), kind=t(key), chs=_list(diff.missing)))
    if plan.counter_inputs:
        lines.append(render(t("meters"), chs=_list(plan.counter_inputs)))
    if plan.counter_missing:
        lines.append(render(t("meters_missing"), chs=_list(plan.counter_missing)))
    lines.append(t("effects"))
    if plan.restore_outputs:
        on = [c for c, v in plan.restore_outputs if v]
        off = [c for c, v in plan.restore_outputs if not v]
        lines.append(render(t("restore"), chs=_list(c for c, _ in plan.restore_outputs), on=_list(on), off=_list(off)))
    else:
        lines.append(t("restore_none"))
    if plan.notifications_automatic:
        lines.append(t("notif"))
    if plan.managed_counters:
        lines.append(render(t("edge"), chs=_list(plan.managed_counters)))
    lines.append(t("nothing"))
    lines.append(t("after"))
    return "\n".join(lines)
