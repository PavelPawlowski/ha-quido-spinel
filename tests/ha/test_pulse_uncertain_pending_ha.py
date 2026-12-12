"""Uncertainty is established synchronously and RAM-only (0.1.3): even with a Store that fails on every write, a no-ACK pulse is
immediately an unknown outcome - a concurrent press says `pulse_guard` (see Repairs), the Repair is coherent and the Store is
never touched by the pulse. Real in-process HA service + fake handoff (a method replacement, no TCP packet)."""

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.quido_spinel.controller import SEND_GUARD
from custom_components.quido_spinel.protocol.tcp import RequestTimeout
from tests.ha.test_entities import eid, load
from tests.ha.test_repairs_diag import issues_of


async def test_no_ack_with_a_failing_store_is_not_a_normal_wait_and_never_touches_the_store(hass, sim):
    entry = await load(hass, sim, {"outputs": {"2": {"type": "button"}}})
    ctrl = entry.runtime_data.runtime.controller
    store = entry.runtime_data.storage
    entity_id = eid(hass, "button", "output", 2, "control")

    async def press():
        return await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)

    starts = []

    async def silent(ch, ticks):
        SEND_GUARD.get().mark_written()
        starts.append((ch, ticks))
        raise RequestTimeout("no ACK")

    ctrl.link.start_pulse = silent
    orig, calls = store._backend.async_save, {"n": 0}

    async def failing(*args, **kwargs):
        calls["n"] += 1
        raise OSError("forced failure")

    store._backend.async_save = failing
    try:
        with pytest.raises(HomeAssistantError) as first:
            await press()
        assert first.value.translation_key == "pulse_unknown"
        with pytest.raises(HomeAssistantError) as second:
            await press()
        assert second.value.translation_key == "pulse_guard"
        assert f"pulse_guard_2_{entry.entry_id}" in issues_of(hass, entry)
        assert starts == [(2, 1)] and calls["n"] == 0
    finally:
        store._backend.async_save = orig
