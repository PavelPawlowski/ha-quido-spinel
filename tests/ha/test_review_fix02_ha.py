"""Review fix 02 — real HA: legacy counter options get one stable positive generation; failure injection that fires."""

import copy

import pytest
from homeassistant.helpers.storage import Store

from custom_components.quido_spinel.const import DOMAIN
from custom_components.quido_spinel.metering import MeterLedger
from custom_components.quido_spinel.storage import QuidoStorage
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.ha.sample_clock import sample_clock  # noqa: F401  (fixture)
from tests.ha.test_review_fix01_ha import COUNTER, set_profile
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
PROHIBITED = {0x6A, 0x61, 0x62, 0x10, 0x15, 0x20, 0x23, 0xE4, 0xE0, 0xE3}


def legacy_ledger(**kw):
    import time

    return MeterLedger(FP, 3, bits=16, raw_checkpoint=900, runtime_s=99, wall=time.time() - 1, total_pulses=900, **kw).to_dict()


async def seed(hass, entry, ledger):
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_save({"schema_version": 1, "fingerprint": FP, "meters": {"3": ledger}})


async def test_legacy_counter_options_are_migrated_once_with_a_conservative_baseline_then_continuity_holds(hass, sample_clock):
    st = make_state()
    st.counters[2] = 950  # pulses that arrived while the old version was not tracking this profile
    sim = await QuidoSim(st).start()
    try:
        legacy = {k: v for k, v in COUNTER.items()}  # no counter_generation key at all: a 0.1.0 / pre-generation entry
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": legacy}})
        await seed(hass, entry, legacy_ledger())
        updates = []
        orig = hass.config_entries.async_update_entry

        def spy(e, **kw):
            updates.append(kw)
            return orig(e, **kw)

        hass.config_entries.async_update_entry = spy
        assert await setup_entry(hass, entry)
        assert entry.options["inputs"]["3"]["counter_generation"] == 1 and len(updates) == 1  # stabilised once
        rt = entry.runtime_data.runtime
        v = rt.state.counters[3]
        assert (v.total_pulses, v.raw, v.reason, v.quality) == (900, 950, "profile", "gap") and v.rate_pps is None
        st.counters[2] = 980
        await rt.poll_now()
        assert rt._trackers[3].ledger.total_pulses == 930  # then new pulses count
        saved = entry.runtime_data.storage.doc.meters[3]
        assert saved["profile_generation"] == 1
        # unchanged, versioned reload: legitimate continuity including the offline delta, no second migration
        st.counters[2] = 1000
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        v2 = entry.runtime_data.runtime.state.counters[3]
        assert (v2.total_pulses, v2.reason, v2.quality) == (950, "ok", "ok")
        assert len(updates) == 1 and entry.options["inputs"]["3"]["counter_generation"] == 1
        assert not {q[0] for q in sim.requests} & PROHIBITED and sim.counter_writes == [] and sim.writes == []
    finally:
        await sim.stop()


async def test_a_new_native_counter_profile_gets_a_positive_generation(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        assert await setup_entry(hass, entry)
        await set_profile(hass, entry, "counter")
        assert entry.options["inputs"]["3"]["counter_generation"] >= 1
    finally:
        await sim.stop()


async def test_editing_a_legacy_counter_without_a_profile_change_still_yields_a_positive_generation(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": dict(COUNTER)}})
        assert await setup_entry(hass, entry)
        await set_profile(hass, entry, "counter")
        assert entry.options["inputs"]["3"]["counter_generation"] >= 1
    finally:
        await sim.stop()


async def test_the_failure_injector_really_fires_and_away_back_through_the_real_flow_never_counts_the_interval(hass, monkeypatch):
    """Corrected evidence for the review-fix-01 scenario: the injector patches QuidoStorage.save at CLASS level (the
    runtime and its backend are rebuilt on every reload), counts its calls and asserts that it fired."""
    st = make_state()
    st.counters[2] = 900
    sim = await QuidoSim(st).start()
    fired = []
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": {**COUNTER, "counter_generation": 1}}})
        await seed(hass, entry, legacy_ledger(profile_generation=1))
        assert await setup_entry(hass, entry)
        orig_save = QuidoStorage.save

        async def injected(self, mutate):
            probe = copy.deepcopy(self.doc)
            mutate(probe)
            if any(isinstance(m, dict) and m.get("baseline_required") for m in probe.meters.values()):
                fired.append("boundary-save")
                from custom_components.quido_spinel.storage import StoreSaveError

                raise StoreSaveError("injected")
            return await orig_save(self, mutate)

        monkeypatch.setattr(QuidoStorage, "save", injected)
        await set_profile(hass, entry, "binary")
        assert fired, "the failure injector never fired: this test would be vacuous"
        monkeypatch.setattr(QuidoStorage, "save", orig_save)
        st.counters[2] = 1000
        await set_profile(hass, entry, "counter")
        v = entry.runtime_data.runtime.state.counters[3]
        assert v.total_pulses == 900 and v.raw == 1000 and v.reason == "profile" and v.last_increment is None
        assert entry.options["inputs"]["3"]["counter_generation"] == 2  # allocated by setup from the stored ledger, never by the flow
    finally:
        await sim.stop()
