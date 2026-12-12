"""Adapted from the independent review (review/extra-tests/test_review_extra_ha.py, scenarios R1, R2, R4, R5, R9, R10).

Credit: scenarios and first implementation by the independent reviewer session; adopted here as regular tests (loopback
simulators + in-process Home Assistant 2026.12.0). They kill mutants that the author's own tests missed:
m9 (``_beyond_hardware`` ignores thermometers; R1) and m7 (the wizard probe pauses a live runtime; R9).
"""

import asyncio

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.ha.replacement_env import NEW_FP, OLD_FP, preview, registry_snapshot, replace, start_sim, wait_loaded

LID = "d" * 32
WRITE_INSTS = (0x20, 0x23, 0x10, 0x15, 0x6A)


async def live(hass, old, options=None, logical_id=LID, counts=(8, 8, 0)):
    entry = make_entry(OLD_FP, "127.0.0.1", old.port, counts, options, logical_id=logical_id)
    assert await setup_entry(hass, entry)
    return entry


def hw_writes(sim):
    return [r for r in sim.requests if r[0] in WRITE_INSTS]


# R1 thermometers (author has no HA-level test)
async def test_R1_thermometers_smaller_larger_reexpand_keep_registry_and_values(hass):
    old = await start_sim(therm=3)
    small = await start_sim(item=7, therm=1)
    big = await start_sim(item=8, therm=3)
    for s, n in ((old, 3), (small, 1), (big, 3)):
        s.state.temp_tenths = {i: 200 + i for i in range(1, n + 1)}
        s.state.temp_status = {i: 0x80 for i in range(1, n + 1)}
    try:
        entry = await live(hass, old, counts=(8, 8, 3))
        ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
        t3 = next(e for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id) if e.unique_id.startswith(f"{LID}_temperature_3_"))
        ent_reg.async_update_entity(t3.entity_id, new_entity_id="sensor.my_t3", name="Boiler")
        await hass.async_block_till_done(wait_background_tasks=True)
        before = registry_snapshot(hass, entry)
        r = await preview(hass, entry, "127.0.0.1", small.port)
        text = r["description_placeholders"]["preview"]
        assert "Thermometers: channel(s) 2, 3 do not exist" in text, text
        r = await replace(hass, entry, "127.0.0.1", small.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, small)
        assert registry_snapshot(hass, entry) == before
        st = hass.states.get("sensor.my_t3")
        assert st is not None and st.state == "unavailable"
        # the common thermometer 1 reads the NEW device
        t1 = next(e for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id) if e.unique_id.startswith(f"{LID}_temperature_1_"))
        await wait_for(lambda: hass.states.get(t1.entity_id).state not in ("unavailable", "unknown"), 5)
        r = await replace(hass, entry, "127.0.0.1", big.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, big)
        assert registry_snapshot(hass, entry) == before
        await wait_for(lambda: hass.states.get("sensor.my_t3").state not in ("unavailable",), 5)
        assert hass.states.get("sensor.my_t3").attributes.get("friendly_name") is not None
        for s in (old, small, big):
            assert hw_writes(s) == [] or s is old
    finally:
        for s in (big, small, old):
            await s.stop()


# R2 volume counter + read-only (preserve) path: no 0x6A, total kept
VOLUME_OPTIONS = {
    "counter_poll_interval": 1,
    "inputs": {
        "1": {"profile": "counter", "unit_kind": "volume", "coefficient": 100.0, "max_rate_hz": 10000.0,
              "sensors": ["raw", "total", "converted"], "counter_generation": 1},
    },
}


async def _prime(hass, entry, sim, first, second):
    rt = entry.runtime_data.runtime
    sim.state.counters[0] = first
    await rt._read_counters()
    await asyncio.sleep(0.15)
    sim.state.counters[0] = second
    await rt._read_counters()
    return rt.state.counters[1]


async def test_R2_volume_readonly_counter_replacement_never_writes_counter_and_keeps_total(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live(hass, old, VOLUME_OPTIONS)
        v0 = await _prime(hass, entry, old, 100, 600)
        total, unit_total = v0.total_pulses, v0.unit_total
        assert unit_total > 0
        new.state.counters[0] = 3  # lower than old raw: must not subtract / produce false increment
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        rt = entry.runtime_data.runtime
        v = rt.state.counters[1]
        assert v.total_pulses == total and v.unit_total == unit_total and v.raw == 3
        assert new.counter_writes == [] and new.writes == [] and new.notif_writes == []
        assert hw_writes(new) == []
        # a restart (reload) keeps it too, no second gap
        gaps = v.gaps
        assert await hass.config_entries.async_reload(entry.entry_id)
        await wait_loaded(hass, entry, new)
        v = entry.runtime_data.runtime.state.counters[1]
        assert v.total_pulses == total
        assert hw_writes(new) == []
    finally:
        await new.stop()
        await old.stop()


# R4 unique_id reuse: after replacement
async def test_R4_after_replacement_new_flow_for_new_unit_is_duplicate_and_old_unit_is_free(hass):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live(hass, old)
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done"
        await wait_loaded(hass, entry, new)
        assert entry.unique_id == entry.data["fingerprint"] != OLD_FP
        # adding the NEW unit again: must abort as already configured
        f = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        f = await hass.config_entries.flow.async_configure(f["flow_id"], {"host": "127.0.0.1", "port": new.port})
        assert f["type"] is FlowResultType.ABORT, f
        # adding the OLD unit (repaired) while the entry now owns the new one: allowed (distinct physical unit) -> distinct logical id
        f = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        f = await hass.config_entries.flow.async_configure(f["flow_id"], {"host": "127.0.0.1", "port": old.port})
        assert f["type"] in (FlowResultType.FORM, FlowResultType.CREATE_ENTRY), f
        # ordinary reconfigure of the entry toward the OLD unit's address must be refused (different physical unit)
        rc = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
        rc = await hass.config_entries.flow.async_configure(rc["flow_id"], {"host": "127.0.0.1", "port": old.port})
        assert rc["type"] is FlowResultType.FORM and rc["errors"].get("base") == "different_device", rc
        assert entry.data["port"] == new.port
    finally:
        await new.stop()
        await old.stop()


# R5 legacy entry (no logical_id)
async def test_R5_legacy_entry_without_logical_id_replacement_is_deterministic(hass):
    """Documents OBSERVED behaviour of an UNSUPPORTED path (an entry without a logical id); it is not a supported migration."""
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry = await live(hass, old, logical_id=None)
        before = registry_snapshot(hass, entry)
        assert before[0] and all(k.startswith(OLD_FP) for k in before[0])
        r = await replace(hass, entry, "127.0.0.1", new.port)
        assert r["reason"] == "replace_done", r
        await wait_loaded(hass, entry, new)
        assert registry_snapshot(hass, entry) == before
        # the legacy entry's logical id is now the OLD unit's physical fingerprint
        assert entry.data["logical_id"] == OLD_FP and entry.data["fingerprint"] != OLD_FP
        # a repaired old unit added as a NEW entry gets a fresh uuid logical id: no identifier collision
        old2 = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), None, logical_id="f" * 32, address=0x31)
        assert await setup_entry(hass, old2)
        ents = {e.unique_id for e in er.async_entries_for_config_entry(er.async_get(hass), old2.entry_id)}
        ents1 = {e.unique_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
        assert ents and not (ents & ents1)
    finally:
        await new.stop()
        await old.stop()


# R9 live verified connection is never paused by a wizard probe of an unreachable target
async def test_R9_unreachable_target_never_pauses_the_live_old_connection(hass):
    import socket

    old = await start_sim()
    try:
        entry = await live(hass, old)
        rt = entry.runtime_data.runtime
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        dead_port = s.getsockname()[1]
        s.close()  # nothing listens here
        paused = {"n": 0}
        real_pause = rt.pause

        async def spy():
            paused["n"] += 1
            await real_pause()

        rt.pause = spy
        r = await preview(hass, entry, "127.0.0.1", dead_port)
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_device" and r["errors"]["base"] == "cannot_connect", r
        assert paused["n"] == 0 and rt.connected and entry.state is ConfigEntryState.LOADED
        assert len(old.writers) == 1
    finally:
        await old.stop()


# R10 same IP:port, single-client endpoint, runtime reconnects to the NEW unit before the wizard
async def test_R10_same_address_single_client_new_unit_wizard_reachable(hass):
    from tests.ha.conftest import make_state
    from tests.single_client_sim import SingleClientSim

    sim = await SingleClientSim(make_state(8, 8, 0)).start()
    try:
        entry = await live(hass, sim)
        sim.state.item = 7  # the new unit answers on the same address
        await sim.drop_connection()
        attempts, outcome = 0, None
        for attempts in range(1, 8):
            from homeassistant.data_entry_flow import FlowResultType as F

            r = await hass.config_entries.options.async_init(entry.entry_id)
            r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "replace_device"})
            r = await hass.config_entries.options.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
            outcome = (r["type"], r.get("step_id"), (r.get("errors") or {}).get("base"))
            print("R10 attempt", attempts, outcome, "rt.connected=", entry.runtime_data.runtime.connected)
            if r["step_id"] == "replace_preview":
                r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
                print("R10 final", r.get("reason"))
                assert r["reason"] == "replace_done"
                break
            hass.config_entries.options.async_abort(r["flow_id"])
            await asyncio.sleep(0.5)
        else:
            raise AssertionError(f"wizard never reached the preview: {outcome}")
        await wait_loaded(hass, entry, None)
        assert entry.data["fingerprint"] == NEW_FP
        assert [x for x in sim.requests if x[0] in WRITE_INSTS] == []
    finally:
        await sim.stop()
