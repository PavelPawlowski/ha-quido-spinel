"""Fix01 (independent QA F1) over the real in-process HA service layer + loopback simulator: a reconnect between the two
`wait` preflight reads, or after the last response and before the socket, voids the evidence. Packet level: 0x23 = 0 and
0x20 = 0 on the wire, a translated error, nothing stored; an explicit second press on the new session works."""

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from tests.ha.harness import wait_for
from tests.ha.test_entities import eid
from tests.ha.test_volatile_pulse_ha import SaveCounter, _frames, _press, _setup


def _reconnect_after(ctrl, sim, name):
    """After the real link call ``name`` returned its valid response, the session is replaced (drop + automatic reconnect)."""
    link = ctrl.link
    orig = getattr(link, name)
    state = {"done": False, "before": None}

    async def wrapped(*a, **k):
        res = await orig(*a, **k)
        if not state["done"]:
            state["done"] = True
            state["before"] = link.epoch
            await sim.drop_connection()
            await wait_for(lambda: link.epoch != state["before"] and link.online and link.identity_ok, timeout=30)
        return res

    setattr(link, name, wrapped)
    return state


@pytest.mark.parametrize("hook", ["read_outputs", "read_pulse"])
async def test_reconnect_inside_the_wait_preflight_refuses_the_press_with_zero_packets(hass, sim, hook):
    entry = await _setup(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    state = _reconnect_after(ctrl, sim, hook)
    with SaveCounter() as counter:
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
        assert err.value.translation_key == "pulse_unverified"
        assert state["done"] and not _frames(sim, 0x23) and not _frames(sim, 0x20)
        assert ctrl.view(2).guard_state == "none"
        # the user's explicit second press works on the new session (fresh 0x30 + 0x33), exactly one 0x23
        await wait_for(lambda: ctrl.link.online and ctrl.link.identity_ok)
        await _press(hass)
    assert len(_frames(sim, 0x23)) == 1 and not _frames(sim, 0x20)
    assert counter.calls == []


async def test_reconnect_after_the_last_response_before_the_socket_refuses_with_zero_packets(hass, sim):
    entry = await _setup(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    link = ctrl.link
    orig = link.start_pulse
    state = {"done": False}

    async def wrapped(*a, **k):
        if not state["done"]:
            state["done"] = True
            before = link.epoch
            await sim.drop_connection()
            await wait_for(lambda: link.epoch != before and link.online and link.identity_ok, timeout=30)
        return await orig(*a, **k)  # the real transport evaluates the send precondition right before the socket write

    link.start_pulse = wrapped
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    assert err.value.translation_key in ("pulse_unverified", "pulse_offline")
    assert state["done"] and not _frames(sim, 0x23) and not _frames(sim, 0x20)
    assert ctrl.view(2).guard_state == "none"


async def test_restart_mode_is_not_subject_to_the_preflight_epoch_rule(hass, sim):
    entry = await _setup(hass, sim, {"2": {"type": "button", "pulse_mode": "restart"}})
    await _press(hass)
    await _press(hass)
    assert len(_frames(sim, 0x23)) == 2 and not _frames(sim, 0x20)
