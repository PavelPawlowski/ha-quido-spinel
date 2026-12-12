"""Fix cycle 01: executed check that the integration never blocks the event loop thread.

Scope: integration setup, poll cycle, commands, notifications, counter action and unload driven against the
loopback simulator. Core's own startup is not inspected. Blocking primitives are wrapped; a call made on the
loop thread from a frame inside ``custom_components/quido_spinel`` fails the test. A ticker task bounds the loop stall (< 250 ms).
"""

import asyncio
import builtins
import os
import socket
import sys
import threading
import time

import pytest

from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

MARK = "custom_components/quido_spinel"


def _ours() -> bool:
    f = sys._getframe(1)  # no linecache/os.stat: the detector must not trigger itself
    ours = False
    while f is not None:
        name = f.f_code.co_filename
        if "importlib" in name:  # module import machinery (the first import of a platform) is not our I/O
            return False
        ours = ours or MARK in name
        f = f.f_back
    return ours


async def test_integration_does_no_blocking_calls_on_the_event_loop(hass, monkeypatch):
    loop_thread = threading.get_ident()
    hits: list[str] = []

    def wrap(obj, name):
        orig = getattr(obj, name)

        def guarded(*a, **k):
            sock_nonblocking = obj is socket.socket and a and a[0].gettimeout() == 0  # asyncio's own sockets
            if threading.get_ident() == loop_thread and not sock_nonblocking and _ours():
                fr, chain = sys._getframe(1), []
                while fr is not None and len(chain) < 8:
                    chain.append(f"{fr.f_code.co_filename.rsplit('/', 1)[-1]}:{fr.f_lineno}:{fr.f_code.co_name}")
                    fr = fr.f_back
                hits.append(f"{getattr(obj, '__name__', obj)}.{name} <- " + " <- ".join(chain))
            return orig(*a, **k)

        monkeypatch.setattr(obj, name, guarded)

    wrap(time, "sleep")
    wrap(builtins, "open")
    wrap(os, "stat")
    wrap(os, "listdir")
    wrap(os, "replace")
    wrap(socket.socket, "connect")
    wrap(socket.socket, "recv")
    wrap(socket.socket, "send")
    wrap(socket, "create_connection")
    wrap(socket, "getaddrinfo")

    lag = {"max": 0.0, "stop": False}

    async def ticker():  # event-loop responsiveness probe (debug mode itself would stat files)
        loop = asyncio.get_running_loop()
        while not lag["stop"]:
            t0 = loop.time()
            await asyncio.sleep(0.01)
            lag["max"] = max(lag["max"], loop.time() - t0 - 0.01)

    tick = asyncio.create_task(ticker())

    st = make_state(therm=1)
    sim = await QuidoSim(st).start()
    try:
        opts = {
            "inputs": {"2": {"profile": "gestures"}, "3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000}},
            "outputs": {"2": {"type": "button"}},
        }
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (8, 8, 1), opts)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        await rt.poll_now()
        await hass.services.async_call("switch", "turn_on", {"entity_id": eid(hass, "switch", "output", 1, "control")}, blocking=True)
        await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
        await sim.notify_single(2, True)
        await sim.notify_single(2, False)
        await asyncio.sleep(0.2)
        await rt.counter_action(3, "adjust", 5.0, "nb1")
        await hass.config_entries.async_unload(entry.entry_id)
    finally:
        await sim.stop()
    assert not hits, "blocking calls on the loop thread from the integration:\n" + "\n".join(sorted(set(hits))[:5])
    lag["stop"] = True
    await tick
    assert lag["max"] < 0.25, f"event loop stalled for {lag['max']:.3f}s"


def test_the_detector_itself_detects_a_blocking_call(monkeypatch):
    """Guard against a vacuous check: a wrapped sleep issued from a frame under the marker is flagged."""
    seen = []
    orig = time.sleep

    def guarded(*a, **k):
        if _ours():
            seen.append(1)
        return orig(*a, **k)

    monkeypatch.setattr(time, "sleep", guarded)
    fake_frame_ns = {"__name__": "x"}
    code = compile("import time\ntime.sleep(0)", f"/x/{MARK}/fake.py", "exec")
    exec(code, fake_frame_ns)
    assert seen
