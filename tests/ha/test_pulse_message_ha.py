"""Pulse rejection messages through the real in-process Home Assistant service layer (loopback simulator only):
a normal active pulse is rejected with a short wait message (no Repairs reference, no Repair issue); an uncertain guard
is rejected with the message that points to Repairs and the Repair exists. Both: exactly one 0x23, no queue, no retry."""

import json
from pathlib import Path

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.quido_spinel.controller import SEND_GUARD
from custom_components.quido_spinel.protocol.tcp import RequestTimeout
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import FP, eid
from tests.ha.test_repairs_diag import _press_with_manual_time, issues_of

TR = Path(__file__).parents[2] / "custom_components" / "quido_spinel" / "translations"
EN = json.loads((TR / "en.json").read_text(encoding="utf-8"))["exceptions"]
CS = json.loads((TR / "cs.json").read_text(encoding="utf-8"))["exceptions"]


async def _press(hass):
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)


def _pulses(sim):
    return [w for w in sim.writes if w[0] == 0x23]


async def test_second_press_during_a_normal_active_pulse_gets_the_wait_message_and_no_repair(hass, sim):
    entry, _ms = await _press_with_manual_time(hass, sim)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "in_flight"
    with pytest.raises(HomeAssistantError) as err:
        await _press(hass)
    assert err.value.translation_key == "pulse_in_progress"
    assert "Repairs" not in EN["pulse_in_progress"]["message"] and "Oprav" not in CS["pulse_in_progress"]["message"]
    assert "Repairs" not in str(err.value) and "Oprav" not in str(err.value)  # the message the UI really shows
    assert len(_pulses(sim)) == 1 and not [w for w in sim.writes if w[0] == 0x20]
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "in_flight"


async def test_press_after_an_uncertain_outcome_points_to_repairs_and_the_repair_exists(hass, sim):
    entry, ms = await _press_with_manual_time(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    sim.state.outputs[1] = True  # the end can never be proven
    await ms.advance(hass, ctrl, 0.7)
    await ms.advance(hass, ctrl, 60)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "uncertain"
    with pytest.raises(HomeAssistantError) as err:
        await _press(hass)
    assert err.value.translation_key == "pulse_guard"
    assert "Repairs" in EN["pulse_guard"]["message"] and "Oprav" in CS["pulse_guard"]["message"]
    assert "Repairs" in str(err.value)
    assert len(_pulses(sim)) == 1
    assert f"pulse_guard_2_{entry.entry_id}" in issues_of(hass, entry)


async def test_press_after_a_lost_ack_is_the_uncertain_message_not_the_wait_message(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    ctrl = entry.runtime_data.runtime.controller

    async def silent(ch, ticks):
        SEND_GUARD.get().mark_written()
        raise RequestTimeout("silent")

    ctrl.link.start_pulse = silent
    with pytest.raises(HomeAssistantError) as first:
        await _press(hass)
    assert first.value.translation_key == "pulse_unknown"
    with pytest.raises(HomeAssistantError) as second:
        await _press(hass)
    assert second.value.translation_key == "pulse_guard"
    assert f"pulse_guard_2_{entry.entry_id}" in issues_of(hass, entry)
    assert not _pulses(sim)  # the silent link never reached the wire; nothing was sent twice either
