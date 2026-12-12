"""Translated import/replacement wording through the real HA translation loader and the real options-flow paths."""

import json
import pathlib

import pytest
from homeassistant.helpers import area_registry as ar

from custom_components.quido_spinel import texts as texts_mod
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.test_entities import load
from tests.ha.test_yaml_import_scenarios_ha import doc, inp, open_import
from tests.ha.text_scenarios import SCENARIOS

PKG = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN
# Exact expected flow outputs for the current hassfest-valid wording: the old flow golden (text_golden.json, untouched) with ONLY the
# enumerated quote rewrites of the 7 templates applied (derivation proven byte for byte in tests/test_flow_golden_derivation.py).
FLOW_GOLDEN = json.loads((pathlib.Path(__file__).parents[1] / "fixtures" / "text_golden_flow_hassfest.json").read_text(encoding="utf-8"))["flow"]
LANGS = [("en", "en"), ("cs", "cs"), ("de", "de"), ("cs-CZ", "cs"), ("sk", "en")]  # (hass.config.language, golden key; de == English recorded)


def _json(lang):
    return json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8"))["exceptions"]


@pytest.mark.parametrize(("language", "expect"), [("en", "en"), ("cs", "cs"), ("cs-CZ", "cs"), ("de", "en"), ("", "en")])
async def test_loader_returns_the_flat_message_mapping_for_the_language_rule(hass, language, expect):
    got = await texts_mod.async_load_texts(hass, language)
    want = {k: v["message"] for k, v in _json(expect).items()}
    assert got and all(got[k] == want[k] for k in got) and set(got) >= {k for k in want if k.startswith("text_")}
    assert got["text_import_issue_unknown_key"] == want["text_import_issue_unknown_key"]


async def test_loader_uses_the_public_cached_translation_api_and_is_idempotent(hass):
    a = await texts_mod.async_load_texts(hass, "cs")
    b = await texts_mod.async_load_texts(hass, "cs")
    assert a == b and a["text_replacement_nothing"].startswith("Během")


@pytest.mark.parametrize(("language", "golden"), LANGS)
@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
async def test_real_flow_texts_are_byte_identical_to_the_old_output(hass, sim, scenario, language, golden):
    hass.config.language = language
    got = await SCENARIOS[scenario](hass, sim)
    want = FLOW_GOLDEN["de" if golden == "en" and language in ("de", "sk") else golden][scenario]
    assert got == want


@pytest.mark.parametrize(("language", "word"), [("cs", "Duplicitní klíč"), ("en", "Duplicate key")])
async def test_czech_and_english_flow_texts_really_differ(hass, sim, language, word):
    hass.config.language = language
    assert word in await SCENARIOS["imp_invalid_duplicate"](hass, sim)


async def test_braces_in_user_yaml_paths_reach_the_user_verbatim(hass, sim):
    hass.config.language = "en"
    text = await SCENARIOS["imp_invalid_braces_in_path"](hass, sim)
    assert "inputs.{x}:" in text and "inputs.{0}:" in text and "inputs.channel_001.{path}: unexpected key." in text


async def test_flow_survives_a_missing_translation_with_deterministic_keys(hass, sim, monkeypatch):
    async def none(*a, **k):
        return {}

    monkeypatch.setattr(texts_mod, "async_get_translations", none)
    entry = await load(hass, sim)
    r = await open_import(hass, entry, "format_version: 1\ninputs:\n  bad: {}\n")
    assert r["errors"] == {"base": "import_invalid"}
    assert r["description_placeholders"]["problems"].startswith("• ")  # structure survives, wording degrades to the codes
    assert "bad_channel_key" in r["description_placeholders"]["problems"]


async def test_preview_still_writes_nothing_and_hardware_confirmation_is_still_required(hass, sim):
    ar.async_get(hass).async_create("Kitchen")
    hass.config.language = "cs"
    entry = await load(hass, sim, {"notification_management": "automatic", "inputs": {"1": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising", "counter_generation": 2}}})
    before, writes = dict(entry.options), list(sim.requests)
    notif, counter, out_writes = len(sim.notif_writes), len(sim.counter_writes), len(sim.writes)
    r = await open_import(hass, entry, doc([inp(1, "counter", name="Meter", area="Kitchen", counter_management="managed", counter_edge="falling")]))
    assert r["step_id"] == "import_preview"
    assert {str(k) for k in r["data_schema"].schema} == {"confirm", "confirm_hardware"}
    assert "⚠" in r["description_placeholders"]["preview"] and "Spravovaná hrana čítače" in r["description_placeholders"]["preview"]
    assert dict(entry.options) == before
    assert (len(sim.notif_writes), len(sim.counter_writes), len(sim.writes)) == (notif, counter, out_writes)  # the preview itself writes nothing
    assert [x for x in sim.requests[len(writes):] if x[0] in (0x20, 0x23, 0x10, 0x15, 0x6A)] == []
