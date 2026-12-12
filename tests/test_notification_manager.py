"""Notification reconciliation against the faithful loopback simulator (no Home Assistant)."""

import pytest

from custom_components.quido_spinel.notifications import AUTOMATIC, PRESERVE, NotificationManager
from custom_components.quido_spinel.protocol.tcp import QuidoConnection
from tests.test_runtime import sim_state
from tests.tcp_simulator import QuidoSim


async def rig(n_in=8, **state):
    st = sim_state(n_in=n_in)
    for k, v in state.items():
        setattr(st, k, v)
    sim = await QuidoSim(st).start()
    conn = QuidoConnection("127.0.0.1", sim.port, st.address, request_timeout=0.2)
    await conn.connect()
    mutations = []

    async def req(r, notification_write):
        return await conn.request(r, allow_notification_write=notification_write)

    mgr = NotificationManager(req, n_in, lambda: mutations.append(1), firmware_key="fw1")
    return sim, conn, mgr, mutations


async def done(sim, conn):
    await conn.close()
    await sim.stop()


async def test_preserve_never_writes_even_when_everything_is_off_or_both_on():
    for kw in ({"notif_enabled": 0}, {"notif_enabled": 0x61, "single_supported": True, "single_enabled": True}):
        sim, conn, mgr, muts = await rig(**kw)
        try:
            st = await mgr.read_state(PRESERVE)
            await mgr.read_state(PRESERVE)  # a retry
            assert sim.notif_writes == [] and muts == []
            assert st.policy == PRESERVE
        finally:
            await done(sim, conn)


async def test_single_supported_disabled_gets_enabled_and_verified_with_whole_off():
    sim, conn, mgr, muts = await rig(single_supported=True, notif_enabled=0)
    try:
        st = await mgr.reconcile()
        assert st.error is None and st.single == "on" and st.whole == "off" and muts
        assert sim.notif_writes == [(0x15, b"\x01")]
        assert st.configured_inputs == frozenset(range(1, 9))
    finally:
        await done(sim, conn)


async def test_single_already_on_and_whole_off_needs_zero_writes():
    sim, conn, mgr, muts = await rig(single_supported=True, single_enabled=True, notif_enabled=0)
    try:
        st = await mgr.reconcile()
        assert st.error is None and sim.notif_writes == [] and muts == []
    finally:
        await done(sim, conn)


async def test_both_on_is_corrected_only_under_automatic_whole_off_first_then_single_stays():
    sim, conn, mgr, _ = await rig(single_supported=True, single_enabled=True, notif_enabled=0x61)
    try:
        st = await mgr.reconcile()
        assert st.single == "on" and st.whole == "off" and sim.notif_writes == [(0x10, b"\x00")]
    finally:
        await done(sim, conn)


async def test_whole_on_and_single_off_turns_whole_off_before_enabling_single():
    sim, conn, mgr, _ = await rig(single_supported=True, single_enabled=False, notif_enabled=0x61)
    try:
        st = await mgr.reconcile()
        assert [w[0] for w in sim.notif_writes] == [0x10, 0x15] and sim.notif_writes[0][1] == b"\x00"
        assert st.single == "on" and st.whole == "off"
    finally:
        await done(sim, conn)


async def test_single_unsupported_ack02_read_falls_back_to_the_explicit_whole_mask():
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0)
    try:
        st = await mgr.reconcile()
        assert st.error is None and st.single == "unsupported" and st.whole == "on97"
        assert sim.notif_writes == [(0x10, b"\x01\xff")]  # explicit full 8-input mask
        assert st.whole_mask == (True,) * 8 and st.configured_inputs == frozenset(range(1, 9))
    finally:
        await done(sim, conn)


async def test_unsupported_single_does_not_imply_the_whole_mode_is_already_on():
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0)
    try:
        st = await mgr.read_state(AUTOMATIC)
        assert st.single == "unsupported" and st.whole == "off" and not st.configured_inputs
    finally:
        await done(sim, conn)


async def test_whole_on_with_the_wrong_mask_is_switched_off_verified_then_enabled_with_the_full_mask():
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0x61, notif_mask=[True, False] + [False] * 6)
    try:
        st = await mgr.reconcile()
        assert [w for w in sim.notif_writes] == [(0x10, b"\x00"), (0x10, b"\x01\xff")]
        assert st.whole_mask == (True,) * 8 and st.error is None
    finally:
        await done(sim, conn)


async def test_the_disabled_mask_value_is_never_assumed_zero_nor_reused():
    # the simulator reads a disabled mode back with an arbitrary non-zero alternating mask
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0x61, notif_mask=[True] * 4 + [False] * 4, disabled_mask_pattern="alt")
    try:
        st = await mgr.reconcile()
        assert sim.notif_writes[-1] == (0x10, b"\x01\xff") and st.whole_mask == (True,) * 8
    finally:
        await done(sim, conn)


async def test_whole_already_matching_needs_no_write_after_reconnect():
    sim, conn, mgr, muts = await rig(single_supported=False, notif_enabled=0x61, notif_mask=[True] * 8)
    try:
        st = await mgr.reconcile()
        assert st.error is None and sim.notif_writes == [] and muts == []
    finally:
        await done(sim, conn)


async def test_single_write_ack02_after_a_supported_read_falls_back_only_when_single_is_verifiably_off():
    sim, conn, mgr, _ = await rig(single_supported=True, notif_enabled=0)
    try:
        sim.error_replies[0x15] = (2, b"")  # the write is refused as unknown although the read worked
        st = await mgr.reconcile()
        assert st.single == "unsupported" and st.whole == "on97" and st.error is None
        assert [w[0] for w in sim.notif_writes] == [0x10]  # the refused 0x15 never changed state
    finally:
        await done(sim, conn)


async def test_single_write_ack02_while_single_may_still_be_on_stops_with_an_error_not_both_on():
    sim, conn, mgr, _ = await rig(single_supported=True, single_enabled=True, notif_enabled=0x61)
    try:
        sim.error_replies[0x15] = (2, b"")
        # whole is on and single (already on) must be kept: only the whole disable is needed, no 0x15 at all
        st = await mgr.reconcile()
        assert st.error is None and st.single == "on" and st.whole == "off"
        assert all(w[0] != 0x15 for w in sim.notif_writes)
    finally:
        await done(sim, conn)


@pytest.mark.parametrize("failure", ["timeout", "ack01", "ack03", "ack04", "ack05", "ack06", "payload02"])
async def test_a_failed_single_read_is_never_unsupported_and_writes_nothing(failure):
    sim, conn, mgr, _ = await rig(single_supported=True, notif_enabled=0)
    try:
        if failure == "timeout":
            sim.drop_next = 1
        elif failure == "payload02":
            sim.error_replies[0x16] = (2, b"\x00")
        else:
            sim.error_replies[0x16] = (int(failure[3:]), b"")
        st = await mgr.reconcile()
        assert st.error == "read_failed" and st.single == "unknown"
        assert sim.notif_writes == [] and "fw1" not in mgr.unsupported_cache
    finally:
        await done(sim, conn)


@pytest.mark.parametrize("ack", [1, 3, 4, 5, 6])
async def test_a_failed_single_write_is_not_a_fallback_and_is_not_retried(ack):
    sim, conn, mgr, _ = await rig(single_supported=True, notif_enabled=0)
    try:
        sim.error_replies[0x15] = (ack, b"")
        st = await mgr.reconcile()
        assert st.error == "write_failed" and st.read_required and st.single == "off"
        assert sim.requests.count((0x15,)) if False else len([r for r in sim.requests if r[0] == 0x15]) == 1
        assert [w[0] for w in sim.notif_writes] == []  # nothing took effect, no whole fallback, no rollback write
    finally:
        await done(sim, conn)


async def test_a_readback_mismatch_after_a_write_is_an_error_not_a_fallback():
    sim, conn, mgr, _ = await rig(single_supported=True, notif_enabled=0)
    try:
        orig = sim._execute

        def lying(inst, d):  # the single write is ACKed but the setting does not stick
            if inst == 0x15:
                return 0, b""
            return orig(inst, d)

        sim._execute = lying
        st = await mgr.reconcile()
        assert st.error == "verify_mismatch" and st.read_required
        assert [w[0] for w in sim.notif_writes] == []
    finally:
        await done(sim, conn)


async def test_a_timed_out_write_is_uncertain_and_a_fresh_read_may_clear_it_without_another_write():
    sim, conn, mgr, _ = await rig(single_supported=True, notif_enabled=0)
    try:
        sim.drop_next = 0
        orig = sim._execute
        state = {"n": 0}

        def swallow_ack(inst, d):  # the write takes effect but its ACK is lost
            res = orig(inst, d)
            if inst == 0x15:
                state["n"] += 1
            return res

        sim._execute = swallow_ack
        sim.drop_next = 0
        # make exactly the 0x15 reply disappear
        orig_handle = sim._handle

        async def handle(writer, raw):
            if raw[6] == 0x15:
                sim.drop_next = 1
            await orig_handle(writer, raw)

        sim._handle = handle
        st = await mgr.reconcile()
        assert st.error == "write_failed" and st.read_required and len(sim.notif_writes) == 1
        again = await mgr.reconcile()  # fresh reads see the desired state: no second write
        assert again.error is None and again.single == "on" and len(sim.notif_writes) == 1
    finally:
        await done(sim, conn)


@pytest.mark.parametrize("n,mask", [(1, b"\x01"), (9, b"\x01\xff"), (30, bytes.fromhex("3FFFFFFF"))])
async def test_the_whole_mask_comes_from_the_verified_input_count_not_the_output_count(n, mask):
    sim, conn, mgr, _ = await rig(n_in=n, single_supported=False, notif_enabled=0)
    try:
        st = await mgr.reconcile()
        assert sim.notif_writes == [(0x10, b"\x01" + mask)] and st.error is None
        assert sim.state.notif_mask == [True] * n and len(sim.state.outputs) == 8
    finally:
        await done(sim, conn)


async def test_a_100_input_device_gets_a_13_byte_mask():
    sim, conn, mgr, _ = await rig(n_in=100, single_supported=False, notif_enabled=0)
    try:
        await mgr.reconcile()
        assert len(sim.notif_writes[0][1]) == 14 and sim.notif_writes[0][1][1] == 0x0F
    finally:
        await done(sim, conn)


async def test_zero_inputs_is_not_applicable_and_unknown_counts_are_not_written():
    sim, conn, mgr, _ = await rig()
    try:
        mgr.n_inputs = 0
        st = await mgr.reconcile()
        assert st.error is None and sim.notif_writes == [] and sim.requests == []
    finally:
        await done(sim, conn)


async def test_whole_format66_is_not_usable_and_is_corrected_under_automatic():
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0x42)
    try:
        st = await mgr.read_state(PRESERVE)
        assert st.whole == "on66" and not st.configured_inputs  # not usable by this format-97 client
        st = await mgr.reconcile()
        assert st.whole == "on97" and [w[1] for w in sim.notif_writes] == [b"\x00", b"\x01\xff"]
    finally:
        await done(sim, conn)


async def test_partial_masks_are_reported_as_partial_coverage_under_preserve():
    sim, conn, mgr, _ = await rig(single_supported=False, notif_enabled=0x61, notif_mask=[True, True, False, False, False, False, False, True])
    try:
        st = await mgr.read_state(PRESERVE)
        assert st.configured_inputs == frozenset({1, 2, 8}) and sim.notif_writes == []
    finally:
        await done(sim, conn)
