"""FIX02: no stale baseline over a newer target, truthful reports of unfinished baselines / missing registry / unverified Store, real HA + simulator."""

import asyncio
import json
from pathlib import Path

from homeassistant.helpers import device_registry as dr
from homeassistant.util.file import WriteError

from custom_components.quido_spinel.protocol.tcp import ConnectionLost
from tests.ha.test_entities import child, eid, load
from tests.ha.test_yaml_import_scenarios_ha import confirm, doc, inp, open_import, out

OUTS = {"outputs": {"1": {"type": "switch"}, "2": {"type": "switch"}, "3": {"type": "switch"}}}


def relay_writes(sim):
    return [w for w in sim.writes if w[0] == 0x20]


def _break_options(monkeypatch, hass):
    def broken(*a, **k):
        raise RuntimeError("options failed")

    monkeypatch.setattr(hass.config_entries, "async_update_entry", broken)


class PausedRead:
    """Holds the FIRST ``read_outputs`` after ``arm()`` (the rollback read) on a barrier, returning the stale snapshot it took."""

    def __init__(self, ctrl):
        self.ctrl, self.original = ctrl, ctrl.link.read_outputs
        self.armed = self.fired = False
        self.paused, self.release = asyncio.Event(), asyncio.Event()
        ctrl.link.read_outputs = self._read

    async def _read(self):
        values = await self.original()
        if self.armed and not self.fired:
            self.fired = True
            self.paused.set()
            await self.release.wait()
        return values

    def arm(self):
        self.armed = True


async def _race(hass, sim, monkeypatch, command_channel, domain_service="turn_on", import_channels=(1, 2)):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    storage = entry.runtime_data.storage
    r = await open_import(hass, entry, doc(outputs=[out(c, "button") for c in import_channels]))
    gate = PausedRead(ctrl)
    gate.arm()
    _break_options(monkeypatch, hass)
    sim.writes.clear()
    task = asyncio.create_task(confirm(hass, r))
    await asyncio.wait_for(gate.paused.wait(), 5)  # the rollback has tombstoned and is reading the (OFF) hardware
    await hass.services.async_call("switch", domain_service, {"entity_id": eid(hass, "switch", "output", command_channel, "control")}, blocking=True)
    gate.release.set()
    result = await task
    monkeypatch.undo()
    return entry, ctrl, storage, result


async def test_concurrent_service_on_the_same_channel_is_not_overwritten_by_the_rollback_baseline(hass, sim, monkeypatch):
    entry, ctrl, storage, result = await _race(hass, sim, monkeypatch, 1)
    assert result["reason"] == "import_failed"
    assert sim.state.outputs[0] is True and len(relay_writes(sim)) == 1  # exactly the user's command
    assert storage.doc.outputs[1].desired is True  # the NEWER target stands, not the stale OFF snapshot
    sim.writes.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert relay_writes(sim) == [] and sim.state.outputs[0] is True  # no stale OFF after the reload


async def test_concurrent_service_on_another_imported_channel_keeps_its_target_and_the_other_channel_is_baselined(hass, sim, monkeypatch):
    entry, ctrl, storage, result = await _race(hass, sim, monkeypatch, 2)
    assert result["reason"] == "import_failed"
    assert storage.doc.outputs[2].desired is True and sim.state.outputs[1] is True
    assert storage.doc.outputs[1].desired is False  # channel 1 independent: baselined from the read, unaffected by channel 2
    sim.writes.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert relay_writes(sim) == [] and sim.state.outputs[:2] == [False, True]


async def test_a_command_on_a_channel_outside_the_import_is_never_blocked_or_touched(hass, sim, monkeypatch):
    entry, ctrl, storage, result = await _race(hass, sim, monkeypatch, 3)
    assert result["reason"] == "import_failed"
    assert storage.doc.outputs[3].desired is True and sim.state.outputs[2] is True
    assert storage.doc.outputs[1].desired is False and storage.doc.outputs[2].desired is False
    assert len(relay_writes(sim)) == 1


async def test_a_turn_off_during_the_rollback_read_is_not_overwritten_either(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    await ctrl.command(1, True)  # hardware ON, target ON; the rollback re-baselines from the (ON) read
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    gate = PausedRead(ctrl)
    gate.arm()
    _break_options(monkeypatch, hass)
    sim.writes.clear()
    task = asyncio.create_task(confirm(hass, r))
    await asyncio.wait_for(gate.paused.wait(), 5)
    await hass.services.async_call("switch", "turn_off", {"entity_id": eid(hass, "switch", "output", 1, "control")}, blocking=True)
    gate.release.set()
    result = await task
    monkeypatch.undo()
    assert result["reason"] == "import_failed" and sim.state.outputs[0] is False
    assert entry.runtime_data.storage.doc.outputs[1].desired is False  # not the stale ON
    sim.writes.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert relay_writes(sim) == [] and sim.state.outputs[0] is False


async def test_cancelling_the_import_during_the_rollback_read_leaves_no_stale_target_and_sends_nothing(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    storage = entry.runtime_data.storage
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    gate = PausedRead(ctrl)
    gate.arm()
    _break_options(monkeypatch, hass)
    sim.writes.clear()
    task = asyncio.create_task(confirm(hass, r))
    await asyncio.wait_for(gate.paused.wait(), 5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    monkeypatch.undo()
    assert storage.doc.transitions == {} and storage.doc.outputs[1].desired is None  # tombstone, never an invented value
    assert sim.writes == []
    await ctrl.command(1, True)  # still operable
    assert sim.state.outputs[0] is True and storage.doc.outputs[1].desired is True
    sim.writes.clear()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert relay_writes(sim) == [] and sim.state.outputs[0] is True


async def test_a_disconnect_during_the_rollback_read_is_reported_per_channel_and_sends_nothing(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    await ctrl.command(1, True)
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))

    async def lost():
        raise ConnectionLost("injected disconnect")

    monkeypatch.setattr(ctrl.link, "read_outputs", lost)
    _break_options(monkeypatch, hass)
    sim.writes.clear()
    result = await confirm(hass, r)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["transitions"] == "-" and p["baselines"] == "1, 2"
    assert sim.writes == [] and sim.state.outputs[0] is True
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert relay_writes(sim) == [] and sim.state.outputs[0] is True  # the reload re-baselines from a real read


async def test_a_failing_third_store_save_names_the_channel_whose_baseline_is_missing(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    storage = entry.runtime_data.storage
    await ctrl.command(1, True)
    original = storage._backend.async_save
    n = 0

    async def fail_third(data):
        nonlocal n
        n += 1
        if n == 3:
            raise OSError("third save failed")
        await original(data)

    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    sim.writes.clear()
    monkeypatch.setattr(storage._backend, "async_save", fail_third)
    _break_options(monkeypatch, hass)
    result = await confirm(hass, r)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert n >= 3 and p["transitions"] == "-" and p["baselines"] == "1"  # exactly the channel whose save failed
    assert 1 in ctrl._store_blocked and sim.writes == [] and sim.state.outputs[0] is True


# ------------------------------------------------------------------ registry unavailable while reporting


async def test_missing_registry_while_reporting_lists_every_relevant_channel_as_unknown(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    reg = dr.async_get(hass)
    original = reg.async_update_child_device
    n = 0
    real_get = dr.async_get

    def fail_and_lose_registry(*args, **kwargs):
        nonlocal n
        n += 1
        if n == 1:
            return original(*args, **kwargs)
        monkeypatch.setattr(dr, "async_get", lambda h: (_ for _ in ()).throw(RuntimeError("registry unavailable")))
        raise RuntimeError("failed")

    r = await open_import(hass, entry, doc([inp(1, name="Changed"), inp(2, name="Second")]))
    monkeypatch.setattr(reg, "async_update_child_device", fail_and_lose_registry)
    result = await confirm(hass, r)  # must not raise
    monkeypatch.setattr(dr, "async_get", real_get)
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["stage"] == "registry"
    assert set(p["registry_unknown"].split(", ")) == {"input 1", "input 2"} and p["registry"] != "0"
    assert child(hass, entry, "input", 1).name_by_user == "Changed"  # the first change really stayed; the report cannot say so, but marks it unknown


async def test_missing_registry_after_a_failing_options_save_is_unknown_not_zero(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    real_get = dr.async_get
    r = await open_import(hass, entry, doc([inp(1, "gestures", name="A"), inp(2, name="B")]))

    def options_break(*a, **k):
        monkeypatch.setattr(dr, "async_get", lambda h: (_ for _ in ()).throw(RuntimeError("registry unavailable")))
        raise RuntimeError("options failed")

    monkeypatch.setattr(hass.config_entries, "async_update_entry", options_break)
    result = await confirm(hass, r)
    monkeypatch.setattr(dr, "async_get", real_get)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["stage"] == "options"
    assert set(p["registry_unknown"].split(", ")) == {"input 1", "input 2"} and p["registry"] != "0"


# ------------------------------------------------------------------ HA Store swallowing WriteError


async def test_a_swallowed_store_write_error_that_leaves_channels_suspended_is_not_reported_as_plain_success(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    storage = entry.runtime_data.storage
    ctrl = entry.runtime_data.runtime.controller
    await ctrl.command(1, True)
    backend = storage._backend
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))

    async def fail_write(data):
        raise WriteError("injected actual HA write error")  # HA logs it and does NOT raise

    monkeypatch.setattr(backend, "_async_write_data", fail_write)
    sim.writes.clear()
    result = await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    p = result["description_placeholders"]
    assert result["reason"] == "import_done_unverified" and p["unverified"] == "1, 2"
    assert entry.options["outputs"]["1"]["type"] == "button"  # options really saved; the integration did restart
    assert entry.runtime_data.runtime.controller.view(1).suspended and sim.writes == []


async def test_a_normal_import_with_output_changes_is_not_flagged_unverified(hass, sim):
    entry = await load(hass, sim, OUTS)
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "light")]))
    result = await confirm(hass, r)
    assert result["reason"] == "import_done"


async def test_scaled_rollback_with_many_concurrent_commands_keeps_exactly_the_new_targets(hass, monkeypatch):
    from tests.ha.conftest import make_state
    from tests.tcp_simulator import QuidoSim

    n = 32
    sim32 = await QuidoSim(make_state(n_in=8, n_out=n)).start()
    try:
        entry = await load(hass, sim32, {"outputs": {str(i): {"type": "switch"} for i in range(1, n + 1)}}, counts=(8, n, 0))
        ctrl = entry.runtime_data.runtime.controller
        storage = entry.runtime_data.storage
        r = await open_import(hass, entry, doc(outputs=[out(i, "button") for i in range(1, n + 1)]))
        gate = PausedRead(ctrl)
        gate.arm()
        _break_options(monkeypatch, hass)
        sim32.writes.clear()
        task = asyncio.create_task(confirm(hass, r))
        await asyncio.wait_for(gate.paused.wait(), 5)
        commanded = [1, 7, 16, 25, 32]
        await asyncio.gather(
            *(hass.services.async_call("switch", "turn_on", {"entity_id": eid(hass, "switch", "output", c, "control")}, blocking=True) for c in commanded)
        )
        gate.release.set()
        result = await task
        monkeypatch.undo()
        assert result["reason"] == "import_failed" and result["description_placeholders"]["baselines"] == "-"
        assert {w[1][0] & 0x7F for w in relay_writes(sim32)} == set(commanded) and len(relay_writes(sim32)) == len(commanded)
        for ch in range(1, n + 1):
            rec = storage.doc.outputs[ch]
            assert rec.desired is (True if ch in commanded else False), ch
        sim32.writes.clear()
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert relay_writes(sim32) == []
        assert [i + 1 for i, v in enumerate(sim32.state.outputs) if v] == commanded
    finally:
        await sim32.stop()
