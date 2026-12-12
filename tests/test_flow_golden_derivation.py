"""The exact flow golden for the hassfest-valid wording is the OLD flow golden plus an enumerated, counted set of quote rewrites - nothing else."""

import json
import pathlib

import pytest

from tests import flow_golden_transform as ft
from tests.test_text_translation import QUOTED_PLACEHOLDER_KEYS, golden_texts, texts

FIX = pathlib.Path(__file__).parent / "fixtures"
OLD = json.loads((FIX / "text_golden.json").read_text(encoding="utf-8"))["flow"]
NEW = json.loads((FIX / "text_golden_flow_hassfest.json").read_text(encoding="utf-8"))["flow"]

# scenario -> {template key: number of rewritten spans}; identical for the en, de (English texts) and cs goldens. Every other scenario: none.
SPANS = {
    "imp_blocked_area": {"text_import_issue_area_missing": 1},
    "imp_invalid_duplicate": {"text_import_issue_duplicate_key": 1},
    "imp_preview_changes": {"text_import_note_edge_write": 1, "text_import_note_name": 2, "text_import_note_area": 1},
    "imp_preview_omitted": {"text_import_note_name": 2},
    "repl_bigger": {"text_replacement_head": 1},
    "repl_same_managed": {"text_replacement_head": 1},
    "repl_smaller": {"text_replacement_head": 1},
}
# characters changed per scenario = 2 per rewritten single-placeholder span, 4 per two-placeholder span
CHARS = {"imp_blocked_area": 2, "imp_invalid_duplicate": 2, "imp_preview_changes": 2 + 2 * 4 + 4, "imp_preview_omitted": 2 * 4, "repl_bigger": 4, "repl_same_managed": 4, "repl_smaller": 4}
UNTOUCHED = ("imp_invalid_braces_in_path", "imp_invalid_many", "imp_no_change")


def test_the_new_fixture_is_exactly_the_enumerated_transformation_of_the_old_golden():
    derived, counts = ft.transform_flow(OLD)
    assert derived == NEW  # byte for byte, every language and scenario
    for lang in OLD:
        assert set(OLD[lang]) == set(NEW[lang]) == set(SPANS) | set(UNTOUCHED)
        for name in OLD[lang]:
            assert {k: n for k, n in counts[lang][name].items() if n} == SPANS.get(name, {}), (lang, name)


def test_only_quote_characters_changed_and_exactly_as_many_as_the_spans_imply():
    for lang in OLD:
        for name, old in OLD[lang].items():
            new = NEW[lang][name]
            assert len(old) == len(new)
            diff = [(o, n) for o, n in zip(old, new) if o != n]
            assert set(diff) <= {("'", '"')}
            assert len(diff) == CHARS.get(name, 0), (lang, name)
            if name in UNTOUCHED:
                assert old == new


def test_a_deliberately_wrong_extra_quote_swap_is_detected():
    derived, _ = ft.transform_flow(OLD)
    text = derived["en"]["imp_preview_changes"]
    assert "'automatic'" in text  # an unrelated literal quote that must stay
    wrong = {**derived, "en": {**derived["en"], "imp_preview_changes": text.replace("'automatic'", '"automatic"')}}
    assert wrong != NEW
    skipped = {**derived, "cs": {**derived["cs"], "repl_smaller": OLD["cs"]["repl_smaller"]}}  # a rewrite that was not applied
    assert skipped != NEW


def test_a_template_that_regressed_to_single_quotes_breaks_the_derivation():
    t = dict(texts("en"))
    t["text_import_note_name"] = t["text_import_note_name"].replace('"', "'")
    with pytest.raises(AssertionError):
        ft.transform("name 'a' → 'b'", t)


def test_exactly_the_seven_templates_differ_from_the_old_templates_in_both_languages():
    assert set(QUOTED_PLACEHOLDER_KEYS) == set(ft.QUOTED)
    for lang in ("en", "cs"):
        old, cur = golden_texts(lang), texts(lang)
        assert {k for k in cur if old[k] != cur[k]} == set(ft.QUOTED), lang
        for key, placeholders in ft.QUOTED.items():
            assert old[key] == ft.old_template(cur[key], placeholders)
            assert "'" + "{" not in cur[key]
