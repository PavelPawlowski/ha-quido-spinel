"""Review fix 03: the independent migration-collision probes (unmodified in substance) + fresh-generation cases."""
import pytest
from homeassistant.helpers.storage import Store
from tests.ha.harness import make_hass, make_entry, setup_entry
from tests.ha.conftest import make_state
from tests.tcp_simulator import QuidoSim
from tests.test_runtime_counter_edge import seeded

@pytest.mark.asyncio
@pytest.mark.parametrize('bad',['missing',None,'invalid',0,False])
async def test_invalid_generation_cannot_match_old_ledger(tmp_path,bad):
    h=await make_hass(str(tmp_path)); st=make_state(); st.counters[2]=950; sim=await QuidoSim(st).start()
    try:
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),{'inputs':{'3':{'profile':'counter','max_rate_hz':5000,'counter_generation':bad}}})
        if bad=='missing':
            del entry.options['inputs']['3']['counter_generation']
        ledger=seeded(profile_generation=1)
        await Store(h,1,f'quido_spinel.{entry.entry_id}').async_save(ledger)
        assert await setup_entry(h,entry)
        v=entry.runtime_data.runtime.state.counters[3]
        print('GEN',repr(bad),'migrated',entry.options['inputs']['3'].get('counter_generation'),'total',v.total_pulses,'raw',v.raw,'reason',v.reason,'quality',v.quality,flush=True)
        assert v.total_pulses==900 and v.raw==950 and v.quality=='gap'
    finally:
        await h.async_stop(force=True); await sim.stop()

@pytest.mark.asyncio
async def test_legacy_migration_once_then_versioned_restart(tmp_path):
    h=await make_hass(str(tmp_path)); st=make_state(); st.counters[2]=950; sim=await QuidoSim(st).start()
    try:
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),{'inputs':{'3':{'profile':'counter','max_rate_hz':5000}}})
        await Store(h,1,f'quido_spinel.{entry.entry_id}').async_save(seeded())
        orig=h.config_entries.async_update_entry; changes=[]
        def spy(e,**kw):
            if e is entry and 'options' in kw:changes.append(kw['options'])
            return orig(e,**kw)
        h.config_entries.async_update_entry=spy
        assert await setup_entry(h,entry)
        v=entry.runtime_data.runtime.state.counters[3]
        print('LEGACY initial',entry.options['inputs']['3']['counter_generation'],len(changes),v.total_pulses,v.raw,v.reason,v.quality,flush=True)
        assert entry.options['inputs']['3']['counter_generation']==1 and len(changes)==1 and (v.total_pulses,v.raw,v.quality)==(900,950,'gap')
        st.counters[2]=980; st.uptime+=1; await entry.runtime_data.runtime.poll_now()
        assert entry.runtime_data.runtime.state.counters[3].total_pulses==930
        st.counters[2]=990; st.uptime+=1
        await h.config_entries.async_reload(entry.entry_id); await h.async_block_till_done(wait_background_tasks=True)
        v=entry.runtime_data.runtime.state.counters[3]
        print('LEGACY reload',len(changes),v.total_pulses,v.raw,v.reason,v.quality,flush=True)
        assert len(changes)==1 and (v.total_pulses,v.raw,v.quality)==(940,990,'ok')
        assert not ({x[0] for x in sim.requests}&{0x6a,0x61,0x62,0x10,0x15,0x20,0x23})
    finally:
        await h.async_stop(force=True); await sim.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("ledger_gen,expect", [(None, 1), (0, 1), (1, 2), (4, 5)])
async def test_the_fresh_generation_differs_from_whatever_the_ledger_already_holds(tmp_path, ledger_gen, expect):
    h = await make_hass(str(tmp_path)); st = make_state(); st.counters[2] = 950; sim = await QuidoSim(st).start()
    try:
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": {"profile": "counter", "max_rate_hz": 5000}}})
        await Store(h, 1, f"quido_spinel.{entry.entry_id}").async_save(seeded(profile_generation=ledger_gen))
        assert await setup_entry(h, entry)
        v = entry.runtime_data.runtime.state.counters[3]
        assert entry.options["inputs"]["3"]["counter_generation"] == expect
        assert (v.total_pulses, v.raw, v.reason, v.quality) == (900, 950, "profile", "gap")
        assert not ({q[0] for q in sim.requests} & {0x6A, 0x61, 0x62, 0x10, 0x15, 0x20, 0x23})
    finally:
        await h.async_stop(force=True); await sim.stop()


@pytest.mark.asyncio
async def test_a_healthy_positive_generation_is_never_changed_and_keeps_continuity(tmp_path):
    h = await make_hass(str(tmp_path)); st = make_state(); st.counters[2] = 950; sim = await QuidoSim(st).start()
    try:
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": {"profile": "counter", "max_rate_hz": 5000, "counter_generation": 1}}})
        await Store(h, 1, f"quido_spinel.{entry.entry_id}").async_save(seeded(profile_generation=1))
        assert await setup_entry(h, entry)
        v = entry.runtime_data.runtime.state.counters[3]
        assert entry.options["inputs"]["3"]["counter_generation"] == 1 and (v.total_pulses, v.reason, v.quality) == (950, "ok", "ok")
    finally:
        await h.async_stop(force=True); await sim.stop()
