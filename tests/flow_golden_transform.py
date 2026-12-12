"""The ONLY transformation allowed between the old flow golden (recorded at edac30e, single-quoted placeholders) and the current
hassfest-valid wording: for each of the 7 templates the quote characters around its listed placeholders change ' -> ".

Each pattern is built from the template text in the translation JSON, anchored on the template's own literal neighbouring words
(no blanket quote regex): old pattern = the template with the listed ``"{p}"`` as ``'{p}'``; new rendering = the template as it is."""

from __future__ import annotations

import json
import pathlib
import re
import string
from collections import Counter

PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "quido_spinel"

# template key -> placeholders that used to be single-quoted
QUOTED = {
    "text_import_issue_duplicate_key": ("key",),
    "text_import_issue_area_missing": ("area",),
    "text_import_issue_area_ambiguous": ("area",),
    "text_import_note_edge_write": ("edge",),
    "text_import_note_name": ("old", "new"),
    "text_import_note_area": ("old", "new"),
    "text_replacement_head": ("model_old", "model_new"),
}
LANG_OF_GOLDEN = {"en": "en", "de": "en", "cs": "cs"}  # the "de" golden was rendered with the English texts


def current_texts(lang: str) -> dict[str, str]:
    data = json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
    return {k: v["message"] for k, v in data["exceptions"].items()}


def old_template(new_template: str, placeholders: tuple[str, ...]) -> str:
    old = new_template
    for p in placeholders:
        marker = '"{%s}"' % p
        assert old.count(marker) == 1, (new_template, p)
        old = old.replace(marker, "'{%s}'" % p)
    return old


def _fields(tpl: str):
    return list(string.Formatter().parse(tpl))


def transform(text: str, texts: dict[str, str]) -> tuple[str, Counter]:
    """Apply the enumerated old->new rewrites to one golden text; returns the new text and the number of rewritten spans per key."""
    counts: Counter = Counter()
    for key, placeholders in QUOTED.items():
        new_tpl = texts[key]
        old_tpl = old_template(new_tpl, placeholders)
        old_parts, new_parts = _fields(old_tpl), _fields(new_tpl)
        assert [f for _, f, _, _ in old_parts] == [f for _, f, _, _ in new_parts]
        pattern = "".join(re.escape(lit) + ("([^\\n]*?)" if field else "") for lit, field, _, _ in old_parts)

        def rewrite(match: re.Match, parts=new_parts, key=key) -> str:
            counts[key] += 1
            groups = iter(match.groups())
            return "".join(lit + (next(groups) if field else "") for lit, field, _, _ in parts)

        text = re.sub(pattern, rewrite, text)
    return text, counts


def transform_flow(old_flow: dict) -> tuple[dict, dict[str, dict[str, Counter]]]:
    new, counts = {}, {}
    for golden_lang, scenarios in old_flow.items():
        texts = current_texts(LANG_OF_GOLDEN[golden_lang])
        new[golden_lang], counts[golden_lang] = {}, {}
        for name, text in scenarios.items():
            new[golden_lang][name], counts[golden_lang][name] = transform(text, texts)
    return new, counts
