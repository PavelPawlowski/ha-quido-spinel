"""Notification policy in real Home Assistant: onboarding/options UI, entities, Repairs, EN/CS."""

import json
import pathlib

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from custom_components.quido_spinel import repairs
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import bind_repair_flow, make_entry, setup_entry, wait_for
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
GEST = {"inputs": {"2": {"profile": "gestures"}}}


def sim_with(**kw):
    st = make_state()
    st.single_supported = kw.pop("single_supported", True)
    for k, v in kw.items():
        setattr(st, k, v)
    return QuidoSim(st)


async def start_flow(hass, sim):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    return await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})


async def test_onboarding_offers_exactly_two_policies_defaults_to_preserve_and_the_probe_stays_read_only(hass):
    sim = await sim_with(notif_enabled=0).start()
    try:
        r = await start_flow(hass, sim)
        assert r["step_id"] == "confirm"
        schema = r["data_schema"].schema
        field = next(k for k in schema if k == "notification_management")
        assert field.default() == "preserve"
        assert list(schema[field].config["options"]) == ["preserve", "automatic"]
        assert sim.notif_writes == []  # the probe never writes, whatever is chosen later
        done = await hass.config_entries.flow.async_configure(r["flow_id"], {"notification_management": "automatic"})
        assert done["type"] is FlowResultType.CREATE_ENTRY and done["options"]["notification_management"] == "automatic"
        assert sim.notif_writes == [] or done["result"].state.value in ("loaded", "setup_in_progress", "not_loaded")
        await hass.async_block_till_done(wait_background_tasks=True)
        assert sim.notif_writes == [(0x15, b"\x01")]  # only the running persisted entry wrote, after identity
    finally:
        await sim.stop()


async def test_preserve_choice_and_legacy_entries_never_write(hass):
    sim = await sim_with(notif_enabled=0).start()
    try:
        r = await start_flow(hass, sim)
        done = await hass.config_entries.flow.async_configure(r["flow_id"], {"notification_management": "preserve"})
        assert done["options"]["notification_management"] == "preserve"
        await hass.async_block_till_done(wait_background_tasks=True)
        legacy = make_entry("0254-9999", "127.0.0.1", sim.port, (8, 8, 0))  # no key stored at all
        assert legacy.options.get("notification_management") is None
        assert sim.notif_writes == []
    finally:
        await sim.stop()


async def test_options_policy_choice_is_strict_and_stored_without_touching_other_options(hass):
    sim = await sim_with().start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"poll_interval": 45, **GEST})
        assert await setup_entry(hass, entry)
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "general"})
        from homeassistant.data_entry_flow import InvalidData

        with pytest.raises(InvalidData):
            await hass.config_entries.options.async_configure(r["flow_id"], {"poll_interval": 45, "notification_management": "force"})
        done = await hass.config_entries.options.async_configure(r["flow_id"], {"poll_interval": 45, "notification_management": "automatic"})
        assert done["data"]["notification_management"] == "automatic" and done["data"]["poll_interval"] == 45
        assert done["data"]["inputs"]["2"]["profile"] == "gestures"
    finally:
        await sim.stop()


async def test_event_entity_availability_follows_the_input_not_the_notification_configuration(hass):
    sim = await sim_with(notif_enabled=0).start()  # preserve, nothing configured on the device
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), GEST)
        assert await setup_entry(hass, entry)
        # approved contract: the gesture entity is as available as its input; the missing configuration is only a Repairs issue
        assert hass.states.get(eid(hass, "event", "input", 2, "gestures")).state != "unavailable"
        assert hass.states.get(eid(hass, "switch", "output", 1, "control")).state == "off"
        assert (DOMAIN, f"poll_only_{entry.entry_id}") in ir.async_get(hass).issues
        assert sim.notif_writes == []
    finally:
        await sim.stop()


async def test_event_entity_is_available_when_the_channel_is_covered(hass):
    sim = await sim_with(single_enabled=True).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), GEST)
        assert await setup_entry(hass, entry)
        assert hass.states.get(eid(hass, "event", "input", 2, "gestures")).state != "unavailable"
        assert (DOMAIN, f"poll_only_{entry.entry_id}") not in ir.async_get(hass).issues
    finally:
        await sim.stop()


async def test_partial_whole_mask_does_not_change_gesture_entity_availability(hass):
    st = make_state()
    st.notif_enabled, st.notif_mask = 0x61, [False, True] + [False] * 6
    sim = await QuidoSim(st).start()
    try:
        opts = {"inputs": {"2": {"profile": "gestures"}, "3": {"profile": "gestures"}}}
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), opts)
        assert await setup_entry(hass, entry)
        assert hass.states.get(eid(hass, "event", "input", 2, "gestures")).state != "unavailable"
        assert hass.states.get(eid(hass, "event", "input", 3, "gestures")).state != "unavailable"
        assert sim.notif_writes == []  # preserve: the partial mask is kept as found
    finally:
        await sim.stop()


async def test_automatic_failure_creates_a_fixable_repair_whose_retry_reads_first_and_a_stale_one_cannot_write(hass):
    sim = await sim_with(notif_enabled=0).start()
    sim.error_replies[0x15] = (5, b"")
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"notification_management": "automatic", **GEST})
        assert await setup_entry(hass, entry)
        iid = f"notification_config_{entry.entry_id}"
        issue = ir.async_get(hass).issues[(DOMAIN, iid)]
        assert issue.is_fixable and entry.runtime_data.runtime.state.notif.error == "write_failed"
        del sim.error_replies[0x15]
        flow = await repairs.async_create_fix_flow(hass, iid, issue.data)
        bind_repair_flow(flow, hass, iid)
        await flow.async_step_init()
        res = await flow.async_step_confirm({})
        assert res["type"].value == "create_entry" and sim.notif_writes == [(0x15, b"\x01")]
        assert (DOMAIN, iid) not in ir.async_get(hass).issues
        # stale repair after switching to preserve: read-only, no write
        sim.state.single_enabled = False
        entry.runtime_data.runtime.cfg.notification_management = "preserve"
        stale = await repairs.async_create_fix_flow(hass, iid, issue.data)
        bind_repair_flow(stale, hass, iid)
        await stale.async_step_init()
        await stale.async_step_confirm({})
        assert sim.notif_writes == [(0x15, b"\x01")]
    finally:
        await sim.stop()


async def test_diagnostics_expose_policy_configured_state_and_delivery_separately(hass):
    from custom_components.quido_spinel.diagnostics import async_get_config_entry_diagnostics

    sim = await sim_with(notif_enabled=0).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"notification_management": "automatic"})
        assert await setup_entry(hass, entry)
        d = (await async_get_config_entry_diagnostics(hass, entry))["notifications"]
        assert d["policy"] == "automatic" and d["single"] == "on" and d["delivery_observed"] is False and d["configured_inputs"] == 8
        assert await sim.deliver(1, True)
        await wait_for(lambda: entry.runtime_data.runtime.state.notif.delivery_observed)
        assert (await async_get_config_entry_diagnostics(hass, entry))["notifications"]["delivery_observed"] is True
    finally:
        await sim.stop()


def test_english_and_czech_texts_for_the_policy_exist_and_warn_about_other_clients():
    base = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "translations"
    for lang, keep, auto, word in (("en", "Keep Quido settings", "Manage notifications automatically", "other"), ("cs", "Ponechat nastavení Quida", "Spravovat notifikace automaticky", "jiné")):
        d = json.loads((base / f"{lang}.json").read_text(encoding="utf-8"))
        opts = d["selector"]["notification_management"]["options"]
        assert opts == {"preserve": keep, "automatic": auto}
        assert word in d["config"]["step"]["confirm"]["data_description"]["notification_management"].lower()
        assert word in d["options"]["step"]["general"]["data_description"]["notification_management"].lower()
        assert "notification_config" in d["issues"]


async def test_event_entity_stays_available_when_the_notification_read_failed(hass):
    sim = await sim_with(notif_enabled=0).start()
    sim.error_replies[0x11] = (5, b"")
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), GEST)
        assert await setup_entry(hass, entry)
        assert entry.runtime_data.runtime.state.notif.error == "read_failed"
        assert hass.states.get(eid(hass, "event", "input", 2, "gestures")).state != "unavailable"
        assert sim.notif_writes == []  # preserve never writes
    finally:
        await sim.stop()
