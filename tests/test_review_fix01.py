"""Review fix 01: four independently reproduced blockers + two named own-lifecycle seams (RED first on 0853c5b).

Probes F1-F3 follow the independent reproductions; the profile probe (F4) is adapted: the evidence of a profile
change is the per-input persisted *generation* in the options (config entry), not the meter store whose write
may have failed, so the runner passes that generation explicitly (semantic reason: see docs/technical/metering.md).
"""

import asyncio

import pytest

from custom_components.quido_spinel.metering import MeterLedger
from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.tcp import QuidoConnection
from custom_components.quido_spinel.runtime import CounterConfig, InputConfig
from tests.tcp_simulator import QuidoSim, sim_frame
from tests.test_notification_manager import done, rig
from tests.test_runtime_counter_edge import RATE, Rig, cfg, seeded, state


# ------------------------------------------------------------------ F1 incomplete discovery never writes


@pytest.mark.parametrize("bad_read", [0x16, 0x11])
async def test_a_failed_rediscovery_after_the_whole_disable_never_enables_anything(bad_read):
    sim, conn, mgr, _ = await rig(single_supported=True, single_enabled=False, notif_enabled=0x61)
    orig = sim._execute
    phase = {"disabled": False}

    def fake(inst, data):
        if inst == 0x10 and data == b"\x00":
            res = orig(inst, data)
            phase["disabled"] = True
            return res
        if inst == bad_read and phase["disabled"]:
            return (5, b"")
        return orig(inst, data)

    sim._execute = fake
    try:
        st = await mgr.reconcile()
        assert [w[0] for w in sim.notif_writes] == [0x10] and all(q[0] != 0x15 for q in sim.requests)
        assert st.error == "read_failed" and st.read_required
    finally:
        await done(sim, conn)


async def test_a_failed_rediscovery_in_the_whole_fallback_never_enables_the_whole_mode():
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0x61, notif_mask=[True] + [False] * 7)
    orig = sim._execute
    phase = {"disabled": False}

    def fake(inst, data):
        if inst == 0x10 and data == b"\x00":
            res = orig(inst, data)
            phase["disabled"] = True
            return res
        if inst == 0x11 and phase["disabled"]:
            return (5, b"")
        return orig(inst, data)

    sim._execute = fake
    try:
        st = await mgr.reconcile()
        assert [w[1] for w in sim.notif_writes] == [b"\x00"] and st.error == "read_failed"
    finally:
        await done(sim, conn)


async def test_a_disable_that_is_acked_but_has_no_effect_still_stops_before_any_enable():
    sim, conn, mgr, _ = await rig(single_supported=True, single_enabled=False, notif_enabled=0x61)
    orig = sim._execute
    sim._execute = lambda inst, d: (0, b"") if (inst == 0x10 and d == b"\x00") else orig(inst, d)
    try:
        st = await mgr.reconcile()
        assert st.error == "verify_mismatch" and all(q[0] != 0x15 for q in sim.requests)
    finally:
        await done(sim, conn)


# ------------------------------------------------------------------ F2 malformed error ACK


async def test_a_correlated_error_ack_with_a_payload_neither_completes_nor_refreshes_liveness():
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=0.4, clock=lambda: 11.0)
    try:
        await conn.connect()
        sim.drop_next = 1
        task = asyncio.create_task(conn.request(m.read_single_notification_config()))
        for _ in range(500):
            if sim.requests:
                break
            await asyncio.sleep(0.002)
        sig = sim.requests[-1][1]
        await sim.send_raw(sim_frame(sim.state.address, sig, 2, b"\x00"))
        await asyncio.sleep(0.05)
        assert not task.done() and conn.last_valid_rx is None and conn.stats.invalid_frames >= 1
        await sim.send_raw(sim_frame(sim.state.address, sig, 2, b""))  # the clean error reply is accepted afterwards
        with pytest.raises(Exception) as err:
            await task
        assert getattr(err.value, "unsupported", False) is True and conn.last_valid_rx == 11.0
    finally:
        await conn.close()
        await sim.stop()


@pytest.mark.parametrize("ack", [1, 3, 4, 5, 6])
async def test_every_error_ack_must_be_clean_to_count(ack):
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=0.2)
    try:
        await conn.connect()
        sim.error_replies[0x16] = (ack, b"\x01\x02")
        from custom_components.quido_spinel.protocol.tcp import RequestTimeout

        with pytest.raises(RequestTimeout):
            await conn.request(m.read_single_notification_config())
        assert conn.last_valid_rx is None
    finally:
        await conn.close()
        await sim.stop()


# ------------------------------------------------------------------ F3 lost ACK + failed pending-clear save stays visible


async def test_a_failed_pending_clear_save_stays_an_explicit_error_after_a_lost_ack():
    r = Rig(state=state(mode=1, counter=900), inputs=cfg("managed", "rising"), data=seeded())
    orig = r.sim._handle

    async def handle(writer, raw):
        if raw[6] == 0x6A:
            r.sim.drop_next = 1
        await orig(writer, raw)

    r.sim._handle = handle
    r.backend.fail_if = lambda d: bool(r.sim.counter_writes) and (d.get("meters", {}).get("3") or {}).get("pending_edge") is None
    await r.start()
    try:
        v = r.rt.state.counters[3]
        assert v.pending and v.edge_error == "store_failed"
        assert r.backend.data["meters"]["3"]["pending_edge"] == "rising"
        r.backend.fail_if = None  # storage recovers: an explicit retry reads, closes the window, writes nothing again
        await r.rt.retry_counter_edge(3)
        v = r.rt.state.counters[3]
        assert not v.pending and v.edge_error is None and len(r.sim.counter_writes) == 1 and v.total_pulses == 900
    finally:
        await r.stop()


# ------------------------------------------------------------------ F4 profile away/back, durable evidence


def away_back(ledger_gen, gen_back, away_counter=950, rate=5000.0):
    async def run():
        # fixture contract (review fix 02): provable continuity needs a POSITIVE generation carried by the ledger too
        r = Rig(state=state(mode=3, counter=900), inputs={}, data=seeded(profile_generation=ledger_gen or None))
        r.backend.fail_if = lambda d: (d.get("meters", {}).get("3") or {}).get("baseline_required") is True
        await r.start()
        await r.rt.stop()
        saved = r.backend.data
        await r.sim.stop()
        inputs = {3: InputConfig(profile="counter", counter=CounterConfig(max_rate_hz=rate, generation=gen_back))}
        r2 = Rig(state=state(mode=3, counter=away_counter), inputs=inputs, data=saved)
        await r2.start()
        try:
            return r2.rt.state.counters[3], r2
        finally:
            await r2.stop()

    return run()


async def test_returning_after_a_failed_boundary_save_does_not_integrate_the_away_interval():
    v, _ = await away_back(1, 3)  # the options generation was bumped twice (away, back) since the ledger last counted
    assert v.total_pulses == 900 and v.raw == 950 and v.reason == "profile" and v.last_increment is None


async def test_an_unchanged_generation_is_ordinary_continuity_and_counts_normally():
    v, _ = await away_back(1, 1)  # same POSITIVE generation: provably no profile change, a plain restart (gen 0 = unversioned = gap)
    assert v.total_pulses == 950 and v.reason == "ok"


# ------------------------------------------------------------------ H1 stale pre-lock poll sample (hypothesis)


async def test_a_poll_sample_read_before_a_reset_cannot_be_applied_after_it():
    """Proven hypothesis (RED log fix01-RED-H1c): the poll read raw BEFORE taking the counter lock, so a repair could
    reset and re-baseline in between and the stale sample then overwrote the new baseline (checkpoint 905 although
    the hardware counter restarted at 0; the pulses counted afterwards were lost as a gap). The first version of this
    test asserted the wrong quantity (a total); the corrupted post-reset baseline is the real harm."""
    r = Rig(state=state(mode=0b01, counter=900), inputs=cfg("managed", "rising"), data=seeded(), poll=30.0)
    await r.start()  # reconciled once; ledger baseline now raw 0 / total 900; no background polls interfere
    try:
        rt = r.rt
        r.sim.state.counter_modes[2] = 0b01  # drift: the retry will write and reset the counter
        r.sim.state.counters[2] = 905
        gate, reached = asyncio.Event(), asyncio.Event()
        orig_read = rt._read
        armed = {"on": True}

        async def read(req, priority=7):
            res = await orig_read(req, priority)
            if armed["on"] and req.inst == 0x60:
                armed["on"] = False
                reached.set()
                await gate.wait()  # the sample is in hand
            return res

        rt._read = read
        poll = asyncio.create_task(rt._read_counters())
        await reached.wait()
        repair = asyncio.create_task(rt.retry_counter_edge(3))
        await asyncio.sleep(0.06)  # plausible waiting time; the guard must not be what protects us
        gate.set()
        await asyncio.gather(poll, repair)
        assert r.sim.counter_writes and rt._trackers[3].ledger.raw_checkpoint == 0  # the post-reset baseline survives
        r.sim.state.counters[2] = 30  # 30 genuine pulses after the reset
        await asyncio.sleep(0.05)
        await rt._read_counters()
        led = rt._trackers[3].ledger
        assert led.total_pulses == 900 + 905 + 30 and led.quality == "ok"  # counted, no gap from a corrupted baseline
    finally:
        await r.stop()


# ------------------------------------------------------------------ H3 stale operation adopting a new generation (hypothesis)


async def test_an_operation_started_before_a_disable_and_re_enable_cannot_write_after_it():
    r = Rig(state=state(mode=0b11, counter=900), inputs=cfg("managed", "rising"), data=seeded())
    await r.start()
    try:
        rt = r.rt
        r.sim.state.counter_modes[2] = 0b01  # needs a write
        n = len(r.sim.counter_writes)
        gate, reached = asyncio.Event(), asyncio.Event()
        orig_save = rt.storage.save

        async def save(mutate):
            probe = rt.storage.doc.meters.get(3)
            await orig_save(mutate)
            if rt.storage.doc.meters[3].get("pending_edge") and not reached.is_set():
                reached.set()
                await gate.wait()  # pending marker saved, write not yet built

        rt.storage.save = save
        op = asyncio.create_task(rt._reconcile_counter_edge(3, explicit=True))
        await reached.wait()
        rt.set_input_enabled(3, False)  # own lifecycle changes while the operation is parked
        rt.set_input_enabled(3, True)
        gate.set()
        await op
        assert len(r.sim.counter_writes) == n  # the stale operation must not adopt the new lifecycle and write
    finally:
        await r.stop()
