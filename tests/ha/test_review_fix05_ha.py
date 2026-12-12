"""Fix 05: only the validated-store allocator creates positive proof; the options flow only invalidates it."""

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.storage import Store

from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, make_hass
from tests.ha.test_review_fix01_ha import set_profile
from tests.tcp_simulator import QuidoSim
from tests.test_runtime_counter_edge import seeded


async def _cold(tmp_path, input_cfg, ledger_gen, flow_profile):
    h = await make_hass(str(tmp_path))
    st = make_state()
    st.counters[2] = 950
    sim = await QuidoSim(st).start()
    entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": input_cfg}})
    await Store(h, 1, f"quido_spinel.{entry.entry_id}").async_save(
        seeded(profile_generation=ledger_gen, unit_kind="energy", coefficient=1000.0, unit_total=2.0)
    )
    orig = h.config_entries.async_setup

    async def deferred(entry_id):
        return False

    h.config_entries.async_setup = deferred
    await h.config_entries.async_add(entry)
    h.config_entries.async_setup = orig
    assert entry.state is ConfigEntryState.NOT_LOADED and not sim.requests
    await set_profile(h, entry, flow_profile)
    assert entry.state is ConfigEntryState.NOT_LOADED and not sim.requests
    return h, sim, entry


@pytest.mark.parametrize("old_gen", [1, 2, 7])
async def test_cold_binary_with_valid_generation_to_counter_never_matches_a_stale_ledger(tmp_path, old_gen):
    h, sim, entry = await _cold(tmp_path, {"profile": "binary", "counter_generation": old_gen}, 2, "counter")
    try:
        assert "counter_generation" not in entry.options["inputs"]["3"]  # the flow invalidates, it never mints proof
        assert await h.config_entries.async_setup(entry.entry_id)
        await h.async_block_till_done(wait_background_tasks=True)
        v = entry.runtime_data.runtime.state.counters[3]
        assert v.total_pulses == 900 and v.raw == 950 and v.quality == "gap" and v.unit_total == 2.0
        assert entry.options["inputs"]["3"]["counter_generation"] == 3  # allocator: ledger generation + 1
    finally:
        await h.async_stop(force=True)
        await sim.stop()
