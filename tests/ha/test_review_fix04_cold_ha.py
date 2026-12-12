import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.storage import Store
from tests.ha.harness import make_hass, make_entry
from tests.ha.conftest import make_state
from tests.ha.test_review_fix01_ha import set_profile
from tests.test_runtime_counter_edge import seeded
from tests.tcp_simulator import QuidoSim

@pytest.mark.asyncio
async def test_unloaded_legacy_counter_options_edit_must_not_fabricate_continuity(tmp_path):
    h=await make_hass(str(tmp_path)); st=make_state(); st.counters[2]=950; sim=await QuidoSim(st).start()
    try:
        opts={'inputs':{'3':{'profile':'counter','unit_kind':'energy','coefficient':1000.0,'max_rate_hz':5000,'sensors':['total']}}}
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),opts)
        await Store(h,1,f'quido_spinel.{entry.entry_id}').async_save(seeded(profile_generation=1,unit_kind='energy',coefficient=1000.,unit_total=2.0))
        orig_setup=h.config_entries.async_setup
        async def deferred_setup(entry_id): return False
        h.config_entries.async_setup=deferred_setup
        await h.config_entries.async_add(entry)
        h.config_entries.async_setup=orig_setup
        assert entry.state is ConfigEntryState.NOT_LOADED and not sim.requests and 'counter_generation' not in entry.options['inputs']['3']
        await set_profile(h,entry,'counter')
        print('COLD state',entry.state,'options_generation',entry.options['inputs']['3'].get('counter_generation'),'requests',len(sim.requests),flush=True)
        assert entry.state is ConfigEntryState.NOT_LOADED
        assert await h.config_entries.async_setup(entry.entry_id)
        await h.async_block_till_done(wait_background_tasks=True)
        v=entry.runtime_data.runtime.state.counters[3]
        print('COLD result total',v.total_pulses,'converted',v.unit_total,'raw',v.raw,'reason',v.reason,'quality',v.quality,'generation',entry.options['inputs']['3'].get('counter_generation'),flush=True)
        assert v.total_pulses==900 and v.raw==950 and v.quality=='gap' and v.unit_total==2.0
    finally:
        await h.async_stop(force=True); await sim.stop()
