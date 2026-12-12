"""Owner-approved 0.1.3 change: pulse protection lives in RAM only; no pulse path may write the HA Store."""

import pytest

from custom_components.quido_spinel.controller import CommandRejected, PulseOutcomeUnknown
from tests.pulse_env import Env


async def test_successful_pulse_and_its_release_cause_no_store_write():
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "in_flight"
    e.idle(2)
    await e.sched.advance(3.5)  # timing-independent here; exact fast timing is tested separately
    assert e.ctrl.view(2).guard_state == "none"
    assert e.pulse_saves() == 0


async def test_pulse_does_not_depend_on_the_store_backend():
    e = await Env().start()
    e.backend.fail_always = True
    n = len(e.backend.log)
    await e.ctrl.pulse(2)  # a failing store neither blocks the send nor matters
    assert e.link.sets() == [("pulse", 2, 1)]
    assert e.backend.log[n:] == []  # not even a failed save was attempted


async def test_pulse_works_with_an_unusable_store_document():
    e = Env(data={"schema_version": 99})
    await e.start()
    assert e.storage.problem == "too_new"
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1)]


async def test_lost_ack_uncertainty_and_manual_confirm_cause_no_store_write():
    e = await Env().start()
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "uncertain"
    e.link.outputs[1] = False
    await e.ctrl.clear_guard_manual(2)
    assert e.ctrl.view(2).guard_state == "none"
    assert e.pulse_saves() == 0 and e.log_since_start() == []


async def test_startup_with_a_legacy_in_flight_guard_ignores_it_and_writes_nothing():
    legacy = {"schema_version": 1, "fingerprint": "0254-4242",
              "guards": {"2": {"channel": 2, "state": "in_flight", "max_duration_s": 3.0}}}
    e = await Env(data=legacy).start()
    await e.ctrl.reconcile_startup()
    assert e.ctrl.view(2).guard_state == "none"  # stale history is not a current guard
    assert e.pulse_saves() == 0
