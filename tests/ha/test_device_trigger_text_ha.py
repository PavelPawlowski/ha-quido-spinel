"""device_trigger errors carry translation keys (exceptions category) instead of English literals; the gate itself is unchanged."""

import ast
import pathlib

import pytest
from homeassistant.components.device_automation.exceptions import InvalidDeviceAutomationConfig
from homeassistant.helpers import translation as ha_translation

from custom_components.quido_spinel import device_trigger as dt
from custom_components.quido_spinel import texts as texts_mod
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.test_entities import child, load

OLD_NOT_OFFERED = "Trigger click_4 is not offered by this input"
OLD_UNAVAILABLE = "Trigger no longer available for this input profile"
CS_NOT_OFFERED = "Spouštěč click_4 tento vstup nenabízí"
CS_UNAVAILABLE = "Spouštěč už pro profil tohoto vstupu není dostupný"
SRC = pathlib.Path(dt.__file__)


async def gesture_input(hass, sim, max_clicks=2):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures", "max_clicks": max_clicks}}})
    dev = child(hass, entry, "input", 2).id
    return entry, dev, {"platform": "device", "domain": DOMAIN, "device_id": dev, "type": "click_4"}


async def validate_error(hass, cfg):
    with pytest.raises(InvalidDeviceAutomationConfig) as info:
        await dt.async_validate_trigger_config(hass, cfg)
    return info.value


async def attach_error(hass, cfg):
    with pytest.raises(InvalidDeviceAutomationConfig) as info:
        await dt.async_attach_trigger(hass, cfg, lambda *a: None, {"trigger_data": {}})
    return info.value


async def test_validate_error_is_translatable_and_keeps_its_class(hass, sim):
    _, _, cfg = await gesture_input(hass, sim)
    err = await validate_error(hass, cfg)
    assert type(err) is InvalidDeviceAutomationConfig
    assert (err.translation_domain, err.translation_key, err.translation_placeholders) == (DOMAIN, "trigger_not_offered", {"type": "click_4"})


async def test_attach_error_is_translatable_and_distinct_from_the_validate_error(hass, sim):
    entry, _, cfg = await gesture_input(hass, sim, max_clicks=4)
    await dt.async_validate_trigger_config(hass, cfg)  # valid now
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": "gestures", "max_clicks": 2}}})
    await hass.async_block_till_done(wait_background_tasks=True)
    a = await attach_error(hass, cfg)
    v = await validate_error(hass, cfg)
    assert type(a) is InvalidDeviceAutomationConfig and (a.translation_domain, a.translation_key) == (DOMAIN, "trigger_unavailable")
    assert not a.translation_placeholders and a.translation_key != v.translation_key


@pytest.mark.parametrize(
    ("language", "not_offered", "unavailable"),
    [("en", OLD_NOT_OFFERED, OLD_UNAVAILABLE), ("cs", CS_NOT_OFFERED, CS_UNAVAILABLE), ("de", OLD_NOT_OFFERED, OLD_UNAVAILABLE), ("cs-CZ", CS_NOT_OFFERED, CS_UNAVAILABLE)],
)
async def test_text_resolves_from_the_bundled_translations(hass, sim, language, not_offered, unavailable):
    _, _, cfg = await gesture_input(hass, sim)
    v, a = await validate_error(hass, cfg), await attach_error(hass, cfg)
    texts = await texts_mod.async_load_texts(hass, language)
    assert texts[v.translation_key].format(**v.translation_placeholders) == not_offered
    assert texts[a.translation_key] == unavailable


async def test_english_str_of_the_exception_is_the_old_sentence(hass, sim):
    _, _, cfg = await gesture_input(hass, sim)
    await texts_mod.async_load_texts(hass, "en")  # HA's English message helper needs the translations cached
    await ha_translation.async_get_translations(hass, "en", "exceptions", {DOMAIN})
    assert str(await validate_error(hass, cfg)) == OLD_NOT_OFFERED
    assert str(await attach_error(hass, cfg)) == OLD_UNAVAILABLE


async def test_missing_translation_falls_back_to_the_key_without_crashing(hass, sim, monkeypatch):
    _, _, cfg = await gesture_input(hass, sim)
    err = await validate_error(hass, cfg)
    monkeypatch.setattr(ha_translation, "async_get_cached_translations", lambda *a, **k: {})
    assert str(err) == "trigger_not_offered"
    assert (await texts_mod.async_load_texts(hass, "en"))  # loader itself unaffected
    async def none(*a, **k):
        return {}
    monkeypatch.setattr(texts_mod, "async_get_translations", none)
    assert await texts_mod.async_load_texts(hass, "cs") == {}


async def test_the_gate_is_unchanged(hass, sim):
    entry, dev, cfg = await gesture_input(hass, sim, max_clicks=4)
    assert await dt.async_validate_trigger_config(hass, cfg)  # valid trigger validates ...
    unsub = await dt.async_attach_trigger(hass, cfg, lambda *a: None, {"trigger_data": {}})  # ... and attaches
    unsub()
    assert (await validate_error(hass, {**cfg, "type": "click_9"})).translation_key == "trigger_not_offered"  # beyond max_clicks
    assert (await validate_error(hass, {**cfg, "device_id": "0" * 32})).translation_key == "trigger_not_offered"  # unknown device
    assert (await attach_error(hass, {**cfg, "device_id": "0" * 32})).translation_key == "trigger_unavailable"
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": "binary"}}})  # wrong profile
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (await validate_error(hass, {**cfg, "type": "press"})).translation_key == "trigger_not_offered"
    assert (await attach_error(hass, cfg)).translation_key == "trigger_unavailable"  # removed after validation


def test_no_english_literal_is_raised_any_more():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "InvalidDeviceAutomationConfig"]
    assert len(calls) == 2 and all(not c.args and {k.arg for k in c.keywords} >= {"translation_domain", "translation_key"} for c in calls)
