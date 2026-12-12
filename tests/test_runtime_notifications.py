"""Runtime-owned notification management: policy, continuity, delivery evidence (loopback simulator)."""

import asyncio

import pytest

from custom_components.quido_spinel.gestures import GestureConfig
from custom_components.quido_spinel.runtime import InputConfig
from tests.test_runtime import Rig, sim_state


def state(**kw):
    st = sim_state()
    st.single_supported = kw.pop("single_supported", True)
    for k, v in kw.items():
        setattr(st, k, v)
    return st


GEST = {2: InputConfig(profile="gestures", gesture=GestureConfig(4, 250, 100))}


async def test_preserve_is_the_default_and_never_writes_while_reporting_the_real_state():
    r = Rig(state=state(notif_enabled=0), inputs=GEST)
    await r.start()
    try:
        n = r.rt.state.notif
        assert r.rt.cfg.notification_management == "preserve" and n.policy == "preserve"
        assert (n.single, n.whole) == ("off", "off") and not n.configured_inputs
        await r.rt.poll_now()
        await r.rt.poll_now()
        assert r.sim.notif_writes == [] and r.sim.writes == []
    finally:
        await r.stop()


async def test_automatic_enables_single_notifications_and_reports_configuration_separately_from_delivery():
    r = Rig(state=state(notif_enabled=0), inputs=GEST, notification_management="automatic")
    await r.start()
    try:
        n = r.rt.state.notif
        assert (n.single, n.whole, n.error) == ("on", "off", None) and n.configured_inputs == frozenset(range(1, 9))
        assert r.sim.notif_writes == [(0x15, b"\x01")] and set(r.sim.write_addrs) == {r.sim.state.address}
        assert n.delivery_observed is False  # a configuration readback is not delivery proof
        assert await r.sim.deliver(3, True)  # a real single-input message arrives
        await r.wait(lambda: r.rt.state.notif.delivery_observed)
        assert r.rt.state.inputs[2] is True
    finally:
        await r.stop()


async def test_actual_full_notification_delivery_in_the_whole_fallback_is_observed_too():
    r = Rig(state=state(single_supported=False, notif_enabled=0), notification_management="automatic")
    await r.start()
    try:
        n = r.rt.state.notif
        assert (n.single, n.whole) == ("unsupported", "on97") and not n.delivery_observed
        assert await r.sim.deliver(5, True)
        await r.wait(lambda: r.rt.state.notif.delivery_observed and r.rt.state.inputs[4] is True)
    finally:
        await r.stop()


async def test_a_button_held_through_the_reconfiguration_stays_unarmed_until_a_known_release():
    st = state(notif_enabled=0)
    st.inputs[1] = True  # input 2 is held while the manager configures notifications
    r = Rig(state=st, inputs=GEST, notification_management="automatic")
    await r.start()
    try:
        eng = r.rt._engines[2]
        assert eng.state == "unarmed" and r.events == {}
        await r.sim.deliver(2, False)  # known release re-arms
        await r.wait(lambda: eng.state == "idle")
        await r.sim.deliver(2, True)
        await r.wait(lambda: [e.kind for e in r.events.get(2, [])] == ["press"])
        await asyncio.sleep(0.05)
        assert [e.kind for e in r.events[2]] == ["press"]  # exactly one press, no replay, no transition click
    finally:
        await r.stop()


async def test_a_healthy_unchanged_verification_read_neither_writes_nor_cancels_a_running_hold():
    r = Rig(state=state(single_enabled=True, notif_enabled=0), inputs=GEST, notification_management="automatic")
    await r.start()
    try:
        assert r.sim.notif_writes == []  # already as intended
        await r.sim.deliver(2, True)
        await r.wait(lambda: r.rt._engines[2].state == "pressed")
        gen = r.rt.state.notif.generation
        await r.rt.poll_now()
        await r.rt.poll_now()
        assert r.rt._engines[2].state in ("pressed", "held") and r.sim.notif_writes == []
        assert r.rt.state.notif.generation == gen
        await r.wait(lambda: any(e.kind == "hold" for e in r.events.get(2, [])), 2.0)
    finally:
        await r.stop()


async def test_drift_by_another_client_under_automatic_cancels_continuity_repairs_and_rearms_from_a_snapshot():
    r = Rig(state=state(single_enabled=True, notif_enabled=0), inputs=GEST, notification_management="automatic")
    await r.start()
    try:
        await r.sim.deliver(2, True)
        await r.wait(lambda: r.rt._engines[2].state == "pressed")
        r.sim.state.single_enabled = False  # another client switched the notifications off
        r.sim.state.inputs[1] = False
        await r.rt.poll_now()
        n = r.rt.state.notif
        assert n.single == "on" and r.sim.notif_writes == [(0x15, b"\x01")]  # repaired from a fresh valid read
        assert r.rt._engines[2].state == "idle"  # cancelled, then armed from the released snapshot; no replay
        assert [e.kind for e in r.events[2]] == ["press"]
    finally:
        await r.stop()


async def test_drift_under_preserve_is_reported_without_any_write_and_the_gesture_channels_lose_coverage():
    r = Rig(state=state(single_enabled=True, notif_enabled=0), inputs=GEST)
    await r.start()
    try:
        assert r.rt.state.notif.configured_inputs
        r.sim.state.single_enabled = False
        await r.rt.poll_now()
        n = r.rt.state.notif
        assert n.single == "off" and not n.configured_inputs and r.sim.notif_writes == []
        assert r.rt._engines[2].state == "unarmed" or r.rt._engines[2].state == "idle"
    finally:
        await r.stop()


async def test_reconnect_with_an_already_matching_configuration_writes_nothing():
    r = Rig(state=state(notif_enabled=0), notification_management="automatic")
    await r.start()
    try:
        assert len(r.sim.notif_writes) == 1
        await r.sim.drop_connection()
        await r.wait(lambda: not r.rt.state.connected)
        await r.wait(lambda: r.rt.state.ready)
        assert len(r.sim.notif_writes) == 1 and r.rt.state.notif.error is None
    finally:
        await r.stop()


async def test_a_failed_write_is_an_explicit_error_with_a_fresh_read_retry_and_no_rollback():
    st = state(notif_enabled=0)
    r = Rig(state=st, notification_management="automatic")
    r.sim.error_replies[0x15] = (5, b"")
    await r.start()
    try:
        n = r.rt.state.notif
        assert n.error == "write_failed" and n.read_required and r.rt.state.ready  # polling groups stay useful
        assert r.rt.state.groups["inputs"].available and r.sim.notif_writes == []
        await r.rt.poll_now()  # persistent mismatch waits for an explicit retry: no tug of war
        assert len([q for q in r.sim.requests if q[0] == 0x15]) == 1
        del r.sim.error_replies[0x15]
        await r.rt.retry_notifications()
        assert r.rt.state.notif.error is None and r.rt.state.notif.single == "on"
    finally:
        await r.stop()


async def test_switching_the_policy_to_preserve_rejects_a_queued_write_before_the_socket():
    r = Rig(state=state(notif_enabled=0), notification_management="automatic")
    r.sim.state.single_enabled = True
    await r.start()
    try:
        r.sim.state.single_enabled = False
        gate = asyncio.Event()
        orig = r.rt._conn.request

        async def held(req, **kw):
            if req.kind == "notification":
                await gate.wait()
            return await orig(req, **kw)

        r.rt._conn.request = held
        task = asyncio.create_task(r.rt.retry_notifications())
        for _ in range(200):
            await asyncio.sleep(0.005)
            if r.sim.requests and r.sim.requests[-1][0] == 0x16:
                pass
            if gate.is_set():
                break
            if any(q[0] == 0x16 for q in r.sim.requests[-3:]):
                await asyncio.sleep(0.05)
                break
        r.rt.cfg.notification_management = "preserve"  # policy generation changes while the write waits
        gate.set()
        await task
        assert r.sim.notif_writes == []
    finally:
        await r.stop()


async def test_unload_and_switching_to_preserve_never_undo_the_device_state():
    r = Rig(state=state(notif_enabled=0), notification_management="automatic")
    await r.start()
    before = list(r.sim.notif_writes)
    r.rt.cfg.notification_management = "preserve"
    await r.rt.poll_now()
    await r.rt.stop()
    assert r.sim.notif_writes == before and r.sim.state.single_enabled is True
    await r.sim.stop()


async def test_an_unverified_address_never_writes_configuration():
    r = Rig(state=state(notif_enabled=0), notification_management="automatic")
    await r.start()
    try:
        before = list(r.sim.notif_writes)  # the legitimate bootstrap write with a concrete address
        r.sim.state.single_enabled = False  # drift that WOULD need a write
        r.rt._conn.address = None  # discovery-style universal addressing
        await r.rt.retry_notifications()
        assert r.sim.notif_writes == before and r.rt.state.notif.error is not None
        assert set(r.sim.write_addrs) == {r.sim.state.address}  # never FE/FF
    finally:
        await r.stop()


async def test_no_relay_counter_filter_network_or_unlock_instruction_is_ever_sent_by_management():
    r = Rig(state=state(notif_enabled=0x61, notif_mask=[True, False] + [False] * 6, single_supported=False), notification_management="automatic")
    await r.start()
    try:
        await r.rt.poll_now()
        sent = {q[0] for q in r.sim.requests}
        assert not sent & {0x20, 0x23, 0x6A, 0x61, 0x62, 0xE4, 0xE0, 0xE3, 0x2B, 0x2A, 0x24, 0xED}
        assert r.sim.writes == []
    finally:
        await r.stop()


async def test_enabled_whole_mode_without_a_reported_mask_is_unknown_and_never_a_verified_configuration():
    for policy in ("preserve", "automatic"):
        r = Rig(state=state(notif_enabled=0x61), inputs=GEST, notification_management=policy)
        r.sim.response_override[0x11] = b"\x61"  # enabled, format 97, NO mask byte (manual: mask optional; unobserved)
        await r.start()
        try:
            n = r.rt.state.notif
            assert n.whole == "unknown" and n.error == "read_failed" and not n.verified
            assert not n.configured_inputs  # not "all inputs", not "none verified as configured": unknown coverage
            assert r.sim.notif_writes == []  # ambiguity never triggers a configuration write, even under automatic
        finally:
            await r.stop()
