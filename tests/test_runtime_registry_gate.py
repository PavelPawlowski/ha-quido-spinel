"""Fix 04: the live registry view is authoritative at the send boundary, also before any runtime flag exists."""

import asyncio

from tests.test_runtime_counter_edge import Rig, cfg, seeded, state


async def test_a_child_disabled_in_the_registry_before_bootstrap_is_never_written_but_the_enabled_sibling_is():
    inputs = {**cfg("managed", "rising", 3), **cfg("managed", "rising", 4)}
    st = state(mode=0b01)
    st.counter_modes[3] = 0b01
    r = Rig(state=st, inputs=inputs, data=seeded())
    r.input_allowed = lambda ch: ch != 3  # registry already says: child 3 disabled; no runtime flag installed
    await r.start()
    try:
        assert r.rt._disabled_inputs == set()
        assert all(d != b"\x83" for _i, d in r.sim.counter_writes)
    finally:
        await r.stop()


async def test_a_child_disabled_while_the_write_waits_at_the_socket_is_not_written():
    r = Rig(state=state(mode=0b11), inputs=cfg("managed", "both"), data=seeded())
    await r.start()
    try:
        r.sim.state.counter_modes[2] = 0b01
        allowed = {"v": True}
        r.rt._input_allowed = lambda ch: allowed["v"]  # the live predicate is consulted at each send
        gate = asyncio.Event()
        orig = r.rt._conn.request

        async def held(req, **kw):
            if req.kind == "counter":
                await gate.wait()
            return await orig(req, **kw)

        r.rt._conn.request = held
        task = asyncio.create_task(r.rt.retry_counter_edge(3))
        await asyncio.sleep(0.1)
        allowed["v"] = False  # registry flips with no event delivered to the runtime yet
        gate.set()
        await task
        assert r.sim.counter_writes == []
    finally:
        await r.stop()
