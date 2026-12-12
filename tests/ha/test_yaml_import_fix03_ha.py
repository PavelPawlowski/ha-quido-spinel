"""FIX03: a stale bootstrap readback must never become a baseline or trigger a relay write (real HA + loopback simulator).

The hook parks the REAL bootstrap loop after the real baseline save of channel 1 (``BarrierAfterBaseline`` wraps ``ctrl._baseline``);
every test asserts that the hook really fired (non-vacuous) and counts the real 0x20 frames the simulator received before/after a reload.
Limits: the window is widened by the barrier; the services are not used where the entity is ``unavailable`` in the window (the controller
API that the service handler calls is used instead), the device-side variant needs no HA command at all.
"""

import asyncio

from tests.ha.harness import wait_for
from tests.ha.conftest import make_state
from tests.ha.test_entities import eid, load
from tests.ha.test_yaml_import_fix02_ha import OUTS, PausedRead, _break_options, relay_writes
from tests.ha.test_yaml_import_scenarios_ha import confirm, doc, open_import, out
from tests.tcp_simulator import QuidoSim
from custom_components.quido_spinel.protocol.tcp import ConnectionLost


class BarrierAfterBaseline:
    def __init__(self, ctrl, channel):
        self.orig, self.channel = ctrl._baseline, channel
        self.parked, self.release, self.calls = asyncio.Event(), asyncio.Event(), []
        ctrl._baseline = self

    async def __call__(self, ch, state, *a, **k):
        res = await self.orig(ch, state, *a, **k)
        self.calls.append((ch, state, a, res))
        if ch == self.channel and not self.parked.is_set():
            self.parked.set()
            await self.release.wait()
        return res


async def _tombstone(storage, channels):
    def tomb(doc_):
        for ch in channels:
            doc_.outputs[ch].desired = None
            doc_.outputs[ch].generation += 1

    await storage.save(tomb)


async def _park_bootstrap(hass, sim, entry, channels=(1,)):
    rt = entry.runtime_data.runtime
    ctrl, storage = rt.controller, entry.runtime_data.storage
    await _tombstone(storage, channels)
    barrier = BarrierAfterBaseline(ctrl, channels[0])
    sim.writes.clear()
    rt._trigger_rebootstrap()
    await asyncio.wait_for(barrier.parked.wait(), 10)  # non-vacuous: the real bootstrap loop is parked with its stale snapshot
    assert barrier.calls and barrier.calls[0][0] == channels[0]
    assert ctrl.link.online and ctrl.link.identity_ok
    return rt, ctrl, storage, barrier


async def _failing_import(hass, entry, ctrl, monkeypatch, channels=(2,), read_fails=True):
    r = await open_import(hass, entry, doc(outputs=[out(c, "button") for c in channels]))
    if read_fails:

        async def no_read():
            raise ConnectionLost("injected read failure")

        monkeypatch.setattr(ctrl.link, "read_outputs", no_read)
    _break_options(monkeypatch, hass)
    res = await confirm(hass, r)
    monkeypatch.undo()
    assert res["reason"] == "import_failed"  # non-vacuous: the import really ran its tombstone + rollback inside the window
    return res


async def _release_and_settle(hass, barrier):
    barrier.release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.3)


async def _reload_writes(hass, sim, entry):
    sim.writes.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return len(relay_writes(sim))


async def test_4a_command_then_import_tombstone_during_bootstrap_keeps_the_users_on(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    await ctrl.command(2, True)  # controller API (the entity is unavailable in this window)
    assert sim.state.outputs[1] is True and len(relay_writes(sim)) == 1
    await _failing_import(hass, entry, ctrl, monkeypatch)
    assert storage.doc.outputs[2].desired is None
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[2].desired is not False  # the stale OFF never becomes the baseline
    assert len(relay_writes(sim)) == 1  # only the user's command
    assert await _reload_writes(hass, sim, entry) == 0 and sim.state.outputs[1] is True
    assert entry.runtime_data.storage.doc.outputs[2].desired is True  # the reload re-baselined from a REAL read


async def test_4b_device_side_change_then_import_tombstone_during_bootstrap(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    sim.state.outputs[1] = True  # changed at the device itself, no HA command
    await _failing_import(hass, entry, ctrl, monkeypatch)
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[2].desired is not False
    assert relay_writes(sim) == []
    assert await _reload_writes(hass, sim, entry) == 0 and sim.state.outputs[1] is True
    assert entry.runtime_data.storage.doc.outputs[2].desired is True


async def test_other_channel_command_and_a_channel_outside_the_import_are_not_held_back(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    await ctrl.command(3, True)  # unrelated channel, while the bootstrap is parked
    sim.state.outputs[1] = True
    await _failing_import(hass, entry, ctrl, monkeypatch)
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[3].desired is True and sim.state.outputs[2] is True
    assert len(relay_writes(sim)) == 1  # channel 3 only
    assert await _reload_writes(hass, sim, entry) == 0 and sim.state.outputs[:3] == [False, True, True]


async def test_a_successful_fresh_baseline_by_the_import_beats_the_stale_bootstrap_snapshot(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    sim.state.outputs[1] = True
    await _failing_import(hass, entry, ctrl, monkeypatch, read_fails=False)  # the rollback read works: baseline ON
    assert storage.doc.outputs[2].desired is True
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[2].desired is True  # NOT forced back to the stale OFF
    assert relay_writes(sim) == [] and sim.state.outputs[1] is True  # no enforce from stale information either
    assert await _reload_writes(hass, sim, entry) == 0


async def test_authority_transition_tombstone_in_the_window(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    sim.state.outputs[1] = True
    r = await open_import(hass, entry, doc(outputs=[out(2, "switch", authority="device")]))
    _break_options(monkeypatch, hass)
    res = await confirm(hass, r)
    monkeypatch.undo()
    assert res["reason"] == "import_failed"  # non-vacuous: authority tombstone + rollback ran in the window
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[2].authority == "ha" and storage.doc.outputs[2].desired is not False
    assert relay_writes(sim) == []
    assert await _reload_writes(hass, sim, entry) == 0 and sim.state.outputs[1] is True


async def test_identical_target_and_no_change_still_restores_normally(hass, sim):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[1].desired is False and relay_writes(sim) == []  # tombstone of ch1 baselined from the (current) read
    assert barrier.calls[0][3] == "done"


async def test_a_repeated_bootstrap_resolves_the_pending_channel_from_a_real_read(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    sim.state.outputs[1] = True
    await _failing_import(hass, entry, ctrl, monkeypatch)
    await _release_and_settle(hass, barrier)
    assert 2 in ctrl._needs_bootstrap and storage.doc.outputs[2].desired is None  # pending, fail-closed
    rt._trigger_rebootstrap()
    await wait_for(lambda: 2 not in ctrl._needs_bootstrap and storage.doc.outputs[2].desired is not None, 10)
    assert storage.doc.outputs[2].desired is True and relay_writes(sim) == []


async def test_cancelling_the_import_inside_the_window_leaves_no_stale_baseline(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    sim.state.outputs[1] = True
    r = await open_import(hass, entry, doc(outputs=[out(2, "button")]))
    gate = PausedRead(ctrl)
    gate.arm()
    _break_options(monkeypatch, hass)
    task = asyncio.create_task(confirm(hass, r))
    await asyncio.wait_for(gate.paused.wait(), 5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    monkeypatch.undo()
    await _release_and_settle(hass, barrier)
    assert storage.doc.outputs[2].desired is not False and relay_writes(sim) == []
    assert await _reload_writes(hass, sim, entry) == 0 and sim.state.outputs[1] is True


async def test_a_real_disconnect_in_the_window_sends_nothing_and_recovers(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    sim.state.outputs[1] = True
    await _failing_import(hass, entry, ctrl, monkeypatch)
    sw = eid(hass, "switch", "output", 1, "control")
    await sim.drop_connection()
    await wait_for(lambda: hass.states.get(sw).state == "unavailable", 5)
    assert not ctrl.link.online  # the disconnect really happened
    await _release_and_settle(hass, barrier)
    await wait_for(lambda: ctrl.link.online and ctrl.link.identity_ok, 20)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert relay_writes(sim) == [] and storage.doc.outputs[2].desired is not False
    assert await _reload_writes(hass, sim, entry) == 0 and sim.state.outputs[1] is True


async def test_scale_100_outputs_device_side_change_and_import_in_the_window(hass, monkeypatch):
    n = 100
    big = await QuidoSim(make_state(n_in=8, n_out=n)).start()
    try:
        entry = await load(hass, big, {"outputs": {str(i): {"type": "switch"} for i in range(1, n + 1)}}, counts=(8, n, 0))
        rt, ctrl, storage, barrier = await _park_bootstrap(hass, big, entry)
        big.state.outputs[76] = True  # channel 77
        await _failing_import(hass, entry, ctrl, monkeypatch, channels=(77,))
        await _release_and_settle(hass, barrier)
        assert storage.doc.outputs[77].desired is not False
        assert relay_writes(big) == []
        assert await _reload_writes(hass, big, entry) == 0 and big.state.outputs[76] is True
        assert all(entry.runtime_data.storage.doc.outputs[c].desired is (c == 77) for c in range(1, n + 1))
    finally:
        await big.stop()
