"""Fix cycle 05: gesture events must not fire once whole-integration teardown has begun.

The unload case reproduces QA05 (real HA core, loopback simulator, injected fake clock) and is a genuine RED
against 550e809. The runtime_stop case injects a suspending controller.shutdown: it is a CONDITIONAL stress test
(the current shutdown has no internal await), not proof that the unmodified stop yields.
"""
import asyncio
import pytest
from tests.fake_clock import FakeClock
from tests.ha.harness import make_hass, make_entry, setup_entry, wait_for
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim
from custom_components.quido_spinel import async_unload_entry

@pytest.mark.asyncio
@pytest.mark.parametrize('phase',['runtime_stop','ha_unload'])
async def test_held_gesture_does_not_fire_after_teardown_begins(tmp_path,monkeypatch,phase):
    hass=await make_hass(str(tmp_path)); sim=await QuidoSim().start(); task=None; release=asyncio.Event(); entered=asyncio.Event(); dispatched=[]; changed=[]
    try:
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),{'inputs':{'2':{'profile':'gestures','hold_ms':250}}})
        assert await setup_entry(hass,entry)
        rt=entry.runtime_data.runtime; clock=FakeClock(); rt._clock=clock; rt._setup_gestures(); rt._engines[2].snapshot(False)
        entity=eid(hass,'event','input',2,'gestures'); assert entity
        original=rt._on_gesture
        def observe(ch,event):
            dispatched.append((ch,event.kind,event.level)); original(ch,event)
        rt._on_gesture=observe
        def changed_event(ev):
            if ev.data.get('entity_id')==entity and ev.data.get('new_state') is not None:
                changed.append(ev.data['new_state'].attributes.get('event_type'))
        unsub=hass.bus.async_listen('state_changed',changed_event)
        await sim.notify_single(2,True)
        await wait_for(lambda: bool(dispatched))
        await hass.async_block_till_done()
        assert dispatched==[(2,'press',None)] and hass.states.get(entity).attributes['event_type']=='press'
        changed.clear()
        if phase=='runtime_stop':
            original_shutdown=rt.controller.shutdown
            monkeypatch.setattr(rt._wake,'set',lambda: None)  # model supervisor blocked in ongoing I/O
            async def blocked_shutdown():
                entered.set(); await release.wait(); await original_shutdown()
            monkeypatch.setattr(rt.controller,'shutdown',blocked_shutdown)
            task=asyncio.create_task(rt.stop())
        else:
            original_unload=hass.config_entries.async_unload_platforms
            async def blocked_unload(*args,**kwargs):
                entered.set(); await release.wait(); return await original_unload(*args,**kwargs)
            monkeypatch.setattr(hass.config_entries,'async_unload_platforms',blocked_unload)
            task=asyncio.create_task(async_unload_entry(hass,entry))
        await entered.wait(); stopping=rt._stopping; epoch=rt._conn.epoch
        clock.advance(250)
        await hass.async_block_till_done()
        state=hass.states.get(entity).attributes.get('event_type')
        print('phase=',phase,'stopping=',stopping,'epoch=',epoch,'dispatched=',dispatched,'entity_event_type=',state,'state_changed_events=',changed,flush=True)
        assert all(e[1]!='hold' for e in dispatched), 'hold dispatched after teardown began'
        assert state!='hold_1' and 'hold_1' not in changed
        unsub()
    finally:
        release.set()
        if task:
            try: await task
            except Exception: pass
        monkeypatch.undo()
        await hass.async_stop(force=True)
        await sim.stop()

@pytest.mark.asyncio
async def test_runtime_stop_timer_at_first_await(tmp_path,monkeypatch):
    hass=await make_hass(str(tmp_path)); sim=await QuidoSim().start(); release=asyncio.Event(); entered=asyncio.Event(); events=[]; bus=[]; task=None
    try:
        entry=make_entry('0254-4242','127.0.0.1',sim.port,(8,8,0),{'inputs':{'2':{'profile':'gestures','hold_ms':250}}})
        assert await setup_entry(hass,entry)
        rt=entry.runtime_data.runtime; clock=FakeClock(); rt._clock=clock; rt._setup_gestures(); rt._engines[2].snapshot(False)
        entity=eid(hass,'event','input',2,'gestures'); original=rt._on_gesture
        def observe(ch,event): events.append((ch,event.kind,event.level)); original(ch,event)
        rt._on_gesture=observe
        def listener(ev):
            if ev.data.get('entity_id')==entity and ev.data.get('new_state') is not None: bus.append(ev.data['new_state'].attributes.get('event_type'))
        hass.bus.async_listen('state_changed',listener)
        await sim.notify_single(2,True); await wait_for(lambda:bool(events)); await hass.async_block_till_done(); bus.clear()
        original_shutdown=rt.controller.shutdown
        async def blocked_shutdown():
            entered.set(); clock.advance(250); await release.wait(); await original_shutdown()
        monkeypatch.setattr(rt.controller,'shutdown',blocked_shutdown)
        task=asyncio.create_task(rt.stop()); await entered.wait(); await hass.async_block_till_done()
        state=hass.states.get(entity).attributes.get('event_type')
        print('phase=runtime_stop_first_await stopping=',rt._stopping,'epoch=',rt._conn.epoch,'dispatched=',events,'entity_event_type=',state,'state_changed_events=',bus,flush=True)
        assert not any(e[1]=='hold' for e in events), 'hold dispatched while shutdown was blocked'
    finally:
        release.set()
        if task: await task
        monkeypatch.undo(); await hass.async_stop(force=True); await sim.stop()


@pytest.mark.parametrize("failure", ["false", "raises"])
async def test_a_failed_unload_does_not_leave_the_loaded_runtime_permanently_gated(tmp_path, monkeypatch, failure):
    hass = await make_hass(str(tmp_path))
    sim = await QuidoSim().start()
    try:
        opts = {"inputs": {"2": {"profile": "gestures"}, "3": {"profile": "gestures"}}}
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), opts)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        events = []
        original = rt._on_gesture
        rt._on_gesture = lambda ch, ev: (events.append((ch, ev.kind)), original(ch, ev))

        async def failing(*a, **k):
            if failure == "raises":
                raise RuntimeError("platform unload failed")
            return False

        monkeypatch.setattr(hass.config_entries, "async_unload_platforms", failing)
        try:
            result = await async_unload_entry(hass, entry)
            assert result is False
        except RuntimeError:
            assert failure == "raises"
        monkeypatch.undo()
        assert not rt._gestures_gated and rt._conn.connected and not rt._stopping
        # UNARMED until a known released state: a press edge arriving first is ignored, no replay
        await sim.notify_single(2, True)
        await asyncio.sleep(0.05)
        assert events == []
        await sim.notify_single(2, False)  # known release re-arms (live edge)
        await sim.notify_single(2, True)
        await wait_for(lambda: events == [(2, "press")])
        assert sim.writes == []  # no incidental output action
    finally:
        await hass.async_stop(force=True)
        await sim.stop()


async def test_unload_gates_every_channel_not_only_one(tmp_path):
    hass = await make_hass(str(tmp_path))
    sim = await QuidoSim().start()
    try:
        opts = {"inputs": {"2": {"profile": "gestures"}, "3": {"profile": "gestures"}}}
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 0), opts)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        rt.prepare_unload()
        assert all(e.state == "unarmed" for e in rt._engines.values()) and len(rt._engines) == 2
        await sim.notify_single(2, True)
        await sim.notify_single(3, True)
        await asyncio.sleep(0.05)
        assert rt._engines[2].state == "unarmed" and rt._engines[3].state == "unarmed"
    finally:
        await hass.async_stop(force=True)
        await sim.stop()
