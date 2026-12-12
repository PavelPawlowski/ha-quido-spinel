"""Hold step T in the real options form: new choice 100..10000 step 10 (default 250); stored 50..90 stay exact.

Only the offer and the validation of a NEW choice changed. The recogniser, the stored-value runtime acceptance
(50..10000, multiples of 10), the event format and the entry identity are untouched (see the last tests).
"""

import pytest
from homeassistant.data_entry_flow import InvalidData

from custom_components.quido_spinel import gestures
from custom_components.quido_spinel.gestures import (
    DEFAULT_HOLD_MS,
    HOLD_MS_RANGE,
    HOLD_SELECT_MIN_MS,
    validate_gesture_config,
)
from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401  (fixture)
from tests.ha.test_entities import eid, load
from tests.ha.test_gesture_format_ha import _form, _tap


def _field(form, name):
    key = next(k for k in form["data_schema"].schema if k == name)
    cfg = form["data_schema"].schema[key].config
    return key.default(), cfg["min"], cfg["max"], cfg["step"]


def _stored(hold, gap=200):
    g = {"profile": "gestures", "max_clicks": 3, "gap_ms": gap}
    if hold is not None:
        g["hold_ms"] = hold
    return {"inputs": {"2": g}}


async def _submit(hass, form, hold, gap=200, fmt="quido"):
    return await hass.config_entries.options.async_configure(
        form["flow_id"], {"max_clicks": 3, "hold_ms": hold, "gap_ms": gap, "gesture_format": fmt}
    )


# ------------------------------------------------------------------------- pure constants / helper (runtime range unchanged)


def test_runtime_range_stays_50_to_10000_and_the_new_ui_minimum_is_100():
    assert HOLD_MS_RANGE == (50, 10000) and HOLD_SELECT_MIN_MS == 100 and DEFAULT_HOLD_MS == 250
    for v in (50, 60, 70, 80, 90):  # the recogniser-side validation still accepts every stored legacy value
        assert validate_gesture_config(3, v, 200).hold_ms == v


# ------------------------------------------------------------------------- new choice (no legacy stored)


@pytest.mark.parametrize("stored", [None, 100, 250, 10000])
async def test_form_offers_100_to_10000_step_10_default_250_without_a_legacy_value(hass, sim, stored):
    entry = await load(hass, sim, _stored(stored))
    form = await _form(hass, entry)
    default, lo, hi, step = _field(form, "hold_ms")
    assert (lo, hi, step) == (100, 10000, 10)
    assert default == (250 if stored is None else stored)


@pytest.mark.parametrize("ok", [100, 110, 250, 9990, 10000])
async def test_explicit_new_holds_100_and_up_are_saved_exactly(hass, sim, ok):
    entry = await load(hass, sim, _stored(250))
    form = await _form(hass, entry)
    r = await _submit(hass, form, ok)
    assert r["type"].value == "create_entry" and r["data"]["inputs"]["2"]["hold_ms"] == ok


@pytest.mark.parametrize("bad", [50, 60, 90, 95, 105, 10010, 0, -10])
async def test_a_new_hold_below_100_or_off_step_or_above_max_is_rejected_strictly(hass, sim, bad):
    entry = await load(hass, sim, _stored(250))
    form = await _form(hass, entry)
    try:
        r = await _submit(hass, form, bad)
    except InvalidData:
        return  # the selector bounds refused it first
    assert r["type"].value == "form" and r["errors"] == {"hold_ms": "invalid_hold_ms"}


@pytest.mark.parametrize("bad", [100.5, True, "abc"])
async def test_non_integer_holds_are_rejected(hass, sim, bad):
    entry = await load(hass, sim, _stored(250))
    form = await _form(hass, entry)
    try:
        r = await _submit(hass, form, bad)
    except InvalidData:
        return
    assert r["type"].value == "form" and "hold_ms" in r["errors"]


# ------------------------------------------------------------------------- stored 50..90 (theoretical: never deployed)
# FIX01 (owner steering): the hold selector is ALWAYS 100..10000 step 10. A stored 50..90 is not a deployed value, so the
# form makes no concession for it: it is neither re-offered nor silently rewritten. Runtime acceptance is unchanged.


@pytest.mark.parametrize("legacy", [50, 60, 70, 80, 90])
async def test_the_hold_selector_is_static_100_to_10000_even_when_a_legacy_value_is_stored(hass, sim, legacy):
    entry = await load(hass, sim, _stored(legacy))
    form = await _form(hass, entry)
    default, lo, hi, step = _field(form, "hold_ms")
    assert (lo, hi, step) == (100, 10000, 10)
    assert default == legacy  # the stored value is only the pre-fill; nothing is changed or rewritten by showing it


@pytest.mark.parametrize("legacy", [50, 90])
async def test_submitting_the_untouched_legacy_prefill_is_refused_and_stored_options_stay_exact(hass, sim, legacy):
    """Documented theoretical boundary: HA's own selector refuses the pre-filled legacy value, so such a form cannot be
    saved unchanged. Nothing is overwritten (no silent raise to 100); the user must explicitly submit a value >= 100."""
    entry = await load(hass, sim, _stored(legacy))
    form = await _form(hass, entry)
    try:
        r = await _submit(hass, form, legacy)
    except InvalidData:
        r = None
    assert r is None or (r["type"].value == "form" and r["errors"] == {"hold_ms": "invalid_hold_ms"})
    assert entry.options["inputs"]["2"]["hold_ms"] == legacy


@pytest.mark.parametrize("legacy", [50, 90])
async def test_an_explicit_value_of_100_or_more_replaces_a_legacy_value(hass, sim, legacy):
    entry = await load(hass, sim, _stored(legacy))
    form = await _form(hass, entry)
    r = await _submit(hass, form, 120)
    assert r["type"].value == "create_entry" and r["data"]["inputs"]["2"]["hold_ms"] == 120


async def test_gap_legacy_compatibility_is_unchanged_next_to_a_stored_hold(hass, sim):
    entry = await load(hass, sim, _stored(250, gap=70))
    form = await _form(hass, entry)
    assert _field(form, "hold_ms")[:2] == (250, 100) and _field(form, "gap_ms")[:2] == (70, 50)  # gap keeps its dynamic minimum
    r = await _submit(hass, form, 250, gap=70, fmt="home_assistant")
    assert r["type"].value == "create_entry" and r["data"]["inputs"]["2"]["gap_ms"] == 70 and r["data"]["inputs"]["2"]["hold_ms"] == 250


async def test_a_stored_legacy_hold_does_not_block_or_rewrite_unrelated_options_edits(hass, sim):
    entry = await load(hass, sim, {"inputs": {"2": _stored(60)["inputs"]["2"]}, "poll_interval": 30})
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "general"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"poll_interval": 45})
    assert r["type"].value == "create_entry"
    assert r["data"]["poll_interval"] == 45 and r["data"]["inputs"]["2"]["hold_ms"] == 60


@pytest.mark.parametrize("legacy", [50, 60, 90])
async def test_a_stored_legacy_hold_still_runs_with_exactly_that_hold(hass, sim, gclock, legacy):
    await load(hass, sim, _stored(legacy))  # no options form involved: runtime acceptance is unchanged
    ent = eid(hass, "event", "input", 2, "gestures")
    rec = Recorder(hass, ent)
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, legacy - 10)
    assert "hold_1" not in rec.types
    await advance(hass, gclock, 10)
    assert rec.types[-1] == "hold_1"


# ------------------------------------------------------------------------- runtime / recogniser / identity unchanged


@pytest.mark.parametrize("legacy", [50, 90])
async def test_a_stored_legacy_hold_loads_and_the_gap_semantics_are_untouched(hass, sim, gclock, legacy):
    entry = await load(hass, sim, _stored(legacy, gap=200))
    unique_before = {e.unique_id for e in hass.config_entries.async_entries("quido_spinel")}
    ent = eid(hass, "event", "input", 2, "gestures")
    rec = Recorder(hass, ent)
    await _tap(hass, sim, gclock, 40)  # short click, released before even the smallest T (50)
    await advance(hass, gclock, 199)
    assert "click_1" not in rec.types
    await advance(hass, gclock, 1)
    assert rec.types == ["press", "release", "click_1"]
    assert {e.unique_id for e in hass.config_entries.async_entries("quido_spinel")} == unique_before
    assert entry.options["inputs"]["2"]["hold_ms"] == legacy
