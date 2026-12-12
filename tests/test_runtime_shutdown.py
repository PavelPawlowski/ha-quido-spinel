"""Fix03: the synchronous shutdown gate of the runtime (loopback simulator only).

After ``begin_shutdown()`` returns (no await in between) nothing new may start: no output / configuration write,
no bootstrap after a raced connect, no restart. Bytes already handed to the socket cannot be revoked; the tests
only claim what is checkable: no NEW request is written after the gate.
"""

import asyncio
import time

import pytest

from custom_components.quido_spinel.controller import CommandRejected
from tests.test_runtime import Rig
from tests.test_runtime_counter_edge import cfg, seeded, state


async def test_gate_is_synchronous_and_rejects_every_command_without_a_write():
    r = Rig()
    await r.start()
    try:
        before = list(r.sim.requests)
        r.rt.begin_shutdown()  # no await: effective immediately
        assert r.rt._stopping and r.rt._shutdown
        with pytest.raises(CommandRejected):
            await r.rt.controller.command(1, True)
        with pytest.raises(CommandRejected):
            await r.rt.controller.pulse(1)
        await asyncio.sleep(0.2)
        assert r.sim.writes == [] and r.sim.requests[: len(before)] == before
        assert len(r.sim.requests) == len(before)  # no polling either
    finally:
        await r.stop()


async def test_a_command_queued_behind_an_in_flight_request_is_not_started_after_the_gate():
    r = Rig()
    await r.start()
    try:
        r.sim.delay = 0.3
        first = asyncio.create_task(r.rt.controller.command(1, True))
        await r.wait(lambda: any(q[0] == 0x20 for q in r.sim.requests))  # the first one is handed to the socket
        second = asyncio.create_task(r.rt.controller.pulse(1))
        await asyncio.sleep(0.02)
        r.rt.begin_shutdown()
        await asyncio.gather(first, second, return_exceptions=True)
        assert [q[0] for q in r.sim.requests].count(0x23) == 0  # the queued pulse never reached the wire
        assert [q[0] for q in r.sim.requests].count(0x20) <= 1  # at most the one already handed off
    finally:
        await r.stop()


async def test_shutdown_racing_the_connect_does_not_bootstrap_or_write_configuration():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "falling"), data=seeded())
    await r.start(wait=False)
    real = r.rt._conn.connect

    async def connect_then_shutdown():
        await real()
        r.rt.begin_shutdown()  # the signal lands right after the socket is up

    r.rt._conn.connect = connect_then_shutdown
    try:
        await asyncio.sleep(0.5)
        assert r.sim.counter_writes == [] and r.sim.notif_writes == [] and r.sim.writes == []
        assert not r.rt.state.ready
    finally:
        await r.stop()


async def test_counter_edge_write_is_not_started_after_the_gate():
    r = Rig(state=state(mode=0b01), inputs=cfg("managed", "falling"), data=seeded())
    await r.start(wait=False)
    r.rt.begin_shutdown()
    try:
        await asyncio.sleep(0.4)
        assert r.sim.counter_writes == []
        await r.rt.retry_counter_edge(3)  # explicit Repairs retry after the gate: still no write
        assert r.sim.counter_writes == []
    finally:
        await r.stop()


async def test_the_runtime_cannot_be_restarted_or_resumed_after_shutdown():
    r = Rig()
    await r.start()
    try:
        r.rt.begin_shutdown()
        await r.rt.stop()
        n = len(r.sim.requests)
        await r.rt.resume()
        await r.rt.start()
        await asyncio.sleep(0.3)
        assert len(r.sim.requests) == n and r.rt._stopping
        with pytest.raises(CommandRejected):
            await r.rt.controller.command(1, True)
    finally:
        await r.stop()


async def test_stop_after_the_gate_does_not_wait_for_a_hung_device():
    r = Rig()
    await r.start()
    try:
        r.sim.delay = 30  # the device never answers
        asyncio.create_task(r.rt.controller.command(1, True))
        await asyncio.sleep(0.05)
        r.rt.begin_shutdown()
        t = time.monotonic()
        await asyncio.wait_for(r.rt.stop(), 3)
        assert time.monotonic() - t < 2
    finally:
        r.sim.delay = 0
        await r.stop()
