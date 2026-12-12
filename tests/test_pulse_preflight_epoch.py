"""Fix01 (independent QA F1): the default ``wait`` preflight (0x30 + 0x33) is ONE piece of evidence for ONE session.
A connection/identity/mode/lifecycle change between the two reads, or between the last response and the socket handoff,
voids it: the press is refused (nothing sent, nothing stored), never an automatic pulse. ``restart`` has no preflight."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected
from tests.pulse_env import Env


def pulses(e):
    return [c for c in e.link.calls if c[0] == "pulse"]


def after(e, name, action):
    """Run ``action`` right after the real link call ``name`` returned its (valid-looking) response."""
    orig = getattr(e.link, name)

    async def wrapped(*a, **k):
        res = await orig(*a, **k)
        action()
        return res

    setattr(e.link, name, wrapped)


def before_send(e, action):
    orig = e.link.start_pulse

    async def wrapped(*a, **k):
        action()  # between the last response and the socket
        return await orig(*a, **k)

    e.link.start_pulse = wrapped


async def refused(e, reasons=("unverified",)):
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(2)
    assert rej.value.reason in reasons, rej.value.reason
    assert pulses(e) == [] and not [c for c in e.link.calls if c[0] == "set"]  # 0x23 = 0, 0x20 = 0
    assert e.ctrl.view(2).guard_state == "none" and e.ctrl._pulses == {}
    assert e.pulse_saves() == 0


def bump(e):
    e.link.epoch += 1  # reconnect


@pytest.mark.parametrize("hook", ["read_outputs", "read_pulse"])
async def test_connection_change_between_the_preflight_reads_or_after_the_last_response_is_refused(hook):
    e = await Env().start()
    after(e, hook, lambda: bump(e))
    await refused(e)


async def test_connection_change_after_the_last_response_before_the_socket_is_refused():
    e = await Env().start()
    before_send(e, lambda: bump(e))
    await refused(e)


async def test_the_same_holds_with_0x33_unsupported_ack02_fallback():
    for where in ("read_outputs", "send"):
        e = await Env().start()
        e.link.pulse_supported = False
        if where == "send":
            before_send(e, lambda e=e: bump(e))
        else:
            after(e, "read_outputs", lambda e=e: bump(e))
        await refused(e)


async def test_a_reidentification_between_the_reads_voids_the_evidence_even_when_ending_online_and_verified():
    e = await Env().start()

    def reidentify():
        e.link.identity_ok = False
        e.link.identity_ok = True  # online + identity_ok at the end does NOT prove the same session

    after(e, "read_outputs", reidentify)
    await refused(e)


async def test_identity_lost_between_the_last_response_and_the_socket_is_refused():
    e = await Env().start()
    before_send(e, lambda: setattr(e.link, "identity_ok", False))
    await refused(e, ("unverified", "offline", "identity"))


async def test_the_send_precondition_the_transport_evaluates_at_the_handoff_is_false_after_offline_or_a_new_session():
    """The transport evaluates SEND_GUARD synchronously right before the bytes reach the socket; it must be False then."""
    from custom_components.quido_spinel.controller import SEND_GUARD

    for change in ("offline", "epoch"):
        e = await Env().start()
        seen = {}
        orig = e.link.start_pulse

        async def probe(*a, e=e, change=change, seen=seen, orig=orig, **k):
            if change == "offline":
                e.link.online = False
            else:
                bump(e)
            seen["ok"] = SEND_GUARD.get()()
            raise_cancel = not seen["ok"]
            if raise_cancel:
                from custom_components.quido_spinel.protocol.tcp import SendCancelled

                raise SendCancelled("no")
            return await orig(*a, **k)

        e.link.start_pulse = probe
        with pytest.raises(CommandRejected):
            await e.ctrl.pulse(2)
        assert seen["ok"] is False and pulses(e) == [] and e.ctrl._pulses == {}


@pytest.mark.parametrize("hook,when", [("read_outputs", "reads"), ("read_pulse", "reads"), (None, "send")])
async def test_mode_epoch_or_type_change_during_or_after_the_preflight_is_refused(hook, when):
    for change in ("epoch", "type"):
        e = await Env().start()

        def act(e=e, change=change):
            if change == "epoch":
                e.cfg[2].mode_epoch += 1
            else:
                e.cfg[2].type = "switch"

        after(e, hook, act) if hook else before_send(e, act)
        await refused(e, ("mode", "unverified"))


@pytest.mark.parametrize("hook", ["read_outputs", "read_pulse", None])
async def test_disable_then_reenable_during_or_after_the_preflight_is_refused(hook):
    e = await Env().start()

    def cycle():
        e.ctrl.set_enabled(2, False)
        e.ctrl.set_enabled(2, True)

    after(e, hook, cycle) if hook else before_send(e, cycle)
    await refused(e, ("disabled", "needs_bootstrap", "unverified", "offline", "closed"))


async def test_shutdown_after_the_last_response_sends_nothing():
    e = await Env().start()
    before_send(e, e.ctrl.begin_shutdown)
    await refused(e, ("closed", "unverified", "offline"))


async def test_same_session_succeeds_and_a_user_retry_after_a_refusal_works_with_fresh_evidence():
    e = await Env().start()
    orig = e.link.read_pulse
    state = {"once": True}

    async def hop(ch):
        res = await orig(ch)
        if state["once"]:
            state["once"] = False
            bump(e)
        return res

    e.link.read_pulse = hop
    await refused(e)
    marker = len(e.link.calls)
    await e.sched.advance(60)
    assert len(e.link.calls) == marker  # nothing retried automatically
    await e.ctrl.pulse(2)  # the explicit second press: fresh 0x30 + 0x33 on the stable session
    assert [c[0] for c in e.link.calls[marker:]][:3] == ["read", "read_pulse", "pulse"] and len(pulses(e)) == 1
    assert e.pulse_saves() == 0


async def test_malformed_0x33_still_refuses_and_concurrent_press_is_still_a_plain_wait():
    from custom_components.quido_spinel.protocol.tcp import InvalidResponse

    e = await Env().start()
    e.link.pulse_error = InvalidResponse("garbled")
    await refused(e)
    e2 = await Env().start()
    gate = asyncio.Event()
    orig = e2.link.read_outputs

    async def held():
        await gate.wait()
        return await orig()

    e2.link.read_outputs = held
    first = asyncio.ensure_future(e2.ctrl.pulse(2))
    await e2.sched.settle()
    with pytest.raises(CommandRejected) as rej:
        await e2.ctrl.pulse(2)
    assert rej.value.reason == "in_progress"
    gate.set()
    await first
    assert len(pulses(e2)) == 1


async def test_restart_mode_has_no_preflight_and_is_unchanged_by_a_connection_change():
    e = await Env(mode="restart").start()
    marker = len(e.link.calls)
    before_send(e, lambda: bump(e))  # an explicit restart press is an intentional overwrite on whatever session is current
    await e.ctrl.pulse(2)
    assert len(pulses(e)) == 1 and not [c for c in e.link.calls[marker:] if c[0] in ("read", "read_pulse")]
    assert not [c for c in e.link.calls if c[0] == "set"]


async def test_a_mode_epoch_change_voids_a_restart_press_too():
    e = await Env(mode="restart").start()
    before_send(e, lambda: setattr(e.cfg[2], "mode_epoch", e.cfg[2].mode_epoch + 1))
    with pytest.raises(CommandRejected):
        await e.ctrl.pulse(2)
    assert pulses(e) == [] and e.ctrl._pulses == {}
