import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.config_entries import ConfigEntryState
from tests.ha.harness import make_hass,make_entry,setup_entry
from tests.ha.conftest import make_state
from tests.tcp_simulator import QuidoSim

@pytest.mark.asyncio
async def test_persisted_disabled_input_child_blocks_counter_write_during_setup(tmp_path):
    h=await make_hass(str(tmp_path)); st=make_state(); st.counter_modes[2]=2; st.counter_modes[3]=2
    sim=await QuidoSim(st).start()
    try:
        counter={'profile':'counter','counter_management':'managed','counter_edge':'rising','max_rate_hz':5000,'sensors':['total'],'counter_generation':1}
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),{'inputs':{'3':dict(counter),'4':dict(counter)}})
        assert await setup_entry(h,entry)
        registry=dr.async_get(h); child_id=entry.runtime_data.child_ids[('input',3)]
        assert sim.counter_writes==[] and registry.async_get(child_id).disabled_by is None
        assert await h.config_entries.async_unload(entry.entry_id)
        assert entry.state is ConfigEntryState.NOT_LOADED
        registry.async_update_child_device(child_id,disabled_by=dr.DeviceEntryDisabler.USER)
        await h.async_block_till_done(wait_background_tasks=True)
        assert registry.async_get(child_id).disabled_by is dr.DeviceEntryDisabler.USER
        st.counter_modes[2]=3; st.counter_modes[3]=3; st.counters[2]=123; st.counters[3]=456
        sim.counter_writes.clear(); sim.requests.clear()
        assert await h.config_entries.async_setup(entry.entry_id)
        await h.async_block_till_done(wait_background_tasks=True)
        print('REGISTRY disabled',registry.async_get(child_id).disabled_by,'disabled_runtime',entry.runtime_data.runtime._disabled_inputs,'writes',[(hex(i),d.hex()) for i,d in sim.counter_writes],'raw_3',st.counters[2],'raw_4',st.counters[3],flush=True)
        assert (0x6a,b'\x84') in sim.counter_writes, 'enabled sibling should reconcile'
        assert all(not (i==0x6a and d==b'\x83') for i,d in sim.counter_writes), 'persistently disabled child was written during setup'
        assert st.counters[2]==123
    finally:
        await h.async_stop(force=True); await sim.stop()
