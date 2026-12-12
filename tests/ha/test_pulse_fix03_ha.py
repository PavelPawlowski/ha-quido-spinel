"""Fix03 (QA F4): concurrent presses of the same pulse output. Deterministic: a barrier inside the preflight readback holds
the first press until the other presses had every chance to arrive (loop turns, no wall-clock sleeps)."""

import asyncio

import pytest
from homeassistant.exceptions import HomeAssistantError

from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import FP, eid
from tests.ha.test_repairs_diag import issues_of


async def _entry(hass, sim, outputs=("2",)):
    opts = {"outputs": {o: {"type": "button"} for o in outputs}}
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), opts)
    assert await setup_entry(hass, entry)
    return entry


def _arm_barrier(ctrl, expected, turns=600):
    """Barrier inside the preflight (the 0x33 status read): every press that reaches it waits until `expected` presses are
    there too, or `turns` loop turns passed (when the others were rejected earlier). Records every preflight entry."""
    state = {"entries": 0, "armed": True}
    orig = ctrl.link.read_pulse

    async def read_pulse(channel):
        if state["armed"]:
            state["entries"] += 1
            for _ in range(turns):
                if state["entries"] >= expected:
                    break
                await asyncio.sleep(0)
        return await orig(channel)

    ctrl.link.read_pulse = read_pulse
    return state


def _presses(hass, sim, n, ch=2):
    return asyncio.gather(
        *(hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", ch, "control")}, blocking=True) for _ in range(n)),
        return_exceptions=True,
    )


@pytest.mark.parametrize("n", [2, 5, 20])
async def test_concurrent_presses_of_one_output_send_exactly_one_pulse(hass, sim, n):
    entry = await _entry(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    barrier = _arm_barrier(ctrl, n)
    results = await _presses(hass, sim, n)
    barrier["armed"] = False
    await hass.async_block_till_done()
    pulses = [w for w in sim.writes if w[0] == 0x23]
    assert len(pulses) == 1, f"{len(pulses)} x 0x23 for {n} concurrent presses (preflight entries={barrier['entries']})"
    assert not [w for w in sim.writes if w[0] == 0x20]
    assert sum(r is None for r in results) == 1 and all(isinstance(r, HomeAssistantError) for r in results if r is not None)
    assert ctrl.view(2).guard_state == "in_flight"
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)  # no false Repair in a normal success
    assert ctrl._pulses[2].phase != "sending"


async def test_concurrent_presses_of_different_outputs_are_independent(hass, sim):
    entry = await _entry(hass, sim, outputs=("2", "3"))
    ctrl = entry.runtime_data.runtime.controller
    _arm_barrier(ctrl, 2)
    res = await asyncio.gather(
        *(hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", ch, "control")}, blocking=True) for ch in (2, 3)),
        return_exceptions=True,
    )
    assert res == [None, None]
    assert sorted(w[1][1] & 0x7F for w in sim.writes if w[0] == 0x23) == [2, 3]
