"""Managed per-channel counter edge: runtime transaction against the faithful loopback simulator.

Expected wire payloads are literal (table-derived): channel 3 rising 0x83, falling 0x43, both 0xC3.
"""

import asyncio

import pytest

from custom_components.quido_spinel.metering import MeterLedger
from custom_components.quido_spinel.runtime import CounterConfig, InputConfig
from tests.test_runtime import Rig, sim_state

PAYLOAD = {"rising": b"\x83", "falling": b"\x43", "both": b"\xC3"}
RATE = 100000.0  # keeps the plausibility guard out of these tests (they are about modes, not rates)


def cfg(management="preserve", edge=None, ch=3):
    return {ch: InputConfig(profile="counter", counter=CounterConfig(management=management, edge=edge, max_rate_hz=RATE))}


def seeded(total=900, raw=900, pending=None, **extra):
    led = MeterLedger("0254-4242", 3, bits=16, raw_checkpoint=raw, runtime_s=99, wall=__import__("time").time() - 1, total_pulses=total, pending_edge=pending, **extra)
    return {"schema_version": 1, "fingerprint": "0254-4242", "meters": {"3": led.to_dict()}}


def state(mode=0b11, counter=900, **kw):
    st = sim_state()
    st.counter_modes[2] = mode
    st.counters[2] = counter
    for k, v in kw.items():
        setattr(st, k, v)
    return st


def sent(r):
    return [q[0] for q in r.sim.requests]


async def test_preserve_is_the_default_reads_the_mode_and_never_writes():
    r = Rig(state=state(), inputs=cfg(), data=seeded())
    await r.start()
    try:
        await r.rt.poll_now()
        v = r.rt.state.counters[3]
        assert v.edge == "both" and v.managed is False and r.sim.counter_writes == []
        assert 0x6A not in sent(r)
    finally:
        await r.stop()


@pytest.mark.parametrize("edge", ["rising", "falling", "both"])
async def test_each_requested_edge_is_written_once_verified_and_totals_survive_the_possible_reset(edge):
    other = {"rising": 0b01, "falling": 0b10, "both": 0b01}[edge]
    r = Rig(state=state(mode=other, counter=900), inputs=cfg("managed", edge), data=seeded())
    await r.start()
    try:
        assert r.sim.counter_writes == [(0x6A, PAYLOAD[edge])]  # exactly one channel-3 write, literal byte
        assert set(r.sim.write_addrs) == {r.sim.state.address}
        v = r.rt.state.counters[3]
        assert v.edge == edge and v.managed and v.edge_error is None and v.pending is False
        assert v.total_pulses == 900 and v.quality == "ok"  # the simulator zeroed the counter: no wrap, no fake delta
        saved = r.backend.data["meters"]["3"]
        assert saved["pending_edge"] is None and saved["mode_edge"] == edge and saved["raw_checkpoint"] == 0
        assert saved["total_pulses"] == 900 and saved["metrology_epoch"] >= 2
        assert v.rate_pps is None and v.period_s is None  # unknown until continuous valid samples
        r.sim.state.counters[2] = 50
        await r.rt.poll_now()
        assert r.rt.state.counters[3].total_pulses == 950
    finally:
        await r.stop()


async def test_a_channel_already_in_the_desired_mode_writes_nothing_also_after_a_reconnect():
    r = Rig(state=state(mode=0b10), inputs=cfg("managed", "rising"), data=seeded())
    await r.start()
    try:
        assert r.sim.counter_writes == []
        await r.sim.drop_connection()
        await r.wait(lambda: not r.rt.state.connected)
        await r.wait(lambda: r.rt.state.ready)
        await r.rt.poll_now()
        assert r.sim.counter_writes == [] and r.rt.state.counters[3].total_pulses == 900
    finally:
        await r.stop()


async def test_only_the_selected_channel_is_written_other_channels_keep_their_modes():
    st = state(mode=0b11)
    st.counter_modes = [0b01] * 8
    st.counter_modes[2] = 0b11
    r = Rig(state=st, inputs=cfg("managed", "falling"), data=seeded())
    await r.start()
    try:
        assert r.sim.counter_writes == [(0x6A, b"\x43")]
        assert r.sim.state.counter_modes[2] == 0b01 and r.sim.state.counter_modes[0] == 0b01 and r.sim.state.counter_modes[4] == 0b01
    finally:
        await r.stop()


async def test_channel_limits_first_input_and_the_last_counter_capable_input():
    st = sim_state(n_in=70)
    st.counter_modes = [0b11] * 70
    st.counters = [0] * 70
    inputs = {1: InputConfig(profile="counter", counter=CounterConfig(management="managed", edge="rising", max_rate_hz=RATE)),
              60: InputConfig(profile="counter", counter=CounterConfig(management="managed", edge="falling", max_rate_hz=RATE)),
              61: InputConfig(profile="counter", counter=CounterConfig(management="managed", edge="both", max_rate_hz=RATE))}
    r = Rig(state=st, inputs=inputs)
    r.outputs = {}
    await r.start()
    try:
        assert sorted(r.sim.counter_writes) == sorted([(0x6A, b"\x81"), (0x6A, bytes([0x40 | 60]))])  # 61 has no hardware counter
        assert r.sim.state.counter_modes[60] == 0b11  # input 61 untouched
    finally:
        await r.stop()


async def test_a_managed_channel_with_a_missing_or_invalid_edge_is_not_authorised():
    for edge in (None, "off", "raw"):
        r = Rig(state=state(mode=0b01), inputs=cfg("managed", edge), data=seeded())
        await r.start()
        try:
            assert r.sim.counter_writes == [] and r.rt.state.counters[3].managed is False
        finally:
            await r.stop()


async def test_a_failed_mode_read_never_justifies_assuming_or_writing_a_mode():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    r.sim.error_replies[0x6B] = (5, b"")
    await r.start()
    try:
        assert r.sim.counter_writes == [] and r.rt.state.ready
        assert r.rt.state.groups["inputs"].available and r.rt.state.groups["outputs"].available
        assert r.rt.state.counters[3].edge_error == "read_failed"
    finally:
        await r.stop()


async def test_a_save_failure_before_the_send_means_nothing_is_sent_and_the_old_ledger_stays():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    r.backend.fail_if = lambda data: (data.get("meters", {}).get("3") or {}).get("pending_edge") is not None
    await r.start()
    try:
        assert r.sim.counter_writes == [] and 0x6A not in sent(r)
        assert r.rt.state.counters[3].edge_error == "store_failed"
        assert r.backend.data["meters"]["3"]["pending_edge"] is None and r.backend.data["meters"]["3"]["total_pulses"] == 900
    finally:
        await r.stop()


async def test_the_pending_marker_is_durable_before_the_wire_write():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    seen = {}
    orig = r.backend.async_save

    async def spy(data):
        await orig(data)
        led = (data.get("meters", {}).get("3") or {})
        if led.get("pending_edge") and "at_save" not in seen:
            seen["at_save"] = (len(r.sim.counter_writes), led["total_pulses"], led["raw_checkpoint"])

    r.backend.async_save = spy
    await r.start()
    try:
        assert seen["at_save"] == (0, 900, 900)  # marker + consistent totals saved while no write had been sent
    finally:
        await r.stop()


async def test_a_lost_ack_keeps_the_pending_window_and_recovery_reads_before_any_retry_and_never_double_writes():
    r = Rig(state=state(mode=0b01, counter=900), inputs=cfg("managed", "rising"), data=seeded())
    orig_handle = r.sim._handle

    async def handle(writer, raw):
        if raw[6] == 0x6A:
            r.sim.drop_next = 1  # the write takes effect (and zeroes the counter) but the ACK is lost
        await orig_handle(writer, raw)

    r.sim._handle = handle
    await r.start()
    try:
        v = r.rt.state.counters[3]
        assert len(r.sim.counter_writes) == 1 and r.sim.state.counter_modes[2] == 0b10
        assert v.edge_error in ("write_failed", None)
        await r.rt.poll_now()
        await r.rt.poll_now()
        assert len(r.sim.counter_writes) == 1  # no write on every poll
        assert r.backend.data["meters"]["3"]["total_pulses"] == 900
        await r.sim.drop_connection()
        await r.wait(lambda: not r.rt.state.connected)
        await r.wait(lambda: r.rt.state.ready)
        v = r.rt.state.counters[3]
        assert len(r.sim.counter_writes) == 1 and v.edge == "rising" and v.pending is False and v.total_pulses == 900
    finally:
        await r.stop()


async def test_crash_after_the_marker_with_a_reset_counter_recovers_with_a_fresh_baseline_not_a_wrap():
    # persisted: pending marker, checkpoint 900; the device was reset by the (possibly applied) write: raw is 5
    r = Rig(state=state(mode=0b10, counter=5), inputs=cfg("managed", "rising"), data=seeded(pending="rising"))
    await r.start()
    try:
        v = r.rt.state.counters[3]
        assert r.sim.counter_writes == []  # reads first: the mode already matches, so no replay of the write
        assert v.pending is False and v.total_pulses == 900 and v.raw == 5 and v.edge == "rising"
        await r.rt.poll_now()
        assert r.rt.state.counters[3].total_pulses == 900  # no delta from the old checkpoint, no 65k wrap
    finally:
        await r.stop()


async def test_crash_after_the_marker_when_the_write_never_happened_retries_once_after_fresh_reads():
    r = Rig(state=state(mode=0b01, counter=930), inputs=cfg("managed", "rising"), data=seeded(pending="rising"))
    await r.start()
    try:
        assert r.sim.counter_writes == [(0x6A, b"\x83")]
        v = r.rt.state.counters[3]
        assert v.pending is False and v.edge == "rising" and v.total_pulses == 900  # the interval before the window is a gap
    finally:
        await r.stop()


async def test_a_persistent_refusal_is_one_attempt_per_connection_then_an_explicit_retry():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    r.sim.error_replies[0x6A] = (2, b"")
    await r.start()
    try:
        assert len([q for q in r.sim.requests if q[0] == 0x6A]) == 1
        assert r.rt.state.counters[3].edge_error == "unsupported" and r.rt.state.counters[3].pending is False
        for _ in range(3):
            await r.rt.poll_now()
        assert len([q for q in r.sim.requests if q[0] == 0x6A]) == 1
        del r.sim.error_replies[0x6A]
        await r.rt.retry_counter_edge(3)
        assert r.sim.counter_writes == [(0x6A, b"\x83")] and r.rt.state.counters[3].edge_error is None
    finally:
        await r.stop()


async def test_readback_mismatch_after_an_acked_write_is_an_error_not_ready():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    orig = r.sim._execute

    def lying(inst, d):
        if inst == 0x6A:
            return 0, b""  # ACK00 but nothing changes
        return orig(inst, d)

    r.sim._execute = lying
    await r.start()
    try:
        assert r.rt.state.counters[3].edge_error == "verify_mismatch" and r.rt.state.counters[3].edge == "falling"
    finally:
        await r.stop()


async def test_a_disabled_child_is_never_written_and_re_enable_reconciles_after_a_fresh_bootstrap():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    await r.start()  # already reconciled once
    try:
        r.sim.state.counter_modes[2] = 0b01  # drift
        n = len(r.sim.counter_writes)
        r.rt.set_input_enabled(3, False)
        await r.rt.poll_now()
        assert len(r.sim.counter_writes) == n
        r.rt.set_input_enabled(3, True)
        r.rt._trigger_rebootstrap()
        await r.wait(lambda: len(r.sim.counter_writes) == n + 1)
    finally:
        await r.stop()


async def test_a_wrong_identity_never_writes():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded(), expected="0254-9999")
    await r.start()
    try:
        assert r.rt.state.fatal == "identity_mismatch" and r.sim.counter_writes == []
    finally:
        await r.stop()


async def test_a_queued_write_is_rejected_when_the_runtime_is_stopping_or_the_intent_changed():
    r = Rig(state=state(mode=0b11), inputs=cfg("managed", "both"), data=seeded())
    await r.start()
    try:
        r.sim.state.counter_modes[2] = 0b01
        gate = asyncio.Event()
        orig = r.rt._conn.request

        async def held(req, **kw):
            if req.kind == "counter":
                await gate.wait()
            return await orig(req, **kw)

        r.rt._conn.request = held
        task = asyncio.create_task(r.rt.retry_counter_edge(3))
        await asyncio.sleep(0.1)
        r.rt.cfg.inputs[3].counter.management = "preserve"  # the confirmed intent is withdrawn while the write waits
        gate.set()
        await task
        assert r.sim.counter_writes == []
    finally:
        await r.stop()


async def test_management_only_ever_sends_the_approved_instructions():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "rising"), data=seeded())
    await r.start()
    try:
        await r.rt.poll_now()
        assert not {q[0] for q in r.sim.requests} & {0x61, 0x62, 0xE4, 0xE0, 0xE3, 0x2B, 0x2A, 0x24, 0xED, 0x10, 0x15, 0x20, 0x23}
        assert all(q[2] != b"\x80" and (q[2][0] & 0x3F) for q in r.sim.requests if q[0] == 0x6A)  # never selector 0
        assert all(not (q[2][0] & 0x80) for q in r.sim.requests if q[0] == 0x60)  # never reset-after-read
    finally:
        await r.stop()


async def test_leaving_the_profile_and_coming_back_does_not_count_the_stale_interval():
    # stored ledger of channel 3 exists while channel 3 is NOT a counter in this run
    r = Rig(state=state(mode=0b11, counter=900), inputs={}, data=seeded())
    await r.start()
    await r.rt.stop()
    data = r.backend.data
    assert data["meters"]["3"]["baseline_required"] is True and data["meters"]["3"]["total_pulses"] == 900
    await r.sim.stop()
    st = state(mode=0b11, counter=40000)  # a lot happened while the profile was away
    r2 = Rig(state=st, inputs=cfg(), data=data)
    await r2.start()
    try:
        v = r2.rt.state.counters[3]
        assert v.total_pulses == 900 and v.raw == 40000 and v.last_increment is None
    finally:
        await r2.stop()
