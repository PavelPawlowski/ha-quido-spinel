"""Managed counter edge in real Home Assistant: explicit confirmation UI, options storage, Repairs, EN/CS."""

import json
import pathlib

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from custom_components.quido_spinel import repairs
from custom_components.quido_spinel.config import parse_input
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import bind_repair_flow, make_entry, setup_entry
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
BASE = {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 10000, "sensors": ["total"]}


def sim_mode(mode, **kw):
    st = make_state()
    st.counter_modes[2] = mode
    for k, v in kw.items():
        setattr(st, k, v)
    return QuidoSim(st)


async def open_counter(hass, entry, channel="3"):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": channel})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "counter", "invert": False})
    assert r["step_id"] == "input_counter"
    return r


def form(**kw):
    return {"sensors": ["total"], "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 10000.0, **kw}


def test_options_parsing_defaults_to_preserve_and_needs_a_valid_edge_to_be_managed():
    assert parse_input({"profile": "counter"}).counter.management == "preserve"
    c = parse_input({"profile": "counter", "counter_management": "managed", "counter_edge": "falling"}).counter
    assert (c.management, c.edge) == ("managed", "falling")
    for bad in ({"counter_management": "managed"}, {"counter_management": "managed", "counter_edge": "off"}, {"counter_management": "raw", "counter_edge": "both"}):
        assert not (parse_input({"profile": "counter", **bad}).counter.management == "managed" and parse_input({"profile": "counter", **bad}).counter.edge)


async def test_choosing_the_counter_profile_alone_is_not_consent_and_never_writes(hass):
    sim = await sim_mode(0b01).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)
        done = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="preserve"))
        assert done["type"] is FlowResultType.CREATE_ENTRY and done["data"]["inputs"]["3"]["counter_management"] == "preserve"
        await hass.async_block_till_done(wait_background_tasks=True)
        assert sim.counter_writes == []
    finally:
        await sim.stop()


async def test_managed_needs_an_edge_and_an_explicit_confirmation_showing_channel_current_and_requested(hass):
    sim = await sim_mode(0b01).start()  # currently counting falling
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": BASE}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)
        no_edge = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed"))
        assert no_edge["errors"] == {"counter_edge": "edge_required"}
        step = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="rising"))
        assert step["type"] is FlowResultType.FORM and step["step_id"] == "counter_edge_confirm"
        assert step["description_placeholders"] == {"channel": "3", "current": "falling", "requested": "rising"}
        assert sim.counter_writes == [] and entry.options["inputs"]["3"].get("counter_management") is None
        refused = await hass.config_entries.options.async_configure(step["flow_id"], {"confirm": False})
        assert refused["errors"] == {"confirm": "confirm_required"}
        done = await hass.config_entries.options.async_configure(step["flow_id"], {"confirm": True})
        assert done["data"]["inputs"]["3"]["counter_management"] == "managed" and done["data"]["inputs"]["3"]["counter_edge"] == "rising"
        await hass.async_block_till_done(wait_background_tasks=True)
        assert sim.counter_writes == [(0x6A, b"\x83")]  # only the running persisted entry wrote, after the confirmed save
    finally:
        await sim.stop()


async def test_abandoning_the_confirmation_changes_nothing(hass):
    sim = await sim_mode(0b01).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": BASE}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)
        step = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="both"))
        hass.config_entries.options.async_abort(step["flow_id"])  # the user cancels
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.options["inputs"]["3"] == {**BASE, "counter_generation": 1} and sim.counter_writes == []  # only the one-time generation migration, nothing from the abandoned dialog
    finally:
        await sim.stop()


async def test_a_changed_managed_edge_needs_a_renewed_confirmation_an_unchanged_one_does_not(hass):
    sim = await sim_mode(0b10).start()
    try:
        managed = {**BASE, "counter_management": "managed", "counter_edge": "rising"}
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": managed}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry)
        same = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="rising"))
        assert same["type"] is FlowResultType.CREATE_ENTRY  # same confirmed intent
        r = await open_counter(hass, entry)
        changed = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="managed", counter_edge="both"))
        assert changed["step_id"] == "counter_edge_confirm"
        back = await hass.config_entries.options.async_configure(changed["flow_id"], {"confirm": True})
        assert back["data"]["inputs"]["3"]["counter_edge"] == "both"
    finally:
        await sim.stop()


async def test_leaving_managed_keeps_the_hardware_as_it_is(hass):
    sim = await sim_mode(0b01).start()
    try:
        managed = {**BASE, "counter_management": "managed", "counter_edge": "rising"}
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": managed}})
        assert await setup_entry(hass, entry)
        n = len(sim.counter_writes)
        r = await open_counter(hass, entry)
        done = await hass.config_entries.options.async_configure(r["flow_id"], form(counter_management="preserve"))
        assert done["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(sim.counter_writes) == n and sim.state.counter_modes[2] == 0b10  # no hidden undo
    finally:
        await sim.stop()


async def test_a_refused_write_raises_a_fixable_repair_whose_retry_reads_first_and_a_stale_one_cannot_write(hass):
    sim = await sim_mode(0b01).start()
    sim.error_replies[0x6A] = (2, b"")
    try:
        managed = {**BASE, "counter_management": "managed", "counter_edge": "rising"}
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": managed}})
        assert await setup_entry(hass, entry)
        iid = f"counter_edge_3_{entry.entry_id}"
        issue = ir.async_get(hass).issues[(DOMAIN, iid)]
        assert issue.is_fixable and entry.runtime_data.runtime.state.counters[3].edge_error == "unsupported"
        del sim.error_replies[0x6A]
        flow = await repairs.async_create_fix_flow(hass, iid, issue.data)
        bind_repair_flow(flow, hass, iid)
        await flow.async_step_init()
        res = await flow.async_step_confirm({})
        assert res["type"].value == "create_entry" and sim.counter_writes == [(0x6A, b"\x83")]
        assert (DOMAIN, iid) not in ir.async_get(hass).issues
        sim.state.counter_modes[2] = 0b01
        entry.runtime_data.runtime.cfg.inputs[3].counter.management = "preserve"
        stale = await repairs.async_create_fix_flow(hass, iid, issue.data)
        bind_repair_flow(stale, hass, iid)
        await stale.async_step_init()
        await stale.async_step_confirm({})
        assert sim.counter_writes == [(0x6A, b"\x83")]
    finally:
        await sim.stop()


async def test_diagnostics_and_sensor_attributes_show_the_edge_state(hass):
    from custom_components.quido_spinel.diagnostics import async_get_config_entry_diagnostics

    sim = await sim_mode(0b01).start()
    try:
        managed = {**BASE, "counter_management": "managed", "counter_edge": "falling", "sensors": ["total", "converted"]}
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": managed}})
        assert await setup_entry(hass, entry)
        d = (await async_get_config_entry_diagnostics(hass, entry))["counters"]["3"]
        assert d == {"managed": True, "edge": "falling", "error": None, "pending": False, "rate": {"window_s": 60, "phase": "warmup", "overflows": 0, "recovering": False}}
        attrs = hass.states.get(eid(hass, "sensor", "input", 3, "total")).attributes
        assert attrs["counter_edge"] == "falling" and attrs["edge_management"] == "managed" and attrs["edge_error"] is None
    finally:
        await sim.stop()


def test_english_and_czech_texts_for_edge_management_exist_and_carry_the_warning():
    base = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "translations"
    for lang, words in (("en", ("reset", "other")), ("cs", ("vynul", "jin"))):
        d = json.loads((base / f"{lang}.json").read_text(encoding="utf-8"))
        assert set(d["selector"]["counter_management"]["options"]) == {"preserve", "managed"}
        assert set(d["selector"]["counter_edge"]["options"]) == {"rising", "falling", "both"}
        step = d["options"]["step"]["counter_edge_confirm"]
        text = step["description"].lower()
        assert all(w in text for w in words) and "{channel}" in text and "{current}" in text and "{requested}" in text
        assert "confirm" in step["data"] and {"edge_required", "confirm_required"} <= set(d["options"]["error"])
        assert "counter_edge" in d["issues"] and d["issues"]["counter_edge"]["fix_flow"]["step"]["confirm"]["description"]
