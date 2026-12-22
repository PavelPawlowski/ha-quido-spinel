"""0.1.10: the replacement wizard in real Home Assistant (registries, entry, store) against loopback devices only."""

import asyncio

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.gesture_env import edge
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.ha.replacement_env import (
    NEW_FP,
    OLD_FP,
    no_hw_writes,
    open_wizard,
    preview,
    registry_snapshot,
    replace,
    start_sim,
    wait_loaded,
)

LID = "e" * 32


async def live_entry(hass, old, options=None):
    entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), options, logical_id=LID)
    assert await setup_entry(hass, entry)
    return entry


async def test_preview_writes_nothing_and_changes_nothing(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        before_data, before_options = dict(entry.data), dict(entry.options)
        old_writes = list(old.requests)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_preview"
        text = r["description_placeholders"]["preview"]
        assert "Same model and channel counts" in text and "Nothing is written" in text
        assert dict(entry.data) == before_data and dict(entry.options) == before_options and entry.unique_id == OLD_FP
        assert no_hw_writes(new) and no_hw_writes(old)
        assert entry.state is ConfigEntryState.LOADED and entry.runtime_data.runtime.state.ready  # old session untouched
        assert [x for x in old.requests[len(old_writes):] if x[0] in (0x20, 0x23, 0x10, 0x15, 0x6A)] == []
    finally:
        await new.stop()
        await old.stop()


async def test_same_model_swap_keeps_every_home_assistant_identity(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        ent_reg, dev_reg, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
        # the user personalises: entity id rename, user name, area, disabled entity
        sw = next(e for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id) if e.domain == "switch")
        renamed = ent_reg.async_update_entity(sw.entity_id, new_entity_id="switch.garage_light", name="Garage light")
        area = areas.async_create("Garage")
        child = dev_reg.async_get_child_device_by_identifier((DOMAIN, f"{LID}:output:2"), entry.entry_id)
        dev_reg.async_update_child_device(child.id, name_by_user="Pump", area_id=area.id)
        binary = next(e for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id) if e.domain == "binary_sensor")
        ent_reg.async_update_entity(binary.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
        await hass.async_block_till_done(wait_background_tasks=True)
        before = registry_snapshot(hass, entry)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        assert entry.data["fingerprint"] == NEW_FP and entry.unique_id == NEW_FP
        assert entry.data["logical_id"] == LID and entry.data["port"] == new.port
        assert registry_snapshot(hass, entry) == before  # entity ids, unique ids, devices, names, areas, disabled: identical
        assert ent_reg.async_get("switch.garage_light").unique_id == renamed.unique_id
        parent = dev_reg.async_get_device_by_identifier((DOMAIN, LID), entry.entry_id)
        assert parent.serial_number.endswith("0007")  # the parent now describes the new physical unit
        assert no_hw_writes(new) and no_hw_writes(old)
        assert len(new.writers) == 1
    finally:
        await new.stop()
        await old.stop()


def _uids(hass, entry):
    return {e.unique_id: e for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}


def _ch_uids(uids, kind, lo):
    return {u for u in uids if f"_{kind}_" in u and int(u.split(f"_{kind}_")[1].split("_")[0]) >= lo}


async def test_smaller_target_keeps_missing_channels_in_the_registry_and_a_later_larger_one_restores_them(hass):
    old, small, big = await start_sim(), await start_sim(item=7, n_in=4, n_out=2), await start_sim(item=8)
    try:
        entry = await live_entry(hass, old)
        ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
        # user personalisation on channels that the smaller device will not have
        child = dev_reg.async_get_child_device_by_identifier((DOMAIN, f"{LID}:input:7"), entry.entry_id)
        dev_reg.async_update_child_device(child.id, name_by_user="Door 7")
        out5 = next(e for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id) if e.unique_id.startswith(f"{LID}_output_5_"))
        ent_reg.async_update_entity(out5.entity_id, new_entity_id="switch.heater", name="Heater")
        await hass.async_block_till_done(wait_background_tasks=True)
        before = registry_snapshot(hass, entry)
        text = (await preview(hass, entry, "127.0.0.1", small.port))["description_placeholders"]["preview"]
        assert "Inputs: channel(s) 5, 6, 7, 8 do not exist" in text and "NOTHING is deleted automatically" in text
        assert "Outputs: channel(s) 3, 4, 5, 6, 7, 8 do not exist" in text
        r = await replace(hass, entry, "127.0.0.1", small.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, small)
        after = registry_snapshot(hass, entry)
        assert after == before  # HA removed nothing and nothing was removed by the integration (explicit registry inspection)
        st = hass.states.get("switch.heater")
        assert st is not None and st.state == "unavailable" and st.attributes.get("restored") is True
        assert dev_reg.async_get_child_device_by_identifier((DOMAIN, f"{LID}:input:7"), entry.entry_id).name_by_user == "Door 7"
        assert entry.options == {}  # nothing was dropped or invented in the options either
        # a later larger device brings the channels back with the SAME identities
        r = await replace(hass, entry, "127.0.0.1", big.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, big)
        assert registry_snapshot(hass, entry) == before
        again = hass.states.get("switch.heater")
        assert again is not None and again.state != "unavailable" and not again.attributes.get("restored")
        assert no_hw_writes(small) and no_hw_writes(big)
    finally:
        for s in (big, small, old):
            await s.stop()


async def test_larger_target_adds_the_extra_channels_as_new_devices_and_keeps_the_common_ones(hass):
    small, big = await start_sim(n_in=4, n_out=2), await start_sim(item=7)
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", small.port, (4, 2, 0), logical_id=LID)
        assert await setup_entry(hass, entry)
        before = registry_snapshot(hass, entry)
        text = (await preview(hass, entry, "127.0.0.1", big.port))["description_placeholders"]["preview"]
        assert "Different model or channel counts" in text and "new channel(s) 5, 6, 7, 8 are created" in text
        r = await replace(hass, entry, "127.0.0.1", big.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, big)
        after = registry_snapshot(hass, entry)
        assert all(after[0][k] == v for k, v in before[0].items()) and all(after[1][k] == v for k, v in before[1].items())
        assert _ch_uids(after[0], "input", 5) and _ch_uids(after[0], "output", 3)  # created now, default naming
        assert entry.data["counts"] == [8, 8, 0]
    finally:
        await big.stop()
        await small.stop()


async def test_output_restore_happens_only_after_confirmation_never_in_the_preview(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        eid = next(e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id) if e.unique_id == f"{LID}_output_1_control")
        await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
        assert old.state.outputs[0] is True and new.state.outputs[0] is False
        r = await preview(hass, entry, "127.0.0.1", new.port)
        assert "Output(s) 1" in r["description_placeholders"]["preview"] and "ON for 1" in r["description_placeholders"]["preview"]
        assert new.writes == []  # the preview sends nothing
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        assert r["reason"] == "replace_done"
        await wait_loaded(hass, entry, new)
        await wait_for(lambda: new.state.outputs[0] is True)  # existing restore policy, after verified identity of the NEW unit
        assert [w[0] for w in new.writes] == [0x20] and new.notif_writes == [] and new.counter_writes == []
        assert old.writes[-1:] and len(old.writes) == 1  # the old device got nothing during the swap
    finally:
        await new.stop()
        await old.stop()


COUNTER_OPTIONS = {
    "counter_poll_interval": 1,
    "inputs": {
        "1": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 10000.0,
              "sensors": ["raw", "total", "converted"], "counter_generation": 1},
    },
}


async def _prime_counter(hass, entry, sim, first, second):
    rt = entry.runtime_data.runtime
    sim.state.counters[0] = first
    await rt._read_counters()  # an implausible jump from the setup baseline: a gap, the checkpoint moves
    await asyncio.sleep(0.15)  # the plausibility bound needs elapsed time (max rate 10 kHz in these options)
    sim.state.counters[0] = second
    await rt._read_counters()
    view = rt.state.counters[1]
    assert view.total_pulses >= second - first and view.unit_total > 0
    return view


async def test_meter_total_survives_the_swap_and_counts_only_after_a_fresh_baseline(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old, COUNTER_OPTIONS)
        view = await _prime_counter(hass, entry, old, 5000, 6000)
        total, gaps = view.total_pulses, view.gaps
        new.state.counters[0] = 60000  # hardware raw value of the new unit: unrelated to the old one (and lower/higher)
        new.state.uptime = 5
        new.state.counters[0] = 20
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        rt = entry.runtime_data.runtime
        v = rt.state.counters[1]
        assert v.total_pulses == total and round(v.unit_total, 3) == 1.0  # nothing fabricated, nothing lost
        assert v.raw == 20 and v.gaps == gaps + 1 and v.replacement_pending is False and v.reason == "replacement"
        new.state.counters[0] = 70
        await asyncio.sleep(0.05)
        await rt._read_counters()
        v = rt.state.counters[1]
        assert v.total_pulses == total + 50 and v.reason == "ok"  # increments only AFTER the baseline
        assert entry.runtime_data.storage.doc.meters[1]["fingerprint"] == NEW_FP
        assert no_hw_writes(new)
    finally:
        await new.stop()
        await old.stop()


async def test_unreadable_counter_keeps_the_total_and_shows_the_pending_diagnostic_until_a_baseline_exists(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old, COUNTER_OPTIONS)
        view = await _prime_counter(hass, entry, old, 100, 400)
        total = view.total_pulses
        new.state.unsupported = {0x60}  # the new unit does not answer counter reads yet
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        rt = entry.runtime_data.runtime
        v = rt.state.counters[1]
        assert v.replacement_pending is True and v.total_pulses == total and v.raw is None
        stored = entry.runtime_data.storage.doc.meters[1]
        assert stored["replacement_pending"] is True and stored["raw_checkpoint"] is None  # not persisted as fresh
        new.state.unsupported = set()
        new.state.counters[0] = 9
        await rt._read_counters()
        v = rt.state.counters[1]
        assert v.replacement_pending is False and v.total_pulses == total and v.raw == 9 and v.reason == "replacement"
    finally:
        await new.stop()
        await old.stop()


async def test_repeated_replacements_keep_the_logical_identity_and_the_total(hass):
    a, b, c = await start_sim(), await start_sim(item=7), await start_sim(item=8)
    try:
        entry = await live_entry(hass, a, COUNTER_OPTIONS)
        view = await _prime_counter(hass, entry, a, 0, 777)
        before = registry_snapshot(hass, entry)
        for target in (b, c, a):  # A -> B -> C -> A again
            r = await replace(hass, entry, "127.0.0.1", target.port)
            assert r["reason"] == "replace_done", r
            await wait_loaded(hass, entry, target)
            assert entry.runtime_data.runtime.state.counters[1].total_pulses == 777
        assert entry.data["logical_id"] == LID and entry.data["fingerprint"] == OLD_FP
        assert registry_snapshot(hass, entry) == before
        assert entry.runtime_data.runtime.state.counters[1].gaps == view.gaps + 3
    finally:
        for s in (c, b, a):
            await s.stop()


# ------------------------------------------------------------------ refusals, staleness, ownership, failures


async def test_same_physical_unit_is_not_a_replacement(hass):
    old, other = await start_sim(), await start_sim()  # the same serial answering on a second endpoint
    try:
        entry = await live_entry(hass, old)
        r = await preview(hass, entry, "127.0.0.1", other.port)
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_device"
        assert r["errors"] == {"base": "replace_same_device"}
        assert entry.data["port"] == old.port and entry.unique_id == OLD_FP
    finally:
        await other.stop()
        await old.stop()


async def test_the_live_configured_address_is_refused_without_touching_the_connection(hass):
    old = await start_sim()
    try:
        entry = await live_entry(hass, old)
        n = len(old.requests)
        r = await preview(hass, entry, "127.0.0.1", old.port)
        assert r["errors"] == {"base": "replace_live_here"}
        assert len(old.requests) == n and entry.runtime_data.runtime.state.ready
    finally:
        await old.stop()


async def test_a_target_owned_by_another_entry_is_refused_in_preview_and_changes_nothing(hass):
    a, b = await start_sim(), await start_sim(item=7)
    try:
        first = await live_entry(hass, a)
        other = make_entry(NEW_FP, "127.0.0.1", b.port, (8, 8, 0), logical_id="f" * 32)
        assert await setup_entry(hass, other)
        r = await preview(hass, first, "127.0.0.1", b.port)
        assert r["errors"] == {"base": "replace_target_owned"}
        assert first.data["fingerprint"] == OLD_FP and other.data["fingerprint"] == NEW_FP
        assert no_hw_writes(a) and no_hw_writes(b)
    finally:
        await b.stop()
        await a.stop()


async def test_ownership_that_appears_between_preview_and_confirmation_blocks_the_apply(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        assert r["step_id"] == "replace_preview"
        usurper = make_entry(NEW_FP, "127.0.0.1", 9, (8, 8, 0), logical_id="9" * 32)  # another entry now claims the target
        await hass.config_entries.async_add(usurper)
        await hass.async_block_till_done(wait_background_tasks=True)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_device"
        assert r["errors"] == {"base": "replace_target_owned"}
        assert entry.data["fingerprint"] == OLD_FP and entry.unique_id == OLD_FP and entry.data["port"] == old.port
        assert no_hw_writes(new)
    finally:
        await new.stop()
        await old.stop()


async def test_a_target_that_changed_after_the_preview_needs_a_new_confirmation(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        new.state.inputs = [False] * 4  # the unit now reports fewer inputs than previewed (e.g. swapped again)
        new.state.counters = [0] * 4
        new.state.counter_modes = [3] * 4
        new.state.string = "Quido ETH 4/8; v0254.02.07; f66 97; t0"
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_preview" and r["errors"] == {"base": "replace_stale"}
        assert "(4/8/0)" in r["description_placeholders"]["preview"]  # the NEW preview shows the changed target
        assert entry.data["fingerprint"] == OLD_FP and entry.data["counts"] == [8, 8, 0]  # nothing applied
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})  # the re-confirmation
        assert r["reason"] == "replace_done"
        await wait_loaded(hass, entry, new)
        assert entry.data["counts"] == [4, 8, 0]
    finally:
        await new.stop()
        await old.stop()


async def test_options_changed_after_the_preview_is_stale(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        hass.config_entries.async_update_entry(entry, options={"notification_management": "automatic"})
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        assert r["errors"] == {"base": "replace_stale"} and "notification settings" in r["description_placeholders"]["preview"]
        assert entry.data["fingerprint"] == OLD_FP
    finally:
        await new.stop()
        await old.stop()


async def test_concurrent_replacements_toward_one_device_only_one_wins(hass):
    a, b, target = await start_sim(), await start_sim(item=11), await start_sim(item=7)
    try:
        e1 = await live_entry(hass, a)
        e2 = make_entry("0254-11", "127.0.0.1", b.port, (8, 8, 0), logical_id="8" * 32)
        assert await setup_entry(hass, e2)
        r1, r2 = await preview(hass, e1, "127.0.0.1", target.port), await preview(hass, e2, "127.0.0.1", target.port)
        assert r1["step_id"] == r2["step_id"] == "replace_preview"
        x, y = await asyncio.gather(
            hass.config_entries.options.async_configure(r1["flow_id"], {"confirm": True}),
            hass.config_entries.options.async_configure(r2["flow_id"], {"confirm": True}),
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        done = [r for r in (x, y) if r.get("reason") == "replace_done"]
        assert len(done) == 1, (x, y)
        owners = [e for e in (e1, e2) if e.data["fingerprint"] == NEW_FP]
        assert len(owners) == 1 and len({e.unique_id for e in (e1, e2)}) == 2
    finally:
        for s in (target, b, a):
            await s.stop()


async def test_marker_save_failure_changes_nothing_and_restores_the_live_connection(hass, monkeypatch):
    from custom_components.quido_spinel import storage as stmod

    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        before = (dict(entry.data), entry.unique_id, registry_snapshot(hass, entry))

        async def boom(self, new_fp):
            raise stmod.StoreSaveError("injected")

        monkeypatch.setattr(stmod.QuidoStorage, "begin_replacement", boom)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "replace_failed"
        assert "store_marker=failed" in r["description_placeholders"]["steps"]
        assert (dict(entry.data), entry.unique_id, registry_snapshot(hass, entry)) == before
        await wait_for(lambda: entry.runtime_data.runtime.state.ready and len(old.writers) == 1)  # restored
        assert no_hw_writes(new) and no_hw_writes(old)
        assert (await open_wizard(hass, entry))["type"] is FlowResultType.FORM  # the wizard can run again
    finally:
        await new.stop()
        await old.stop()


async def test_old_device_unreachable_entry_in_retry_can_be_replaced(hass):
    new = await start_sim(item=7)
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", 9, (8, 8, 0), logical_id=LID)
        assert not await setup_entry(hass, entry)
        assert entry.state is ConfigEntryState.SETUP_RETRY
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        assert entry.data["fingerprint"] == NEW_FP and entry.data["logical_id"] == LID
        assert no_hw_writes(new)
    finally:
        await new.stop()


async def test_same_address_after_the_old_device_dropped_off(hass):
    sim = await start_sim()
    try:
        entry = await live_entry(hass, sim)
        sim.state.item = 7  # a different unit now answers on the very same address (old one powered off)
        await sim.drop_connection()
        await wait_for(lambda: not entry.runtime_data.runtime.connected, 5)
        r = await replace(hass, entry, "127.0.0.1", sim.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, sim)
        assert entry.data["fingerprint"] == NEW_FP and entry.data["port"] == sim.port
    finally:
        await sim.stop()


async def test_abandoned_wizard_changes_nothing(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        hass.config_entries.options.async_abort(r["flow_id"])
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.data["fingerprint"] == OLD_FP and entry.runtime_data.runtime.state.ready
        assert no_hw_writes(new) and no_hw_writes(old)
        assert not hass.data.get("quido_spinel_physical_owners", {}).get(NEW_FP)
    finally:
        await new.stop()
        await old.stop()


async def test_device_trigger_and_commands_survive_the_swap_and_a_wrong_device_never_gets_a_command(hass):
    from homeassistant.helpers.device_registry import async_get as get_dev
    from custom_components.quido_spinel import device_trigger as dt

    old, new = await start_sim(), await start_sim(item=7)
    try:
        options = {"inputs": {"1": {"profile": "gestures", "max_clicks": 2, "hold_ms": 300, "gap_ms": 200, "gesture_format": "quido"}}}
        entry = await live_entry(hass, old, options)
        dev = get_dev(hass).async_get_child_device_by_identifier((DOMAIN, f"{LID}:input:1"), entry.entry_id)
        cfg = {"platform": "device", "domain": DOMAIN, "device_id": dev.id, "type": "press"}
        assert await dt.async_validate_trigger_config(hass, cfg)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        assert get_dev(hass).async_get_child_device_by_identifier((DOMAIN, f"{LID}:input:1"), entry.entry_id).id == dev.id
        assert await dt.async_validate_trigger_config(hass, cfg)  # the stored reference still validates
        got = []

        async def action(*args):
            got.append(args)

        unsub = await dt.async_attach_trigger(hass, cfg, action, {"trigger_data": {}})
        await edge(hass, new, 1, True)  # a live notification of the NEW unit reaches the SAME device trigger
        await wait_for(lambda: got, 3)
        unsub()
        assert no_hw_writes(new)
    finally:
        await new.stop()
        await old.stop()


# ------------------------------------------------------------------ truthful partial failures, cancellation, wrong device


async def test_reload_failure_after_the_entry_changed_is_reported_as_such(hass, monkeypatch):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        real = hass.config_entries.async_reload

        async def failing(entry_id):
            raise RuntimeError("injected reload failure")

        monkeypatch.setattr(hass.config_entries, "async_reload", failing)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        monkeypatch.setattr(hass.config_entries, "async_reload", real)
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "replace_saved_reload_failed", r
        steps = r["description_placeholders"]["steps"]
        assert "store_marker=saved" in steps and "entry=updated" in steps and "reload=failed:RuntimeError" in steps
        assert entry.data["fingerprint"] == NEW_FP  # the entry DID change: the report says so
        # recoverable by an ordinary reload: the new entry adopts the document and connects to the new unit
        assert await hass.config_entries.async_reload(entry.entry_id)
        await wait_loaded(hass, entry, new)
        assert no_hw_writes(new)
    finally:
        await new.stop()
        await old.stop()


async def test_cancelled_apply_restores_the_old_connection_and_leaves_no_claim(hass, monkeypatch):
    from custom_components.quido_spinel import storage as stmod

    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        gate = asyncio.Event()

        async def slow(self, new_fp):
            gate.set()
            await asyncio.sleep(30)

        monkeypatch.setattr(stmod.QuidoStorage, "begin_replacement", slow)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        task = asyncio.create_task(hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True}))
        await asyncio.wait_for(gate.wait(), 5)
        assert not entry.runtime_data.runtime.connected  # the live session is stopped while the apply runs
        # a command in that window is rejected at the controller and never reaches any device; the entities are
        # unavailable, so Home Assistant itself does not even deliver a service call to them
        n_writes = len(old.writes)
        from custom_components.quido_spinel.controller import CommandRejected

        try:
            await entry.runtime_data.runtime.controller.command(1, True)
        except CommandRejected:
            pass
        else:
            raise AssertionError("a command during the replacement window must be rejected")
        eid = next(e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id) if e.domain == "switch")
        assert hass.states.get(eid).state == "unavailable"
        await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
        assert len(old.writes) == n_writes and no_hw_writes(new)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await wait_for(lambda: entry.runtime_data.runtime.state.ready and len(old.writers) == 1, 10)
        assert entry.data["fingerprint"] == OLD_FP and len(old.writes) == n_writes and no_hw_writes(new)
        assert not hass.data["quido_spinel_physical_owners"].get(NEW_FP)
    finally:
        await new.stop()
        await old.stop()


async def test_after_the_swap_the_previous_unit_on_the_new_address_gets_no_command_and_changes_nothing(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        eid = next(e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id) if e.unique_id == f"{LID}_output_1_control")
        await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        await wait_loaded(hass, entry, new)
        await wait_for(lambda: new.state.outputs[0] is True)
        before = registry_snapshot(hass, entry)
        n_new = len(new.writes)
        new.state.item = 4242  # the OLD unit is plugged in at the new address: not the verified replacement
        new.state.outputs[0] = False
        assert not await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert len(new.writes) == n_new and new.state.outputs[0] is False  # no restore, no command
        assert registry_snapshot(hass, entry) == before
    finally:
        await new.stop()
        await old.stop()


async def test_a_failed_adoption_save_is_harmless_and_adoption_is_derived_again(hass, monkeypatch):
    from custom_components.quido_spinel import storage as stmod

    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old, COUNTER_OPTIONS)
        await _prime_counter(hass, entry, old, 10, 510)
        real = stmod.QuidoStorage.save
        calls = {"n": 0}

        async def flaky(self, mutate):
            if self.adopted_from and calls["n"] == 0:  # the very first save of the adopted document fails
                calls["n"] += 1
                raise stmod.StoreSaveError("injected")
            return await real(self, mutate)

        monkeypatch.setattr(stmod.QuidoStorage, "save", flaky)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        assert calls["n"] == 1
        v = entry.runtime_data.runtime.state.counters[1]
        assert v.total_pulses > 0 and v.gaps >= 1
    finally:
        await new.stop()
        await old.stop()


# ------------------------------------------------------------------ shutdown, restart, opt-in hardware policies


async def test_home_assistant_stopping_during_the_apply_never_brings_the_old_session_back(hass, monkeypatch):
    from custom_components.quido_spinel import shutdown_gate
    from custom_components.quido_spinel import storage as stmod

    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        gate = asyncio.Event()

        async def slow(self, new_fp):
            gate.set()
            await asyncio.sleep(30)

        monkeypatch.setattr(stmod.QuidoStorage, "begin_replacement", slow)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        task = asyncio.create_task(hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True}))
        await asyncio.wait_for(gate.wait(), 5)
        shutdown_gate(hass).begin()  # Home Assistant announces its stop while the replacement is mid-flight
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await hass.async_block_till_done()
        assert not entry.runtime_data.runtime.connected and old.writers == []  # nothing was resumed after the stop signal
        assert entry.data["fingerprint"] == OLD_FP and no_hw_writes(new) and no_hw_writes(old)
    finally:
        await new.stop()
        await old.stop()


async def test_restart_after_the_swap_keeps_the_identity_totals_and_a_pending_baseline(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old, COUNTER_OPTIONS)
        view = await _prime_counter(hass, entry, old, 100, 900)
        total = view.total_pulses
        new.state.unsupported = {0x60}
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        assert entry.runtime_data.runtime.state.counters[1].replacement_pending is True
        # a Home Assistant restart: unload and set the entry up again from what was stored
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await wait_loaded(hass, entry, new)
        v = entry.runtime_data.runtime.state.counters[1]
        assert v.replacement_pending is True and v.total_pulses == total  # still pending, nothing invented
        new.state.unsupported = set()
        new.state.counters[0] = 5
        await entry.runtime_data.runtime._read_counters()
        v = entry.runtime_data.runtime.state.counters[1]
        assert v.replacement_pending is False and v.total_pulses == total and v.reason == "replacement"
        assert no_hw_writes(new)
    finally:
        await new.stop()
        await old.stop()


async def test_managed_counter_edge_and_notification_policies_apply_only_after_confirmation_and_only_to_the_new_unit(hass):
    options = {
        "notification_management": "automatic",
        "counter_poll_interval": 1,
        "inputs": {"1": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising", "counter_generation": 1}},
    }
    old, new = await start_sim(), await start_sim(item=7)
    try:
        for s in (old, new):
            s.state.counter_modes = [0] * 8  # not yet in the wanted mode: the managed policy would have to write
            s.state.notif_enabled = 0
        entry = await live_entry(hass, old, options)
        await hass.async_block_till_done(wait_background_tasks=True)
        old_cw, old_nw = len(old.counter_writes), len(old.notif_writes)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        text = r["description_placeholders"]["preview"]
        assert "Notification management is 'automatic'" in text and "Managed counter edge on input(s) 1" in text
        assert no_hw_writes(new) and (len(old.counter_writes), len(old.notif_writes)) == (old_cw, old_nw)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        await wait_for(lambda: new.counter_writes and new.notif_writes, 10)  # existing policies, NEW unit, after confirmation
        assert (len(old.counter_writes), len(old.notif_writes)) == (old_cw, old_nw)  # nothing more for the old one
        assert new.writes == []  # no relay instruction: no output target was stored
    finally:
        await new.stop()
        await old.stop()


async def test_two_plans_built_before_either_apply_cannot_both_claim_the_target(hass):
    """The apply step re-checks and claims synchronously, independent of whatever the flows checked earlier."""
    from custom_components.quido_spinel import replacement as repl
    from custom_components.quido_spinel.replacement_plan import build_plan
    from custom_components.quido_spinel.runtime import probe_device

    a, b, target = await start_sim(), await start_sim(item=11), await start_sim(item=7)
    try:
        e1 = await live_entry(hass, a)
        e2 = make_entry("0254-11", "127.0.0.1", b.port, (8, 8, 0), logical_id="7" * 32)
        assert await setup_entry(hass, e2)
        ident = await probe_device("127.0.0.1", target.port)
        plans = []
        for e in (e1, e2):
            storage = await repl.load_storage(hass, e)
            plans.append(build_plan(e.data, e.options, storage.doc, ident, "127.0.0.1", target.port))
        assert all(p.blocked is None for p in plans)
        r1, r2 = await asyncio.gather(repl.apply(hass, e1, plans[0], ident), repl.apply(hass, e2, plans[1], ident))
        assert sorted([r1.status, r2.status]) == ["blocked", "done"], (r1, r2)
        assert [e.data["fingerprint"] for e in (e1, e2)].count(NEW_FP) == 1
        loser = e2 if r1.status == "done" else e1
        assert loser.runtime_data.runtime.state.ready  # the loser kept its own, untouched connection
    finally:
        for s in (target, b, a):
            await s.stop()


async def test_silently_lost_marker_write_is_reported_as_unusable_storage_not_as_done(hass, monkeypatch):
    """Home Assistant's Store swallows write errors (simulated by a no-op save of the marker). The consequence IS visible
    after the reload (the document still belongs to the old unit, so the new entry's storage is foreign/read-only) and
    must be reported as such instead of 'done'. Adapted from the independent review (R6 / NB-1)."""
    from homeassistant.helpers.storage import Store

    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live_entry(hass, old)
        real = Store.async_save

        async def silent(self, data):
            if isinstance(data, dict) and data.get("replacement"):
                return None  # HA would log a WriteError and return normally
            return await real(self, data)

        monkeypatch.setattr(Store, "async_save", silent)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "replace_storage_unusable", r
        steps = r["description_placeholders"]["steps"]
        assert "store_marker=saved" in steps and "entry=updated" in steps and "reload=ok" in steps and "storage=foreign" in steps
        assert r["description_placeholders"]["detail"] == "foreign"
        assert entry.data["fingerprint"] == NEW_FP  # the entry DID change: the report says so
        assert no_hw_writes(new)
    finally:
        await new.stop()
        await old.stop()


async def test_unusable_storage_text_does_not_claim_that_nothing_was_written(hass, monkeypatch):
    """Adapted from the independent review (R2a / R2-B1). With the opt-in notification policy the reload may write the
    new unit's notification settings even though the storage is unusable; counter-edge writes and relay restore do not
    happen. The user-facing text must say exactly that and must not make a blanket 'nothing was written' claim."""
    import json
    import pathlib
    import re

    from homeassistant.helpers.storage import Store

    options = {
        "notification_management": "automatic",
        "counter_poll_interval": 1,
        "inputs": {"1": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising", "counter_generation": 1}},
    }
    old, new = await start_sim(), await start_sim(item=7)
    try:
        for s in (old, new):
            s.state.counter_modes = [0] * 8
            s.state.notif_enabled = 0
        entry = await live_entry(hass, old, options)
        real = Store.async_save

        async def silent(self, data):
            if isinstance(data, dict) and data.get("replacement"):
                return None
            return await real(self, data)

        monkeypatch.setattr(Store, "async_save", silent)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_storage_unusable", r
        await asyncio.sleep(1.5)
        assert len(new.notif_writes) >= 1  # the existing opt-in policy still applies to the new unit
        assert new.counter_writes == [] and new.writes == []  # no counter edge (no durable boundary), no relay restore
    finally:
        await new.stop()
        await old.stop()
    root = pathlib.Path(__file__).resolve().parents[2]
    blanket = {
        "en": re.compile(r"nothing was written to any quido", re.I),
        "cs": re.compile(r"do žádného quida se nic nezapsalo", re.I),
    }
    for lang in ("en", "cs"):
        tr = json.loads((root / "custom_components/quido_spinel/translations" / f"{lang}.json").read_text(encoding="utf-8"))
        text = tr["options"]["abort"]["replace_storage_unusable"]
        assert not blanket[lang].search(text), (lang, text)
        assert "notif" in text.lower()  # names the one write that may have happened
    for doc, pat in (("en/replacement.md", blanket["en"]), ("cs/replacement.md", blanket["cs"]), ("en/recovery.md", blanket["en"])):
        body = (root / "docs" / doc).read_text(encoding="utf-8")
        for para in re.split(r"\n\s*\n", body):
            if "storage unusable" in para.lower() or "úložiště nepoužitelné" in para.lower():
                assert not pat.search(para), (doc, para[:200])
