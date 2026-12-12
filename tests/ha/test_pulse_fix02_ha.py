"""Fix02 real-HA issue registry: P21 (no-ACK after handoff + failing store) must show the Repair at once."""

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.quido_spinel.controller import SEND_GUARD
from custom_components.quido_spinel.protocol.tcp import RequestTimeout
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import FP, eid
from tests.ha.test_repairs_diag import issues_of


async def _entry(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    return entry


async def _press(hass, sim):
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    await hass.async_block_till_done()


async def test_p21_no_ack_after_handoff_shows_the_repair_immediately_whatever_the_store_does(hass, sim):
    entry = await _entry(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    starts = []

    async def silent(ch, ticks):
        SEND_GUARD.get().mark_written()  # the bytes were handed to the socket, the ACK never comes
        starts.append((ch, ticks))
        raise RequestTimeout("silent")

    ctrl.link.start_pulse = silent
    store = entry.runtime_data.storage
    orig, calls = store._backend.async_save, {"n": 0}

    async def failing(*a, **k):
        calls["n"] += 1
        raise OSError("disk full")  # 0.1.3: a pulse never even tries to save

    store._backend.async_save = failing
    with pytest.raises(HomeAssistantError):
        await _press(hass, sim)
    # no sleeping, no other event: the Repair is there right after the attempt ended
    assert ctrl.view(2).guard_state == "uncertain"
    assert f"pulse_guard_2_{entry.entry_id}" in issues_of(hass, entry)
    with pytest.raises(HomeAssistantError):
        await _press(hass, sim)  # new pulse stays blocked
    assert starts == [(2, 1)] and not [w for w in sim.writes if w[0] == 0x20]
    assert calls["n"] == 0  # no Store write attempt from any pulse path
    store._backend.async_save = orig


async def test_a_normal_confirmed_pulse_never_shows_a_premature_repair(hass, sim):
    entry = await _entry(hass, sim)
    await _press(hass, sim)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "in_flight"
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)


async def test_unload_and_reload_forget_the_ram_only_pulse_without_any_issue_or_replay(hass, sim):
    entry = await _entry(hass, sim)
    await _press(hass, sim)
    iid = f"pulse_guard_2_{entry.entry_id}"
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert iid not in issues_of(hass, entry)  # nothing published by the cancellation at unload
    pulses = [w for w in sim.writes if w[0] == 0x23]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert iid not in issues_of(hass, entry)  # stale history is not a current guard (0.1.2 would have raised a Repair here)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "none"
    assert [w for w in sim.writes if w[0] == 0x23] == pulses  # nothing replayed