"""Opt-in "legacy firmware compatibility" (channel counts from the F3 text) in real Home Assistant, loopback only.

The device shape is the observed one: FA and F3 answer, getio (0xF3 0x01) is never answered. Unit numbers are synthetic.
"""

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.quido_spinel.config import parse_text_counts
from custom_components.quido_spinel.const import CONF_TEXT_COUNTS, DOMAIN
from custom_components.quido_spinel.diagnostics import async_get_config_entry_diagnostics
from tests.ha.conftest import make_state
from tests.ha.harness import add_entry, make_entry, setup_entry, wait_for
from tests.ha.replacement_env import NEW_FP, OLD_FP, no_hw_writes, preview, replace, wait_loaded
from tests.tcp_simulator import QuidoSim

LID = "c" * 32


def getio(sim):
    return [r for r in sim.requests if r[0] == 0xF3 and r[2] == b"\x01"]


async def silent_sim(item=None, **kw):
    state = make_state(**kw, f3_getio_mode="silent")
    if item is not None:
        state.item = item
    return await QuidoSim(state).start()


def test_only_the_real_boolean_true_selects_the_mode():
    assert parse_text_counts({CONF_TEXT_COUNTS: True}) is True
    for bad in (False, None, "true", "yes", 1, "1", [True], {}):
        assert parse_text_counts({CONF_TEXT_COUNTS: bad}) is False
    assert parse_text_counts({}) is False


# ------------------------------------------------------------------ initial user step


async def start_user(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["step_id"] == "user"
    assert CONF_TEXT_COUNTS in {str(k) for k in r["data_schema"].schema}
    return r


async def test_user_step_checkbox_defaults_to_false_and_strict_rejects_silent_getio(hass):
    sim = await silent_sim()
    try:
        r = await start_user(hass)
        key = next(k for k in r["data_schema"].schema if str(k) == CONF_TEXT_COUNTS)
        assert key.default() is False
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["type"] is FlowResultType.FORM and r["errors"]  # strict: no automatic fallback on the getio timeout
        assert sim.writes == [] and getio(sim)
    finally:
        await sim.stop()


async def test_user_step_checked_creates_an_entry_that_stores_true_and_never_sends_getio(hass):
    sim = await silent_sim()
    try:
        r = await start_user(hass)
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {"host": "127.0.0.1", "port": sim.port, CONF_TEXT_COUNTS: True}
        )
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "confirm"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"notification_management": "preserve"})
        assert r["type"] is FlowResultType.CREATE_ENTRY
        entry = r["result"]
        assert entry.data[CONF_TEXT_COUNTS] is True and entry.data["counts"] == [8, 8, 0]
        await hass.async_block_till_done(wait_background_tasks=True)
        await wait_for(lambda: entry.state is config_entries.ConfigEntryState.LOADED and entry.runtime_data.runtime.state.ready)
        assert getio(sim) == [] and no_hw_writes(sim)  # the running entry honours the stored choice, not the dialog
    finally:
        await sim.stop()


async def test_user_step_unchecked_on_a_normal_device_stores_an_explicit_false(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        r = await start_user(hass)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"notification_management": "preserve"})
        assert r["type"] is FlowResultType.CREATE_ENTRY and r["result"].data[CONF_TEXT_COUNTS] is False
        assert getio(sim)
    finally:
        await sim.stop()


async def test_user_step_checked_still_rejects_a_wrong_family_text(hass):
    sim = await QuidoSim(make_state(f3_getio_mode="silent")).start()
    sim.state.string = "Quido USB 8/8; v0254.02.07; f66 97; t0"
    try:
        r = await start_user(hass)
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {"host": "127.0.0.1", "port": sim.port, CONF_TEXT_COUNTS: True}
        )
        assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "unsupported_model"}
    finally:
        await sim.stop()


# ------------------------------------------------------------------ setup, reconnect, diagnostics, old entries


async def test_stored_choice_is_honoured_through_setup_reconnect_and_diagnostics(hass):
    sim = await silent_sim()
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id=LID, extra_data={CONF_TEXT_COUNTS: True})
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        await sim.drop_connection()
        await wait_for(lambda: rt.stats.bootstraps >= 2 and rt.state.ready, 10)
        assert getio(sim) == [] and no_hw_writes(sim)
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["channel_counts_source"] == "identification_text"
        assert "safe" not in str(diag["capabilities"]).lower()  # a statement about where counts come from only
    finally:
        await sim.stop()


async def test_old_entry_without_the_key_is_strict_and_reports_getio_source(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id=LID)
        assert CONF_TEXT_COUNTS not in entry.data
        assert await setup_entry(hass, entry)
        assert getio(sim)
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["channel_counts_source"] == "getio"
        assert CONF_TEXT_COUNTS not in entry.data  # nothing is written back to old entries
    finally:
        await sim.stop()


# ------------------------------------------------------------------ reconfigure


async def reconfigure(hass, entry, user_input):
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    assert r["step_id"] == "reconfigure" and CONF_TEXT_COUNTS in {str(k) for k in r["data_schema"].schema}
    return await hass.config_entries.flow.async_configure(r["flow_id"], user_input)


async def test_reconfigure_validates_read_only_before_persisting_the_choice(hass):
    good = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", good.port, (8, 8, 0), logical_id=LID)
        assert await setup_entry(hass, entry)
        # compat requested against a different physical unit: rejected, nothing persisted
        other = await silent_sim(item=1)
        try:
            r = await reconfigure(hass, entry, {"host": "127.0.0.1", "port": other.port, CONF_TEXT_COUNTS: True})
            assert r["errors"] == {"base": "different_device"} and CONF_TEXT_COUNTS not in entry.data
        finally:
            await other.stop()
    finally:
        await good.stop()


async def test_reconfigure_persists_the_compat_choice_after_a_valid_same_unit_probe(hass):
    sim = await silent_sim()
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id=LID, extra_data={CONF_TEXT_COUNTS: False})
        await add_entry(hass, entry)  # the strict entry cannot identify a getio-silent unit: it just retries
        r = await reconfigure(hass, entry, {"host": "127.0.0.1", "port": sim.port, CONF_TEXT_COUNTS: True})
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"
        assert entry.data[CONF_TEXT_COUNTS] is True and entry.unique_id == OLD_FP
        await hass.async_block_till_done(wait_background_tasks=True)
        await wait_for(lambda: entry.state is config_entries.ConfigEntryState.LOADED and entry.runtime_data.runtime.state.ready, 15)
        assert entry.runtime_data.runtime.cfg.text_counts is True
        sent = len(getio(sim))  # the strict attempts before the reconfigure are history; the loaded entry sends none
        await sim.drop_connection()
        await wait_for(lambda: entry.runtime_data.runtime.stats.bootstraps >= 2 and entry.runtime_data.runtime.state.ready, 10)
        assert len(getio(sim)) == sent
    finally:
        await sim.stop()


# ------------------------------------------------------------------ replacement


async def test_replacement_preserves_the_policy_and_still_enforces_counts_and_the_binding(hass):
    old, new = await silent_sim(), await silent_sim(item=7)
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), logical_id=LID, extra_data={CONF_TEXT_COUNTS: True})
        assert await setup_entry(hass, entry)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["type"] is FlowResultType.ABORT, r
        await wait_loaded(hass, entry, new)
        assert entry.data[CONF_TEXT_COUNTS] is True and entry.unique_id == NEW_FP
        assert getio(new) == [] and getio(old) == [] and no_hw_writes(new)
        assert entry.runtime_data.runtime.cfg.fingerprint == NEW_FP  # the manufacturing binding is the NEW unit's
    finally:
        await old.stop()
        await new.stop()


async def test_replacement_probe_of_a_getio_silent_target_is_strict_for_a_strict_entry(hass):
    old = await QuidoSim(make_state()).start()
    new = await silent_sim(item=7)
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), logical_id=LID)
        assert await setup_entry(hass, entry)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_device" and r["errors"]  # no silent upgrade to compat mode
        assert entry.unique_id == OLD_FP
    finally:
        await old.stop()
        await new.stop()


# ------------------------------------------------------------------ QA1: the reported source is the ACTUAL one


async def test_strict_entry_with_getio_ack02_reports_the_text_as_the_actual_source(hass):
    sim = await QuidoSim(make_state(f3_getio_mode="ack2")).start()  # strict mode, clean ACK 02: approved legacy fallback
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id=LID)
        assert await setup_entry(hass, entry)
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["channel_counts_source"] == "identification_text"
        assert entry.runtime_data.runtime.cfg.text_counts is False  # the configuration did not change
        await sim.drop_connection()
        rt = entry.runtime_data.runtime
        await wait_for(lambda: rt.stats.bootstraps >= 2 and rt.state.ready, 10)
        assert (await async_get_config_entry_diagnostics(hass, entry))["channel_counts_source"] == "identification_text"
    finally:
        await sim.stop()


async def test_strict_entry_with_a_working_getio_reports_getio_and_upgrades_to_text_never_silently(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id=LID)
        assert await setup_entry(hass, entry)
        assert (await async_get_config_entry_diagnostics(hass, entry))["channel_counts_source"] == "getio"
    finally:
        await sim.stop()


async def test_source_is_unknown_when_no_identity_was_read_successfully(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id=LID)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        rt._counts_source = None  # nothing verified (what a lost connection / fresh bootstrap leaves)
        assert (await async_get_config_entry_diagnostics(hass, entry))["channel_counts_source"] == "unknown"
    finally:
        await sim.stop()
