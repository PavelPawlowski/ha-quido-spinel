"""The import/replacement wording lives in translations/{en,cs}.json (exceptions category), not in Python tables.

Pure tests (no Home Assistant): golden equivalence with the pre-translation output, safe fallbacks, no template injection,
a local check of the used keys (the exact hassfest value rules are restated in test_hassfest_translation_rules.py), and a scan proving no localized literal is left in the two modules.
"""

import ast
import json
import pathlib
import re
import string

import pytest

from custom_components.quido_spinel import import_text as it
from custom_components.quido_spinel import replacement_text as rt
from custom_components.quido_spinel.replacement_plan import ChannelDiff, ReplacementPlan
from custom_components.quido_spinel.yaml_io import Issue
from tests import text_cases as tc

PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "quido_spinel"
TR = {lang: json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8")) for lang in ("en", "cs")}
GOLDEN = json.loads((pathlib.Path(__file__).parent / "fixtures" / "text_golden.json").read_text(encoding="utf-8"))["pure"]

IMPORT_FIXED = ("applies", "omitted", "line", "warning", "more", "document", "nothing", "reload", "label_input", "label_output", "label_none")
REPLACEMENT_FIXED = (
    "head", "same", "different", "common", "new", "missing", "kind_in", "kind_out", "kind_t", "meters", "meters_missing",
    "effects", "restore", "restore_none", "notif", "edge", "nothing", "after",
)


ROUND2_KEYS = (
    {"text_flow_yes", "text_flow_no", "text_flow_none", "text_replacement_step_item"}
    | {f"text_import_stage_{c}" for c in ("registry", "concurrent", "options", "outputs", "reload", "store", "hardware_confirmation")}
    | {f"text_replacement_step_{c}" for c in ("claim", "store", "runtime", "store_marker", "entry", "reload", "storage")}
    | {f"text_replacement_stepval_{c}" for c in ("taken", "paused", "not_running", "failed", "saved", "updated", "ok", "resumed")}
    | {f"text_replacement_stepvalarg_{c}" for c in ("unusable", "failed", "not_loaded")}
    | {f"text_replacement_status_{c}" for c in ("done", "saved_reload_failed", "saved_storage_unusable", "blocked", "store_problem", "store_failed", "failed")}
    | {f"text_edge_{c}" for c in ("rising", "falling", "both", "unknown")}
)


def required_keys() -> set[str]:
    keys = {f"text_import_issue_{c}" for c in tc.ISSUE_CODES} | {f"text_import_note_{c}" for c in tc.NOTE_CODES}
    keys |= {f"text_import_{n}" for n in IMPORT_FIXED} | {f"text_replacement_{n}" for n in REPLACEMENT_FIXED}
    keys |= ROUND2_KEYS  # round 2 (flow result labels); added here mechanically, no assertion weakened
    return keys


def texts(lang: str) -> dict[str, str]:
    """What the flow gets from Home Assistant's loader: exception key -> message."""
    return {k: v["message"] for k, v in TR[lang]["exceptions"].items() if k.startswith("text_")}


# Round 4: hassfest forbids placeholders inside single quotes, so these 7 templates now use ASCII double quotes around the
# placeholder ('{x}' -> "{x}"). The golden outputs were recorded with the old single quotes; ``golden_texts`` maps ONLY those
# quote characters back, so every golden comparison below still proves "no other character differs".
QUOTED_PLACEHOLDER_KEYS = (
    "text_import_issue_duplicate_key", "text_import_issue_area_missing", "text_import_issue_area_ambiguous",
    "text_import_note_edge_write", "text_import_note_name", "text_import_note_area", "text_replacement_head",
)


def golden_texts(lang: str) -> dict[str, str]:
    t = texts(lang)
    for key in QUOTED_PLACEHOLDER_KEYS:
        assert '"{' in t[key]
        t[key] = re.sub(r'"(\{\w+\})"', r"'\1'", t[key])
    return t


# ---------------------------------------------------------------------------- golden equivalence (byte-identical)


def _expect(rec, template_for_error=None):
    if "error" in rec:
        return template_for_error
    return rec["ok"]


@pytest.mark.parametrize("lang", ["en", "cs"])
def test_every_issue_renders_byte_identically_to_the_old_tables(lang):
    t = golden_texts(lang)
    for name, spec in tc.all_issue_specs().items():
        got = it.issue_text(tc.build_issue(spec, Issue), t)
        rec = GOLDEN[lang]["issue"][name]
        if "error" in rec:  # the old code crashed (ValueError); the new one must degrade to the unformatted template
            assert got == t[f"text_import_issue_{spec[0]}"], name
        else:
            assert got == rec["ok"], name


@pytest.mark.parametrize("lang", ["en", "cs"])
def test_issue_lists_render_byte_identically_including_the_plus_n_line(lang):
    t = golden_texts(lang)
    for name, (lst, limit) in tc.issue_lists().items():
        issues = [tc.build_issue(s, Issue) for s in lst]
        if any(s[0] == "bad_channel_key" and s[2].get("lo") == "a" for s in lst):
            continue  # contains the case the old code crashed on (covered above)
        got = it.issues_text(issues, t) if limit is None else it.issues_text(issues, t, limit)
        assert got == GOLDEN[lang]["issues"][name]["ok"], name


@pytest.mark.parametrize("lang", ["en", "cs"])
def test_import_previews_render_byte_identically(lang):
    t = golden_texts(lang)
    for name, spec in tc.import_plans().items():
        assert it.preview_text(tc.build_import_plan(spec, Issue), t) == GOLDEN[lang]["import"][name]["ok"], name


@pytest.mark.parametrize("lang", ["en", "cs"])
def test_replacement_previews_render_byte_identically(lang):
    t = golden_texts(lang)
    for name, spec in tc.replacement_plans().items():
        plan = tc.build_replacement_plan(spec, ReplacementPlan, ChannelDiff)
        assert rt.preview_text(plan, t) == GOLDEN[lang]["replacement"][name]["ok"], name


def test_golden_is_really_two_languages_and_covers_every_code():
    assert GOLDEN["en"]["import"]["every_note"]["ok"] != GOLDEN["cs"]["import"]["every_note"]["ok"]
    assert len(tc.ISSUE_CODES) == 35 and len(tc.NOTE_CODES) == 10
    assert "• … +15" in GOLDEN["en"]["issues"]["forty"]["ok"] and "Není co měnit." in GOLDEN["cs"]["import"]["no_changes"]["ok"]


# ---------------------------------------------------------------------------- safety


def test_a_value_is_never_reinterpreted_as_a_template():
    t = texts("en")
    out = it.issue_text(Issue("unknown_key", "inputs.{x}.{0}.{path}"), t)
    assert out == "inputs.{x}.{0}.{path}: unexpected key."
    out = it.issue_text(Issue("area_missing", "p", (("area", "{path} {line}"),)), t)
    assert '"{path} {line}"' in out  # round 4: double quotes around the placeholder (hassfest forbids single quotes)


def test_missing_placeholder_keeps_the_template_unformatted_never_keyerror():
    custom = {"text_import_issue_wrong_type": "{path} needs {nope}"}
    assert it.issue_text(Issue("wrong_type", "p", (("expected", "x"),)), custom) == "{path} needs {nope}"
    assert it.issue_text(Issue("wrong_type", "p"), {"text_import_issue_wrong_type": "{0} {}"}) == "{0} {}"
    assert it.issue_text(Issue("wrong_type", "p"), {"text_import_issue_wrong_type": "{unbalanced"}) == "{unbalanced"
    assert it.issue_text(Issue("duplicate_key"), texts("cs")) == texts("cs")["text_import_issue_duplicate_key"]


def test_missing_key_falls_back_deterministically_and_never_crashes():
    assert it.issue_text(Issue("totally_new_code", "x"), {}) == "totally_new_code"
    assert it.issue_text(Issue("unknown_key", "x"), {}) == "unknown_key"  # known code, no text: the code itself (as for unknown codes before)
    spec = tc.import_plans()["everything"]
    a = it.preview_text(tc.build_import_plan(spec, Issue), {})
    assert a == it.preview_text(tc.build_import_plan(spec, Issue), {})  # deterministic
    assert all(k in a for k in ("text_import_applies", "text_import_omitted", "text_import_line", "text_import_warning", "text_import_reload"))
    plan = tc.build_replacement_plan(tc.replacement_plans()["everything"], ReplacementPlan, ChannelDiff)
    b = rt.preview_text(plan, {})
    assert "text_replacement_head" in b and "text_replacement_after" in b
    assert it.issues_text([Issue("unknown_key", "x")] * 3, {}, 1).endswith("text_import_more")


def test_unknown_note_code_no_longer_crashes():
    plan = tc.build_import_plan({**tc.import_plans()["plain_changes"], "lines": [{"kind": "input", "channel": 1, "notes": [["brand_new", {}]]}]}, Issue)
    assert "brand_new" in it.preview_text(plan, texts("en")) or "text_import_note_brand_new" in it.preview_text(plan, texts("en"))


def test_lang_rule_is_unchanged():
    assert [it.lang(x) for x in ("cs", "cs-CZ", "CS", "en", "de", "", None, "csb")] == ["cs", "cs", "cs", "en", "en", "en", "en", "cs"]


# ---------------------------------------------------------------------------- JSON files: local approximation of hassfest


def _slug(key: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9_]+", key)) and not key.startswith("_") and not key.endswith("_")


def _placeholders(value: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(value) if f is not None}


def test_local_hassfest_approximation_for_the_used_keys():
    """Only what is asserted here, nothing more (hassfest itself is NOT run; its pinned value rules are in test_hassfest_translation_rules.py): for ``exceptions``:
    slug keys, each entry exactly {"message": non-empty str without HTML}, parsable placeholders, en/cs parity and identical placeholder sets."""
    need = required_keys()
    for lang, tr in TR.items():
        assert set(tr) >= {"exceptions"}
        for key, entry in tr["exceptions"].items():
            assert _slug(key), (lang, key)
            assert isinstance(entry, dict) and set(entry) == {"message"}, (lang, key)
            assert isinstance(entry["message"], str) and entry["message"].strip(), (lang, key)
            assert not re.search(r"<[^>]*>", entry["message"]), (lang, key)
            list(string.Formatter().parse(entry["message"]))  # raises on a malformed template
        assert need <= set(texts(lang)), (lang, sorted(need - set(texts(lang))))
        assert {k for k in tr["exceptions"] if k.startswith("text_")} == need, (lang, "unexpected extra text_ keys")
    en, cs = texts("en"), texts("cs")
    assert set(en) == set(cs)
    for key in en:
        assert _placeholders(en[key]) == _placeholders(cs[key]), key  # HA drops a localized string whose placeholders differ
        assert not en[key].startswith(" ") or key.endswith("line"), key


def test_no_non_hassfest_top_level_category_was_added():
    assert set(TR["en"]) == set(TR["cs"]) == {"config", "options", "selector", "device", "entity", "exceptions", "issues"}


# ---------------------------------------------------------------------------- no localized literal left in the two modules


ALLOWED_PUNCT_ONLY = re.compile(r"^[^\w]*$")  # separators, bullets, newline, symbols: no letters or digits at all
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")  # keys, parameter names, plan kinds, key prefixes


def _string_constants(path: pathlib.Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    doc_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                doc_nodes.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_nodes:
            yield node.value
    return tree


@pytest.mark.parametrize("module", ["import_text.py", "replacement_text.py"])
def test_no_translated_words_remain_in_the_python_modules(module):
    path = PKG / module
    offenders = [s for s in _string_constants(path) if s != "Quido" and not (ALLOWED_PUNCT_ONLY.match(s) or IDENTIFIER.match(s))]  # "Quido": product name, not translated
    assert offenders == []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    assert not names & {"ISSUES", "NOTES", "LABELS", "T"}
    # no language branching on translated wording either
    assert not [s for s in _string_constants(path) if s in ("Nothing to change.", "(document)", "Není co měnit.")]


def test_the_two_modules_perform_no_io_and_import_no_translation_loader():
    for module in ("import_text.py", "replacement_text.py"):
        src = (PKG / module).read_text(encoding="utf-8")
        assert "homeassistant" not in src and "open(" not in src and "json" not in src
