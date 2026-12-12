import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from tests.ha.harness import make_hass,make_entry,setup_entry
from tests.ha.conftest import make_state
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

@pytest.mark.asyncio
async def test_disabled_output_child_is_not_restored_during_startup(tmp_path):
    h=await make_hass(str(tmp_path)); st=make_state(); sim=await QuidoSim(st).start()
    try:
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),{'outputs':{'1':{'type':'switch','authority':'ha'}}})
        assert await setup_entry(h,entry)
        sw=eid(h,'switch','output',1,'control')
        await h.services.async_call('switch','turn_on',{'entity_id':sw},blocking=True)
        await h.async_block_till_done(wait_background_tasks=True)
        v=entry.runtime_data.runtime.controller.view(1)
        print('BEFORE target',v.desired,'readback',st.outputs[0],'writes',sim.writes,flush=True)
        assert v.desired is True and st.outputs[0] is True
        child=entry.runtime_data.child_ids[('output',1)]; reg=dr.async_get(h)
        assert await h.config_entries.async_unload(entry.entry_id)
        assert entry.state is ConfigEntryState.NOT_LOADED and st.outputs[0] is True
        reg.async_update_child_device(child,disabled_by=dr.DeviceEntryDisabler.USER)
        await h.async_block_till_done(wait_background_tasks=True)
        assert reg.async_get(child).disabled_by is dr.DeviceEntryDisabler.USER
        st.outputs[0]=False; sim.writes.clear(); sim.requests.clear()
        assert await h.config_entries.async_setup(entry.entry_id)
        await h.async_block_till_done(wait_background_tasks=True)
        v=entry.runtime_data.runtime.controller.view(1)
        print('AFTER disabled',reg.async_get(child).disabled_by,'target',v.desired,'readback',st.outputs[0],'writes',[(hex(i),d.hex()) for i,d in sim.writes],'requests',[(hex(i),d.hex()) for i,s,d in sim.requests if i==0x20],flush=True)
        assert v.desired is True
        assert not [r for r in sim.requests if r[0]==0x20] and st.outputs[0] is False
    finally:
        await h.async_stop(force=True); await sim.stop()
