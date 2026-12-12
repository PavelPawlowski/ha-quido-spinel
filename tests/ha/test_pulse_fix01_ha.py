"""Fix01 real-HA/loopback reproductions of the independent QA findings (simulated device only)."""

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.ha.test_entities import FP, child, eid
from tests.ha.test_repairs_diag import issues_of


async def _press(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    await hass.async_block_till_done()
    return entry


async def test_disabled_then_enabled_forgets_the_ram_only_pulse_and_nothing_is_replayed(hass, sim):
    entry = await _press(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    iid = f"pulse_guard_2_{entry.entry_id}"
    assert iid not in issues_of(hass, entry)  # normal success right after the press
    reg, dev = dr.async_get(hass), child(hass, entry, "output", 2)
    writes = list(sim.writes)
    reg.async_update_child_device(dev.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    reg.async_update_child_device(dev.id, disabled_by=None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert 2 not in ctrl._watchdogs
    assert ctrl.view(2).guard_state == "none" and iid not in issues_of(hass, entry)
    assert sim.writes == writes  # no replay, no OFF





@pytest.mark.parametrize("ack", [3, 4, 5, 255])
async def test_0x33_error_acks_never_release_a_guard_over_loopback(hass, sim, ack):
    entry = await _press(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    sim.state.outputs[1] = False
    original = sim._execute

    def error_response(inst, data):
        return (ack, b"") if inst == 0x33 else original(inst, data)

    sim._execute = error_response
    sent = ctrl._pulses[2].sent_at
    ctrl._clock = lambda: sent + 3
    await ctrl.verify_guards()
    assert ctrl.view(2).guard_state != "none"


@pytest.mark.parametrize("ack", [3, 4, 5, 255])
async def test_0x33_error_acks_block_the_preflight_over_loopback(hass, sim, ack):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    original = sim._execute

    def error_response(inst, data):
        return (ack, b"") if inst == 0x33 else original(inst, data)

    sim._execute = error_response
    before = len(sim.writes)
    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    assert len(sim.writes) == before and entry.runtime_data.runtime.controller.view(2).guard_state == "none"
