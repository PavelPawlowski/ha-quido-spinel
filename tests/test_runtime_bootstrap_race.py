"""A validated live notification that arrives while the bootstrap is still reading must neither be lost nor turned
into a gesture: the baseline is the newest known level, polls/snapshots never create presses (loopback sim only)."""

from tests.tcp_simulator import sim_frame
from tests.test_runtime import Rig
from tests.test_runtime_notifications import GEST, state


def inject_on_first(r, inst, build):
    sim, done = r.sim, {"n": 0}
    real = sim._execute

    def wrapped(i, d):
        if i == inst and not done["n"]:
            done["n"] = 1
            build(sim)
        return real(i, d)

    sim._execute = wrapped


async def test_a_notification_between_the_input_snapshot_and_the_output_read_is_not_lost_and_makes_no_gesture():
    r = Rig(state=state(notif_enabled=0x61, notif_mask=[True] * 8), inputs=GEST, poll=60)

    def build(sim):  # input 2 goes high AFTER the 0x31 snapshot was answered, BEFORE the 0x30 answer
        sim.state.inputs[1] = True
        sim.writers[0].write(sim_frame(sim.state.address, 0, 0x0C, bytes([2, 1])))

    inject_on_first(r, 0x30, build)
    await r.start()
    try:
        assert r.rt.state.inputs[1] is True  # the newer level wins over the stale snapshot, no poll needed
        assert r.events == {}  # baseline, not an edge: no press is fabricated
        r.sim.state.inputs[1] = False
        await r.sim.notify_single(2, False)  # later live edges work normally
        await r.wait(lambda: r.rt.state.inputs[1] is False)
    finally:
        await r.stop()


async def test_an_early_level_older_than_the_snapshot_is_corrected_by_one_follow_up_read():
    r = Rig(state=state(notif_enabled=0x61, notif_mask=[True] * 8), inputs=GEST, poll=60)

    def build(sim):  # in stream order the "high" notification precedes the snapshot, which already says low
        sim.writers[0].write(sim_frame(sim.state.address, 0, 0x0C, bytes([2, 1])))
        sim.state.inputs[1] = False

    inject_on_first(r, 0x31, build)
    await r.start()
    try:
        await r.wait(lambda: r.rt.state.inputs[1] is False)
        assert r.events == {}
    finally:
        await r.stop()
