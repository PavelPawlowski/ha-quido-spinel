"""Round 2 pure tests: keys exist in en+cs (hassfest-style rules are in test_text_translation), no literals in the presentation code."""

import ast
import json
import pathlib
import re

from custom_components.quido_spinel import flow_text as ft

PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "quido_spinel"
TR = {lang: json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8"))["exceptions"] for lang in ("en", "cs")}
TEXTS = {lang: {k: v["message"] for k, v in TR[lang].items()} for lang in TR}

STAGES = ("registry", "concurrent", "options", "outputs", "reload", "store", "hardware_confirmation")
STEP_NAMES = ("claim", "store", "runtime", "store_marker", "entry", "reload", "storage")
STEP_VALUES = ("taken", "paused", "not_running", "failed", "saved", "updated", "ok", "resumed")
STEP_ARGS = ("unusable", "failed", "not_loaded")
STATUSES = ("done", "saved_reload_failed", "saved_storage_unusable", "blocked", "store_problem", "store_failed", "failed")
EDGES = ("rising", "falling", "both", "unknown")


def test_every_code_has_a_label_in_both_languages():
    for lang in ("en", "cs"):
        t = TEXTS[lang]
        keys = (
            [f"text_import_stage_{c}" for c in STAGES] + [f"text_replacement_step_{c}" for c in STEP_NAMES]
            + [f"text_replacement_stepval_{c}" for c in STEP_VALUES] + [f"text_replacement_stepvalarg_{c}" for c in STEP_ARGS]
            + [f"text_replacement_status_{c}" for c in STATUSES] + [f"text_edge_{c}" for c in EDGES]
            + ["text_flow_yes", "text_flow_no", "text_flow_none", "text_replacement_step_item"]
        )
        assert [k for k in keys if k not in t] == [], lang


def test_failures_are_marked_in_czech_and_every_arg_template_keeps_the_raw_argument():
    for lang in ("en", "cs"):
        for c in STEP_ARGS:
            assert "{arg}" in TEXTS[lang][f"text_replacement_stepvalarg_{c}"]
    assert "SELHALO" in TEXTS["cs"]["text_replacement_stepval_failed"] and "NEPOUŽITELNÉ" in TEXTS["cs"]["text_replacement_stepvalarg_unusable"]
    assert TEXTS["en"]["text_replacement_stepvalarg_failed"] == "failed:{arg}"  # English: the established raw record, nothing lost


def test_steps_text_helpers_pure():
    t = TEXTS["en"]
    assert ft.steps_text(t, {}) == "-" or ft.steps_text(t, {}) == t["text_flow_none"]
    assert ft.steps_text({}, {"a": "b:c"}) == "a=b:c"
    assert ft.steps_text(t, {"reload": "failed:{x}"}) == "reload=failed:{x}"
    assert ft.stage_label({}, "registry") == "registry" and ft.stage_label(t, "zzz") == "zzz"
    assert ft.yes_no({}, True) == "text_flow_yes" and ft.yes_no(t, False) == "no"
    assert ft.list_text(t, [1, 2]) == "1, 2" and ft.list_text(t, []) == t["text_flow_none"]


def test_flow_text_and_config_flow_hold_no_displayed_words():
    for module in ("flow_text.py",):
        tree = ast.parse((PKG / module).read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
        bad = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and not (re.match(r"^[^\w]*$", n.value) or re.match(r"^[a-z][a-z0-9_]*$", n.value))]
        assert bad == [], module
    src = (PKG / "config_flow.py").read_text(encoding="utf-8")
    assert '"yes"' not in src and '"no"' not in src and '"unknown"' not in src and 'f"{k}={v}"' not in src


def test_device_trigger_error_keys_exist_with_identical_placeholders():
    for key, ph in (("trigger_not_offered", {"type"}), ("trigger_unavailable", set())):
        found = {lang: set(re.findall(r"\{(\w+)\}", TEXTS[lang][key])) for lang in ("en", "cs")}
        assert found["en"] == found["cs"] == ph, key
    assert TEXTS["en"]["trigger_not_offered"] == "Trigger {type} is not offered by this input"
    assert TEXTS["en"]["trigger_unavailable"] == "Trigger no longer available for this input profile"
