"""0.1.3 owner-approved RAM-only pulse state, real in-process Home Assistant core + real HA Store + loopback simulator.

Counts the ACTUAL ``Store.async_save`` calls (the real HA Store write path) and the actual 0x23/0x20 frames on the simulator."""

import copy
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.ha.test_entities import FP, eid
from tests.ha.test_repairs_diag import _ManualSleep, issues_of, run_fix

LEGACY_GUARD = {"2": {"channel": 2, "mode_epoch": 1, "state": "in_flight", "max_duration_s": 0.25, "sent_wall": 1700000000.0}}


class SaveCounter:
    """Wraps the real ``Store.async_save`` (and delayed save) so every write of every Store is counted, then delegates."""

    def __init__(self):
        self.all_calls: list[str] = []  # every Store of the HA instance (e.g. HA's own issue registry persists issue state)
        self._orig_save = Store.async_save
        self._orig_delay = Store.async_delay_save

    @property
    def calls(self) -> list[str]:
        """Writes of this integration's own Store documents (key ``quido_spinel.<entry_id>``)."""
        return [k for k in self.all_calls if k.startswith(f"{DOMAIN}.")]

    def __enter__(self):
        counter = self

        async def save(store, data):
            counter.all_calls.append(store.key)
            return await counter._orig_save(store, data)

        def delay(store, data_func, delay=0):
            counter.all_calls.append(store.key)
            return counter._orig_delay(store, data_func, delay)

        self._patches = [patch.object(Store, "async_save", save), patch.object(Store, "async_delay_save", delay)]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()


async def _setup(hass, sim, outputs=None, store_data=None):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": outputs or {"2": {"type": "button"}}})
    if store_data is not None:
        await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_save(store_data)
    assert await setup_entry(hass, entry)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _press(hass, ch=2):
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", ch, "control")}, blocking=True)
    await hass.async_block_till_done()


def _frames(sim, inst):
    return [w for w in sim.writes if w[0] == inst]


async def _manual(hass, entry):
    ctrl = entry.runtime_data.runtime.controller
    ms = _ManualSleep()
    ctrl._sleep, ctrl._clock = ms.sleep, ms.clock
    return ctrl, ms


# ----------------------------------------------------------------------------------- actual Store save counts
async def test_a_complete_pulse_cycle_causes_zero_real_ha_store_saves(hass, sim):
    entry = await _setup(hass, sim)
    ctrl, ms = await _manual(hass, entry)
    with SaveCounter() as counter:
        await _press(hass)
        sim.state.outputs[1] = False
        sim.state.pulse_remaining[2] = 0
        await ms.advance(hass, ctrl, 0.7)
        assert ctrl.view(2).guard_state == "none"
        await _press(hass)  # a second pulse, set and completed again
        sim.state.outputs[1] = False
        sim.state.pulse_remaining[2] = 0
        await ms.advance(hass, ctrl, 0.7)
    assert counter.calls == []
    assert len(_frames(sim, 0x23)) == 2 and not _frames(sim, 0x20)


async def test_uncertainty_repair_confirm_and_restart_overwrite_cause_zero_real_ha_store_saves(hass, sim):
    entry = await _setup(hass, sim, {"2": {"type": "button", "pulse_mode": "restart"}})
    ctrl, ms = await _manual(hass, entry)
    with SaveCounter() as counter:
        await _press(hass)
        await _press(hass)  # restart: overwrites the running pulse
        sim.state.outputs[1] = True
        await ms.advance(hass, ctrl, 15)  # never proven -> uncertain after the bounded grace
        assert ctrl.view(2).guard_state == "uncertain"
        iid = f"pulse_guard_2_{entry.entry_id}"
        assert iid in issues_of(hass, entry)
        sim.state.outputs[1] = False
        r = await run_fix(hass, iid, entry)
        assert r["type"].value == "create_entry"
    assert counter.calls == []
    assert ctrl.view(2).guard_state == "none"


async def test_a_failing_real_store_neither_blocks_nor_is_even_called_by_a_pulse(hass, sim):
    entry = await _setup(hass, sim)
    with patch.object(Store, "async_save", side_effect=OSError("disk full")) as save:
        await _press(hass)
    assert save.call_count == 0 and len(_frames(sim, 0x23)) == 1


# ----------------------------------------------------------------------------------- legacy upgrade, real Store
@pytest.mark.parametrize("state", ["in_flight", "uncertain"])
async def test_legacy_persisted_guard_is_neither_current_nor_a_repair_nor_destroyed(hass, sim, state):
    guards = copy.deepcopy(LEGACY_GUARD)
    guards["2"]["state"] = state
    store_data = {"schema_version": 1, "fingerprint": FP, "outputs": {}, "guards": guards, "meters": {}, "transitions": {}, "names": {}}
    entry = await _setup(hass, sim, store_data=store_data)
    ctrl = entry.runtime_data.runtime.controller
    assert ctrl.view(2).guard_state == "none"  # stale history never shows as current
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)
    assert not _frames(sim, 0x23) and not _frames(sim, 0x20)  # nothing replayed at startup
    assert entry.runtime_data.storage.problem is None
    await _press(hass)  # an explicit press is derived from the hardware (OFF, no timer) and works
    assert len(_frames(sim, 0x23)) == 1
    # an unrelated Store write (a persistent output target) keeps the old payload verbatim for a later downgrade
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid(hass, "switch", "output", 1, "control")}, blocking=True)
    await hass.async_block_till_done()
    raw = await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_load()
    assert raw["guards"] == guards
    assert raw["outputs"]["1"]["desired"] is True


async def test_legacy_store_with_a_malformed_guards_table_still_loads_and_other_data_survives(hass, sim):
    store_data = {"schema_version": 1, "fingerprint": FP, "outputs": {}, "guards": ["junk", 5], "meters": {}, "transitions": {}, "names": {}}
    entry = await _setup(hass, sim, store_data=store_data)
    assert entry.runtime_data.storage.problem is None
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid(hass, "switch", "output", 1, "control")}, blocking=True)
    await hass.async_block_till_done()
    assert (await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_load())["guards"] == ["junk", 5]


# ----------------------------------------------------------------------------------- wait / restart services
async def test_default_wait_mode_refuses_a_second_press_with_the_wait_message(hass, sim):
    entry = await _setup(hass, sim)
    await _press(hass)
    with pytest.raises(HomeAssistantError) as err:
        await _press(hass)
    assert err.value.translation_key == "pulse_in_progress" and len(_frames(sim, 0x23)) == 1


async def test_restart_mode_overwrites_through_the_service_even_with_the_output_on_and_never_writes_off(hass, sim):
    entry = await _setup(hass, sim, {"2": {"type": "button", "pulse_mode": "restart", "pulse_s": 3.0}})
    await _press(hass)
    assert sim.state.outputs[1] is True
    await _press(hass)
    assert [w[1][0] for w in _frames(sim, 0x23)] == [6, 6]  # two explicit presses, two frames, 3 s each
    assert not _frames(sim, 0x20)


async def test_a_press_on_an_unavailable_entity_sends_nothing_and_nothing_is_queued_for_the_reconnect(hass, sim):
    # Home Assistant skips unavailable entities silently (no exception) - the integration is not even reached.
    entry = await _setup(hass, sim, {"2": {"type": "button", "pulse_mode": "restart"}})
    btn = eid(hass, "button", "output", 2, "control")
    await sim.drop_connection()
    await wait_for(lambda: hass.states.get(btn).state == "unavailable")
    from custom_components.quido_spinel.controller import CommandRejected

    with pytest.raises(CommandRejected) as rej:
        await entry.runtime_data.runtime.controller.pulse(2)  # the controller itself refuses (offline)
    assert rej.value.reason in ("offline", "identity")
    await hass.services.async_call("button", "press", {"entity_id": btn}, blocking=True)  # skipped by HA, no error
    await wait_for(lambda: hass.states.get(btn).state != "unavailable", timeout=20)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not _frames(sim, 0x23) and not _frames(sim, 0x20)  # nothing was queued and replayed on reconnect


async def test_a_reconnect_during_an_active_pulse_replays_nothing_and_verification_resumes_from_the_hardware(hass, sim):
    entry = await _setup(hass, sim)
    ctrl, ms = await _manual(hass, entry)
    btn = eid(hass, "button", "output", 2, "control")
    await _press(hass)
    await sim.drop_connection()
    await wait_for(lambda: hass.states.get(btn).state == "unavailable")
    await wait_for(lambda: hass.states.get(btn).state != "unavailable", timeout=20)
    sim.state.outputs[1] = False
    sim.state.pulse_remaining[2] = 0
    await ms.advance(hass, ctrl, 0.7)
    assert ctrl.view(2).guard_state == "none"
    assert len(_frames(sim, 0x23)) == 1 and not _frames(sim, 0x20)
