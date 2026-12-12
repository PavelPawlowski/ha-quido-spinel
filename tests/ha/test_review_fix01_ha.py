"""Review fix 01 — real HA: the options generation connects a profile change to the counter ledger."""

from homeassistant.data_entry_flow import FlowResultType

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.ha.sample_clock import sample_clock  # noqa: F401  (fixture)
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
COUNTER = {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000, "sensors": ["total"]}


async def set_profile(hass, entry, profile, channel="3"):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": channel})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": profile, "invert": False})
    if profile == "binary":
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"device_class": "none"})
    else:
        r = await hass.config_entries.options.async_configure(
            r["flow_id"],
            {"sensors": ["total"], "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000.0, "counter_management": "preserve"},
        )
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_away_and_back_through_the_real_options_flow_never_counts_the_away_interval(hass, sample_clock):
    st = make_state()
    st.counters[2] = 900
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": COUNTER}})
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data
        rt.runtime.state  # baseline taken: raw 900, total 0
        st.counters[2] = 950
        await rt.runtime.poll_now()
        assert entry.runtime_data.runtime.state.counters[3].total_pulses == 50
        # the meter store refuses the boundary write while the profile is changed away. Corrected (review fix 03): the
        # injector patches QuidoStorage.save at CLASS level (the runtime and its backend are rebuilt on every reload, so
        # the earlier instance patch of the old backend fired zero times — its log is retained as evidence of vacuity)
        import copy

        from custom_components.quido_spinel.storage import QuidoStorage, StoreSaveError

        fired = []
        real_save = QuidoStorage.save

        async def injected(self, mutate):
            probe = copy.deepcopy(self.doc)
            mutate(probe)
            if any(isinstance(m, dict) and m.get("baseline_required") for m in probe.meters.values()):
                fired.append(1)
                raise StoreSaveError("injected")
            return await real_save(self, mutate)

        QuidoStorage.save = injected
        try:
            await set_profile(hass, entry, "binary")
        finally:
            QuidoStorage.save = real_save
        assert fired, "the failure injector never fired: this test would be vacuous"
        assert "counter_generation" not in entry.options["inputs"]["3"]  # leaving the counter profile invalidates the proof in the config entry
        st.counters[2] = 1000  # 50 more pulses while the profile is away
        await set_profile(hass, entry, "counter")
        assert entry.options["inputs"]["3"]["counter_generation"] == 2  # fresh, allocated by setup from the stored ledger generation 1
        v = entry.runtime_data.runtime.state.counters[3]
        assert v.total_pulses == 50 and v.raw == 1000 and v.reason in ("profile", "baseline_mode", "ok") and v.last_increment is None
        st.counters[2] = 1030
        await entry.runtime_data.runtime.poll_now()
        assert entry.runtime_data.runtime.state.counters[3].total_pulses == 80  # counting resumes from the fresh baseline
    finally:
        await sim.stop()


async def test_editing_a_counter_without_changing_the_profile_keeps_the_generation(hass):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": {**COUNTER, "counter_generation": 4}}})
        assert await setup_entry(hass, entry)
        await set_profile(hass, entry, "counter")
        assert entry.options["inputs"]["3"]["counter_generation"] == 4
    finally:
        await sim.stop()
