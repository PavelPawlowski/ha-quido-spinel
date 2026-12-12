"""Fix cycle 02: HA-level regressions (options flow, corrupt ledger, temperature set, unit identity)."""

from custom_components.quido_spinel.metering import MeterLedger
from tests.tcp_simulator import QuidoSim



async def test_options_flow_invalid_or_missing_coefficient_returns_a_translated_form(hass, sim):
    import math as _m

    from tests.ha.harness import make_entry, setup_entry

    entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": {"profile": "counter"}}})
    assert await setup_entry(hass, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "3"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "counter", "invert": False})
    flow = hass.config_entries.options._progress[r["flow_id"]]  # call the step directly: bypasses the UI schema
    for bad in (None, 0, -1, _m.nan, _m.inf, "x", True):
        data = {"sensors": ["total"], "unit_kind": "energy", "max_rate_hz": 50.0, "confirm_metrology_change": True}
        if bad is not None:
            data["coefficient"] = bad
        res = await flow.async_step_input_counter(data)
        assert res["type"].value == "form" and res["errors"] == {"coefficient": "invalid_coefficient"}, bad


async def test_a_corrupt_stored_ledger_is_preserved_reported_and_isolated(hass):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.quido_spinel.const import DOMAIN
    from tests.ha.conftest import make_state
    from tests.ha.harness import make_entry, setup_entry
    from tests.ha.test_entities import eid

    corrupt = MeterLedger("0254-4242", 3, bits=16, raw_checkpoint=5, total_pulses=2).to_dict()
    corrupt["raw_checkpoint"] = "not-a-number"
    ok = MeterLedger("0254-4242", 4, bits=16, raw_checkpoint=0).to_dict()
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0),
                           {"inputs": {"3": {"profile": "counter"}, "4": {"profile": "counter", "max_rate_hz": 5000}}})
        from homeassistant.helpers.storage import Store

        await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_save(
            {"schema_version": 1, "fingerprint": "0254-4242", "meters": {"3": corrupt, "4": ok}}
        )
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        assert rt.state.counters[3].quality == "corrupt" and rt.state.counters[4].quality in ("ok", "gap")
        await rt.poll_now()
        assert entry.runtime_data.storage.doc.meters[3]["raw_checkpoint"] == "not-a-number"  # never overwritten
        assert rt.state.groups["inputs"].available and rt.state.groups["counters"].available
        assert (DOMAIN, f"counter_corrupt_3_{entry.entry_id}") in ir.async_get(hass).issues
        assert hass.states.get(eid(hass, "sensor", "input", 3, "total")).state == "unavailable"
        assert hass.states.get(eid(hass, "switch", "output", 1, "control")).state == "off"
    finally:
        await sim.stop()


async def test_temperature_slot_set_must_match_the_reported_count(hass):
    from tests.ha.conftest import make_state
    from tests.ha.harness import make_entry, setup_entry

    st = make_state(therm=2)
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 2))
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        assert rt.state.groups["temperature"].available
        rec = lambda n: bytes([n, 0x80]) + (150).to_bytes(2, "big") + bytes(4) + b" " * 10  # noqa: E731
        for bad in (rec(1) + rec(3), rec(1) + rec(1), rec(1), rec(1) + rec(2) + rec(3)):
            sim.response_override[0x58] = bad
            await rt.poll_now()
            assert not rt.state.groups["temperature"].available, bad
            assert all(not v.available for v in rt.state.temperatures.values())
            assert rt.state.groups["inputs"].available and rt.state.groups["outputs"].available
        sim.response_override[0x58] = rec(1) + rec(2)
        await rt.poll_now()
        assert rt.state.groups["temperature"].available
    finally:
        await sim.stop()


async def test_unit_profile_round_trip_creates_new_statistics_identities_and_keeps_boundaries(hass, sim):
    from homeassistant.helpers import entity_registry as er

    from custom_components.quido_spinel.const import DOMAIN
    from tests.ha.harness import make_entry, setup_entry
    from tests.ha.test_entities import uid

    def opts(kind, coef):
        return {"inputs": {"3": {"profile": "counter", "unit_kind": kind, "coefficient": coef, "max_rate_hz": 5000, "sensors": ["total", "converted"]}}}

    entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), opts("energy", 1000.0))
    assert await setup_entry(hass, entry)
    ent = er.async_get(hass)
    e1 = ent.async_get_entity_id("sensor", DOMAIN, uid("input", 3, "energy"))
    assert e1
    seen = [e1]
    for kind, coef, role in (("volume", 100.0, "volume_u2"), ("energy", 1000.0, "energy_u3")):
        hass.config_entries.async_update_entry(entry, options=opts(kind, coef))
        await hass.async_block_till_done(wait_background_tasks=True)
        new = ent.async_get_entity_id("sensor", DOMAIN, uid("input", 3, role))
        assert new and new not in seen, role  # a return to energy is NOT the first energy identity (entity_id = statistics id)
        seen.append(new)
        led = entry.runtime_data.storage.doc.meters[3]
        assert led["unit_kind"] == kind and led["unit_total"] == 0.0
    assert ent.async_get_entity_id("sensor", DOMAIN, uid("input", 3, "energy")) is None  # old identity retired
    assert entry.runtime_data.runtime.state.counters[3].unit_total == 0.0
    assert sim.writes == []


async def test_conversion_overflow_is_visible_as_a_gap_and_derived_power_is_unknown(hass):
    from homeassistant.helpers.storage import Store

    from custom_components.quido_spinel.const import DOMAIN
    from tests.ha.conftest import make_state
    from tests.ha.harness import make_entry, setup_entry
    from tests.ha.test_entities import eid

    led = MeterLedger("0254-4242", 3, bits=16, raw_checkpoint=0, unit_kind="energy", coefficient=1e-308, unit_total=1e308, profile_generation=1, runtime_s=99, wall=__import__("time").time() - 1).to_dict()
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        opts = {"inputs": {"3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1e-308, "max_rate_hz": 10000, "sensors": ["total", "converted", "derived", "rate"], "counter_generation": 1}}}  # versioned = provably unchanged config
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), opts)
        await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_save({"schema_version": 1, "fingerprint": "0254-4242", "meters": {"3": led}})
        assert await setup_entry(hass, entry)
        st.counters[2] = 100
        await entry.runtime_data.runtime.poll_now()
        await hass.async_block_till_done()
        total = hass.states.get(eid(hass, "sensor", "input", 3, "total"))
        energy = hass.states.get(eid(hass, "sensor", "input", 3, "energy"))
        power = hass.states.get(eid(hass, "sensor", "input", 3, "power"))
        v = entry.runtime_data.runtime.state.counters[3]
        assert v.reason == "conversion" and v.quality == "gap" and v.gaps == 1 and total.state == "100"
        assert energy.attributes["quality"] == "gap" and energy.attributes["last_reason"] == "conversion"
        assert power.state in ("unknown", "unavailable") and float(energy.state) == 1e308
    finally:
        await sim.stop()
