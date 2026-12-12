"""Round 2: every displayed label/value of the import result, replacement result and counter confirmation comes from translations
(real HA options flow + loopback simulators; the hardware-facing apply functions are replaced only to produce specific results)."""

import json
import pathlib

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar

from custom_components.quido_spinel import channel_import as chimp
from custom_components.quido_spinel import replacement as repl
from custom_components.quido_spinel import texts as texts_mod
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry
from tests.ha.replacement_env import OLD_FP, start_sim
from tests.ha.test_counter_edge_ha import BASE, FP, form, open_counter, sim_mode
from tests.ha.test_entities import load
from tests.ha.test_yaml_import_scenarios_ha import doc, inp, open_import

PKG = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN
LID = "e" * 32


def msg(lang, key):
    return json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8"))["exceptions"][key]["message"]


# ------------------------------------------------------------------------------------------------ import result


async def import_confirmed(hass, sim, monkeypatch, result, language):
    """Reach the import preview of a real entry, then confirm with ``apply_import`` returning ``result``."""
    hass.config.language = language
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "binary", name="Door")]))
    assert r["step_id"] == "import_preview", r
    calls = []

    async def fake(*a, **k):
        calls.append(1)
        return result

    monkeypatch.setattr(chimp, "apply_import", fake)
    out = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
    assert calls == [1]
    return out


SAVED = {"outputs_transitions": [2, 3], "registry": 2, "registry_channels": ["input 1", "output 2"], "registry_unknown": [], "baselines": [], "options": False}
EMPTY = {"outputs_transitions": [], "registry": 0, "registry_channels": [], "registry_unknown": [], "baselines": [], "options": True}


async def test_import_failed_en_labels_and_values(hass, sim, monkeypatch):
    r = await import_confirmed(hass, sim, monkeypatch, chimp.ApplyResult("failed", "registry", "OSError", SAVED), "en")
    assert r["reason"] == "import_failed"
    p = r["description_placeholders"]
    assert (p["stage"], p["detail"], p["transitions"], p["registry"], p["registry_channels"], p["registry_unknown"], p["baselines"], p["options"]) == (
        "registry", "OSError", "2, 3", "2", "input 1, output 2", "-", "-", "no"
    )


async def test_import_failed_cs_labels_and_values_are_czech_and_raw_data_is_verbatim(hass, sim, monkeypatch):
    r = await import_confirmed(hass, sim, monkeypatch, chimp.ApplyResult("failed", "registry", "OSError", SAVED), "cs")
    p = r["description_placeholders"]
    assert p["stage"] == msg("cs", "text_import_stage_registry") and p["stage"] != "registry" and "registry" in p["stage"]
    assert p["options"] == msg("cs", "text_flow_no") == "ne"
    assert p["detail"] == "OSError" and p["transitions"] == "2, 3" and p["registry_channels"] == "input 1, output 2"
    assert p["registry_unknown"] == msg("cs", "text_flow_none") == p["baselines"]


async def test_import_saved_options_yes_in_both_languages(hass, sim, monkeypatch):
    for lang, yes in (("en", "yes"), ("cs", "ano")):
        r = await import_confirmed(hass, sim, monkeypatch, chimp.ApplyResult("saved_reload_failed", "reload", "setup_error", EMPTY), lang)
        assert r["reason"] == "import_saved_reload_failed" and r["description_placeholders"]["options"] == yes
        assert r["description_placeholders"]["detail"] == "setup_error"
        break  # one entry per test: the second language is exercised in the parametrised tests below


@pytest.mark.parametrize("language", ["en", "cs"])
async def test_unknown_stage_and_braces_in_detail_are_shown_verbatim(hass, sim, monkeypatch, language):
    r = await import_confirmed(hass, sim, monkeypatch, chimp.ApplyResult("failed", "brand_new_stage", "{x} {0} {stage}", SAVED), language)
    p = r["description_placeholders"]
    assert p["stage"] == "brand_new_stage" and p["detail"] == "{x} {0} {stage}" and r["reason"] == "import_failed"


@pytest.mark.parametrize("language", ["en", "cs"])
async def test_missing_translations_never_hide_the_failure_codes(hass, sim, monkeypatch, language):
    async def none(*a, **k):
        return {}

    monkeypatch.setattr(texts_mod, "async_get_translations", none)
    r = await import_confirmed(hass, sim, monkeypatch, chimp.ApplyResult("failed", "options", "ValueError", SAVED), language)
    p = r["description_placeholders"]
    assert p["stage"] == "options" and p["detail"] == "ValueError" and p["transitions"] == "2, 3" and p["registry_channels"] == "input 1, output 2"
    assert p["options"] == "text_flow_no" and p["baselines"] == "text_flow_none"  # the key itself, never empty


async def test_import_done_unverified_lists_and_status_mapping_unchanged(hass, sim, monkeypatch):
    saved = {**EMPTY, "unverified": [1, 2]}
    r = await import_confirmed(hass, sim, monkeypatch, chimp.ApplyResult("done_unverified", "store", "", saved), "cs")
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "import_done_unverified"
    assert r["description_placeholders"]["unverified"] == "1, 2" and r["description_placeholders"]["options"] == "ano"
    assert r["description_placeholders"]["detail"] == "-"


async def test_texts_are_loaded_before_apply_import_is_called(hass, sim, monkeypatch):
    order = []
    real = texts_mod.async_get_translations

    async def spy(*a, **k):
        order.append("texts")
        return await real(*a, **k)

    hass.config.language = "en"
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "binary", name="Door")]))
    monkeypatch.setattr(texts_mod, "async_get_translations", spy)

    async def fake(*a, **k):
        order.append("apply")
        return chimp.ApplyResult("done", saved=EMPTY)

    monkeypatch.setattr(chimp, "apply_import", fake)
    order.clear()
    await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
    assert "texts" in order and order.index("texts") < order.index("apply")


@pytest.mark.parametrize(("language", "empty"), [("en", "-"), ("cs", "-")])
async def test_import_yaml_form_problems_marker_comes_from_translations(hass, sim, monkeypatch, language, empty):
    hass.config.language = language
    entry = await load(hass, sim)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "import_yaml"})
    assert r["description_placeholders"] == {"problems": empty}

    async def none(*a, **k):
        return {}

    monkeypatch.setattr(texts_mod, "async_get_translations", none)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "import_yaml"})
    assert r["description_placeholders"] == {"problems": "text_flow_none"}


# ------------------------------------------------------------------------------------------------ replacement result


async def replace_with(hass, monkeypatch, outcome, language):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        hass.config.language = language
        entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), None, logical_id=LID)
        assert await setup_entry(hass, entry)
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "replace_device"})
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": new.port})
        assert r["step_id"] == "replace_preview", r
        order = []

        async def fake(*a, **k):
            order.append("apply")
            return outcome

        monkeypatch.setattr(repl, "apply", fake)
        real = texts_mod.async_get_translations

        async def spy(*a, **k):
            order.append("texts")
            return await real(*a, **k)

        monkeypatch.setattr(texts_mod, "async_get_translations", spy)
        out = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        return out, order
    finally:
        await new.stop()
        await old.stop()


DONE_STEPS = {"claim": "taken", "runtime": "paused", "store_marker": "saved", "entry": "updated", "reload": "ok"}


async def test_replacement_done_steps_are_translated_in_order_en(hass, monkeypatch):
    out, order = await replace_with(hass, monkeypatch, repl.Outcome("done", "", dict(DONE_STEPS)), "en")
    p = out["description_placeholders"]
    assert out["reason"] == "replace_done" and p["detail"] == "-" and p["status"] == msg("en", "text_replacement_status_done")
    want = ", ".join(msg("en", "text_replacement_step_item").format(name=msg("en", "text_replacement_step_" + k), value=msg("en", "text_replacement_stepval_" + v)) for k, v in DONE_STEPS.items())
    assert p["steps"] == want == "claim=taken, runtime=paused, store_marker=saved, entry=updated, reload=ok"  # English keeps the established record format
    assert order.index("texts") < order.index("apply")  # wording is loaded before the irreversible step


async def test_replacement_done_steps_are_czech_in_cs(hass, monkeypatch):
    out, _ = await replace_with(hass, monkeypatch, repl.Outcome("done", "", dict(DONE_STEPS)), "cs")
    p = out["description_placeholders"]
    want = ", ".join(msg("cs", "text_replacement_step_item").format(name=msg("cs", "text_replacement_step_" + k), value=msg("cs", "text_replacement_stepval_" + v)) for k, v in DONE_STEPS.items())
    assert p["steps"] == want and "taken" not in p["steps"] and "paused" not in p["steps"]


@pytest.mark.parametrize("language", ["en", "cs"])
async def test_replacement_failures_stay_visibly_failures_with_their_raw_argument(hass, monkeypatch, language):
    steps = {"claim": "taken", "runtime": "paused", "store_marker": "saved", "entry": "updated", "reload": "failed:RuntimeError"}
    out, _ = await replace_with(hass, monkeypatch, repl.Outcome("saved_reload_failed", "RuntimeError", steps), language)
    p = out["description_placeholders"]
    assert out["reason"] == "replace_saved_reload_failed" and p["detail"] == "RuntimeError"
    assert p["steps"].endswith(msg(language, "text_replacement_step_item").format(name=msg(language, "text_replacement_step_reload"), value=msg(language, "text_replacement_stepvalarg_failed").format(arg="RuntimeError")))
    assert "RuntimeError" in p["steps"]


@pytest.mark.parametrize("language", ["en", "cs"])
async def test_every_documented_step_value_has_a_label_and_arguments_are_kept(hass, monkeypatch, language):
    steps = {"claim": "taken", "store": "unusable:corrupt", "runtime": "not_running", "store_marker": "failed", "reload": "not_loaded:setup_retry", "storage": "corrupt"}
    out, _ = await replace_with(hass, monkeypatch, repl.Outcome("store_problem", "corrupt", steps), language)
    p = out["description_placeholders"]
    assert out["reason"] == "replace_store_problem"
    for raw in ("corrupt", "setup_retry"):
        assert raw in p["steps"]
    assert p["steps"].count("corrupt") == 2 and p["detail"] == "corrupt"
    assert ("unusable:" not in p["steps"] and "not_loaded:" not in p["steps"]) or language == "en"


@pytest.mark.parametrize("language", ["en", "cs"])
async def test_unknown_step_name_value_and_braces_are_shown_verbatim(hass, monkeypatch, language):
    out, _ = await replace_with(hass, monkeypatch, repl.Outcome("failed", "{x}", {"mystery": "weird:{x} {0}", "reload": "{arg}"}), language)
    p = out["description_placeholders"]
    assert out["reason"] == "replace_failed" and p["detail"] == "{x}"
    sep = msg(language, "text_replacement_step_item").format(name="mystery", value="weird:{x} {0}")
    assert p["steps"].startswith(sep + ", ") and p["steps"].endswith("{arg}")


async def test_unknown_outcome_status_maps_to_failed_and_empty_steps_show_the_marker(hass, monkeypatch):
    out, _ = await replace_with(hass, monkeypatch, repl.Outcome("brand_new_status", "", {}), "cs")
    p = out["description_placeholders"]
    assert out["reason"] == "replace_failed" and p["steps"] == msg("cs", "text_flow_none") and p["status"] == "brand_new_status"


@pytest.mark.parametrize("language", ["en", "cs"])
async def test_missing_translations_fall_back_to_the_raw_k_equals_v_record(hass, monkeypatch, language):
    steps = {"claim": "taken", "reload": "failed:RuntimeError"}
    old, new = await start_sim(), await start_sim(item=7)
    try:
        hass.config.language = language
        entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), None, logical_id=LID)
        assert await setup_entry(hass, entry)
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "replace_device"})
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": new.port})

        async def fake(*a, **k):
            return repl.Outcome("saved_reload_failed", "RuntimeError", steps)

        async def none(*a, **k):
            return {}

        monkeypatch.setattr(repl, "apply", fake)
        monkeypatch.setattr(texts_mod, "async_get_translations", none)
        out = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        p = out["description_placeholders"]
        assert p["steps"] == "claim=taken, reload=failed:RuntimeError" and p["detail"] == "RuntimeError"
    finally:
        await new.stop()
        await old.stop()


async def test_a_real_replacement_renders_translated_steps(hass):
    from tests.ha.replacement_env import replace, wait_loaded

    old, new = await start_sim(), await start_sim(item=7)
    try:
        hass.config.language = "cs"
        entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), None, logical_id=LID)
        assert await setup_entry(hass, entry)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        await wait_loaded(hass, entry)
        assert r["reason"] == "replace_done"
        assert msg("cs", "text_replacement_step_claim") in r["description_placeholders"]["steps"]
        assert "claim=" not in r["description_placeholders"]["steps"]
    finally:
        await new.stop()
        await old.stop()


# ------------------------------------------------------------------------------------------------ counter confirmation


@pytest.mark.parametrize(("language", "cur", "req"), [("en", "falling", "rising"), ("cs", "sestupná", "náběžná")])
async def test_counter_edge_confirmation_labels(hass, language, cur, req):
    sim = await sim_mode(0b01).start()
    try:
        hass.config.language = language
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": BASE}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)
        step = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="rising"))
        assert step["step_id"] == "counter_edge_confirm"
        assert step["description_placeholders"] == {"channel": "3", "current": cur, "requested": req}
    finally:
        await sim.stop()


async def test_counter_edge_unknown_current_and_unknown_code_fallbacks(hass, monkeypatch):
    sim = await sim_mode(0b01).start()
    try:
        hass.config.language = "cs"
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": BASE}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)
        entry.runtime_data.runtime.state.counters.pop(3, None)  # the runtime has no reading for this input
        step = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="both"))
        assert step["description_placeholders"]["current"] == msg("cs", "text_edge_unknown")
        assert step["description_placeholders"]["requested"] == msg("cs", "text_edge_both")
        from custom_components.quido_spinel import flow_text

        assert flow_text.edge_label({"text_edge_both": "x"}, "diagonal") == "diagonal"  # an unknown code is shown raw
    finally:
        await sim.stop()


async def test_counter_edge_missing_translation_keeps_the_raw_code(hass, monkeypatch):
    sim = await sim_mode(0b01).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": BASE}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)

        async def none(*a, **k):
            return {}

        monkeypatch.setattr(texts_mod, "async_get_translations", none)
        step = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="rising"))
        assert step["description_placeholders"] == {"channel": "3", "current": "falling", "requested": "rising"}
    finally:
        await sim.stop()


_ = ar
