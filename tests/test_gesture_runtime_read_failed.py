"""Gestures follow validated LIVE notifications, not the configuration readback (approved scope item 1).

Loopback simulator only; the sim injects notifications, this is no hardware evidence.
"""

from tests.test_runtime import Rig
from tests.test_runtime_notifications import GEST, state


async def test_valid_live_notifications_still_produce_a_press_when_the_notification_read_failed():
    r = Rig(state=state(notif_enabled=0), inputs=GEST, notification_management="preserve", poll=60)
    r.sim.error_replies[0x11] = (5, b"")
    await r.start()
    try:
        assert r.rt.state.notif.error == "read_failed" and not r.sim.notif_writes
        await r.sim.notify_single(2, True)
        await r.wait(lambda: [e.kind for e in r.events.get(2, [])] == ["press"])
        assert r.rt.state.notif.error == "read_failed"
    finally:
        await r.stop()


async def test_poll_never_creates_gestures_even_when_the_read_failed():
    r = Rig(state=state(notif_enabled=0), inputs=GEST, notification_management="preserve", poll=60)
    r.sim.error_replies[0x11] = (5, b"")
    await r.start()
    try:
        r.sim.state.inputs[1] = True
        await r.rt._poll_inputs(r.rt._seq)
        r.sim.state.inputs[1] = False
        await r.rt._poll_inputs(r.rt._seq)
        assert r.rt.state.inputs[1] is False and r.events == {}
    finally:
        await r.stop()
