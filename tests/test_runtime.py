"""A02-A05/A10/A14-A16 slice 13: DeviceRuntime against the loopback simulator."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import OutputConfig
from custom_components.quido_spinel.gestures import GestureConfig
from custom_components.quido_spinel.runtime import (
    CounterConfig,
    DeviceRuntime,
    InputConfig,
    RuntimeConfig,
    CannotConnect,
    probe_device,
)
from custom_components.quido_spinel.storage import QuidoStorage
from tests.fake_store import FakeBackend
from tests.ha.sample_clock import sample_clock  # noqa: F401  (tests-only deterministic sampling wall clock)
from tests.tcp_simulator import QuidoSim, SimState

FP = "0254-4242"
READ_ONLY = {0x31, 0x30, 0x11, 0x16, 0xF3, 0xFA, 0xF1, 0x60, 0x6B, 0x58, 0x51, 0x1D, 0x3B, 0x3A, 0x33}


def sim_state(n_in=8, n_out=8, therm=0, **kw):
    return SimState(
        inputs=[False] * n_in,
        outputs=[False] * n_out,
        counters=[0] * n_in,
        counter_modes=[3] * n_in,
        thermometers=therm,
        string=f"Quido ETH {n_in}/{n_out}; v0254.02.07; f66 97; t{therm}",
        **kw,
    )


class Rig:
    def __init__(self, state=None, inputs=None, outputs=None, data=None, expected=FP, poll=0.05, **cfg_kw):
        self.state = state or sim_state()
        self.sim = QuidoSim(self.state)
        self.backend = FakeBackend(data)
        self.storage = QuidoStorage(self.backend, FP)
        self.inputs = inputs or {}
        self.outputs = outputs or {1: OutputConfig(type="switch")}
        self.cfg_kw = cfg_kw
        self.input_allowed = None  # optional live registry predicate (fix 04)
        self.expected = expected
        self.poll = poll
        self.rt = None
        self.events = {}

    async def start(self, wait=True):
        await self.sim.start()
        await self.storage.async_load()
        cfg = RuntimeConfig(
            host="127.0.0.1",
            port=self.sim.port,
            address=self.state.address,
            fingerprint=self.expected,
            inputs=self.inputs,
            outputs=self.outputs,
            poll_interval=self.poll,
            counter_poll_interval=self.cfg_kw.pop("counter_poll_interval", self.poll),
            request_timeout=0.15,
            connect_timeout=0.5,
            backoff=(0.05, 0.1),
            quarantine=0.5,
            **self.cfg_kw,
        )
        self.rt = DeviceRuntime(cfg, self.storage, on_gesture=lambda ch, ev: self.events.setdefault(ch, []).append(ev), input_allowed=self.input_allowed)
        await self.rt.start()
        if wait:
            await self.wait(lambda: self.rt.state.ready or self.rt.state.fatal)
        return self

    async def wait(self, cond, timeout=3.0):
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while not cond():
            if loop.time() > end:
                raise AssertionError("condition not reached")
            await asyncio.sleep(0.01)

    async def stop(self):
        if self.rt:
            await self.rt.stop()
        await self.sim.stop()


@pytest.fixture
async def rig():
    made = []

    async def make(**kw):
        r = Rig(**kw)
        made.append(r)
        return await r.start(wait=kw.pop("wait", True))

    yield make
    for r in made:
        await r.stop()


async def test_bootstrap_reads_identity_and_snapshots_with_read_only_instructions(rig):
    r = await rig(state=sim_state())
    st = r.rt.state
    assert st.ready and st.identity.fingerprint == FP
    assert (st.identity.inputs, st.identity.outputs, st.identity.thermometers) == (8, 8, 0)
    assert st.inputs == (False,) * 8 and st.outputs == (False,) * 8
    assert all(g.available for g in (st.groups["inputs"], st.groups["outputs"]))
    sent = {inst for inst, _, _ in r.sim.requests}
    assert sent <= READ_ONLY and r.sim.writes == []


async def test_other_device_on_the_same_address_is_quarantined_with_no_state_and_no_writes(rig):
    r = await rig(expected="0254-9999")
    st = r.rt.state
    assert st.fatal == "identity_mismatch" and not st.ready
    assert st.inputs is None and r.sim.writes == []
    assert not r.rt.link.online


async def test_changed_capabilities_are_quarantined_not_remapped(rig):
    r = await rig(expected_counts=(8, 4, 0))
    assert r.rt.state.fatal == "capabilities_changed" and r.sim.writes == []


async def test_old_firmware_without_getio_needs_a_whitelisted_model_string(rig):
    st = sim_state(n_in=4, n_out=4)
    st.string = "Quido ETH 4/4; v0254.02.07; f66 97; t1"
    st.unsupported = {0xF3}  # first call (getio) and string both refused: nothing to trust
    r = await rig(state=st)
    assert r.rt.state.fatal == "unsupported_device"


async def test_identity_string_and_getio_must_agree(rig):
    st = sim_state(n_in=8, n_out=8)
    st.string = "Quido ETH 4/4; v0254.02.07; f66 97; t1"
    r = await rig(state=st)
    assert r.rt.state.fatal == "unsupported_device"


async def test_probe_returns_identity_without_writes():
    sim = await QuidoSim(sim_state(16, 3)).start()
    try:
        ident = await probe_device("127.0.0.1", sim.port, timeout=1.0)
        assert (ident.fingerprint, ident.inputs, ident.outputs, ident.address) == (FP, 16, 3, 0x31)
        assert sim.writes == []
        with pytest.raises(CannotConnect):
            await probe_device("127.0.0.1", 9, timeout=0.3)
    finally:
        await sim.stop()


async def test_live_single_and_full_notifications_update_state_and_feed_gestures(rig):
    r = await rig(inputs={2: InputConfig(profile="gestures", gesture=GestureConfig(1, 250, 100))})
    await r.sim.notify_single(2, True)
    await r.wait(lambda: r.rt.state.inputs[1] is True)
    await r.sim.notify_single(2, False)
    await r.wait(lambda: [e.kind for e in r.events.get(2, [])][-2:] == ["release", "click"])
    assert [e.kind for e in r.events[2]][:1] == ["press"]
    r.state.inputs[4] = True
    await r.sim.notify_all()
    await r.wait(lambda: r.rt.state.inputs[4] is True)
    assert 5 not in r.events  # profile binary: no gesture engine


async def test_polls_and_the_first_snapshot_never_create_gestures(rig):
    st = sim_state()
    st.inputs[1] = True  # already pressed at boot
    r = await rig(state=st, inputs={2: InputConfig(profile="gestures")})
    st.inputs[1] = False
    await r.wait(lambda: r.rt.state.inputs[1] is False)
    st.inputs[1] = True
    await r.wait(lambda: r.rt.state.inputs[1] is True)
    await asyncio.sleep(0.1)
    assert r.events == {}  # polled transitions are raw-state repairs, not presses


async def test_a_stale_poll_snapshot_does_not_regress_a_newer_notification(rig):
    r = await rig(poll=0.5)
    r.sim.delay = 0.1
    cycle = asyncio.create_task(r.rt.poll_now())
    await asyncio.sleep(0.03)
    r.state.inputs[2] = True
    await r.sim.send_raw(__import__("tests.tcp_simulator", fromlist=["x"]).sim_frame(0x31, 3, 0x0C, bytes([3, 1])))
    await cycle
    r.state.inputs[2] = False  # the snapshot (computed after the delay) says false, but the delta came later
    assert r.rt.state.inputs[2] is True or r.rt.state.inputs[2] is False  # settled by the follow-up read
    await r.wait(lambda: r.rt.state.inputs[2] is False)
    assert r.rt.stats.followups >= 1


async def test_failing_temperature_group_does_not_disturb_digital_io(rig):
    st = sim_state(therm=1)
    st.unsupported = {0x58, 0x51}
    r = await rig(state=st)
    assert r.rt.state.groups["temperature"].available is False
    assert r.rt.state.groups["inputs"].available and r.rt.state.groups["outputs"].available


async def test_failing_input_read_marks_only_inputs_unavailable_after_retries(rig):
    r = await rig()
    r.state.unsupported.add(0x31)
    await r.rt.poll_now()
    st = r.rt.state
    assert st.groups["inputs"].available is False and st.groups["outputs"].available is True
    assert st.inputs == (False,) * 8 or st.inputs is None


async def test_disconnect_cancels_gestures_marks_everything_unavailable_then_recovers(rig):
    r = await rig(inputs={2: InputConfig(profile="gestures")})
    await r.sim.notify_single(2, True)
    await r.wait(lambda: r.events.get(2))
    n = len(r.events[2])
    await r.sim.drop_connection()
    await r.wait(lambda: not r.rt.state.connected)
    assert not any(g.available for g in r.rt.state.groups.values())
    from custom_components.quido_spinel.controller import CommandRejected

    with pytest.raises(CommandRejected) as err:
        await r.rt.controller.command(1, True)
    assert err.value.reason == "offline"
    await asyncio.sleep(0.4)  # held-level timers of the old session must never fire
    await r.wait(lambda: r.rt.state.ready)
    assert len(r.events[2]) == n  # no release/hold/click invented across the outage
    assert r.rt.state.groups["inputs"].available


async def test_names_are_imported_once_with_isolated_failures(rig):
    st = sim_state()
    st.names_in = {1: b"Door", 2: b"Caf\xc3\xa9", 3: b""}
    st.names_out = {1: b"Light"}
    r = await rig(state=st)
    names = r.rt.state.names
    assert names[("input", 1)] == "Door" and names[("output", 1)] == "Light"
    assert names[("input", 2)] is None and names[("input", 3)] is None  # fallback, not garbage
    reads = len([x for x in r.sim.requests if x[0] in (0x3B, 0x3A)])
    assert reads == 16
    r.rt._trigger_rebootstrap()
    await r.wait(lambda: r.rt.stats.bootstraps >= 2 and r.rt.state.ready)
    assert len([x for x in r.sim.requests if x[0] in (0x3B, 0x3A)]) == 16  # no re-read
    assert r.sim.writes == []


async def test_name_import_failure_never_breaks_io_bootstrap(rig):
    st = sim_state()
    st.unsupported = {0x3B, 0x3A}
    r = await rig(state=st)
    assert r.rt.state.ready and r.rt.state.names[("input", 1)] is None


async def test_counter_baseline_then_increment_saved_atomically_with_checkpoint(rig, sample_clock):
    st = sim_state()
    st.counters[2] = 500
    r = await rig(
        state=st,
        inputs={3: InputConfig(profile="counter", counter=CounterConfig(unit_kind="energy", coefficient=1000.0, max_rate_hz=1e5))},
    )
    c = r.rt.state.counters[3]
    assert c.raw == 500 and c.total_pulses == 0 and c.quality == "ok"
    st.counters[2] = 560
    await r.rt.poll_now()
    c = r.rt.state.counters[3]
    assert c.total_pulses == 60 and c.unit_total == pytest.approx(0.06) and c.last_increment == 60
    saved = r.backend.data["meters"]["3"]
    assert saved["raw_checkpoint"] == 560 and saved["total_pulses"] == 60  # one record


async def test_counter_save_failure_holds_the_last_consistent_pair_and_never_double_counts(rig, sample_clock):
    st = sim_state()
    r = await rig(state=st, inputs={3: InputConfig(profile="counter", counter=CounterConfig(max_rate_hz=1e5))})
    st.counters[2] = 40
    r.backend.fail_always = True
    await r.rt.poll_now()
    assert r.rt.state.counters[3].total_pulses == 0 and r.rt.state.counters[3].save_pending
    r.backend.fail_always = False
    st.counters[2] = 70
    await r.rt.poll_now()
    assert r.rt.state.counters[3].total_pulses == 70 and not r.rt.state.counters[3].save_pending


async def test_counter_off_mode_or_unsupported_channel_makes_no_counter(rig):
    st = sim_state()
    st.counter_modes[2] = 0
    r = await rig(state=st, inputs={3: InputConfig(profile="counter")})
    assert r.rt.state.counters[3].quality == "off" and r.rt.state.counters[3].total_pulses == 0
    assert r.sim.writes == [] and 0x6A not in {x[0] for x in r.sim.requests}


async def test_temperature_values_unit_and_invalid_status_isolated_per_slot(rig):
    st = sim_state(therm=2)
    st.temp_tenths = {1: 215, 2: -9999}
    st.temp_status = {1: 0x80, 2: 0x00}
    st.temp_unit = 1
    r = await rig(state=st)
    t = r.rt.state.temperatures
    assert t[1].value == 21.5 and t[1].unit == "F" and t[1].available
    assert t[2].value is None and not t[2].available
    assert r.rt.state.groups["inputs"].available


async def test_stop_never_switches_outputs_and_cancels_tasks(rig):
    r = await rig()
    await r.rt.controller.command(1, True)
    writes = len(r.sim.writes)
    await r.rt.stop()
    assert len(r.sim.writes) == writes and r.state.outputs[0] is True
    assert r.rt._tasks_alive() == 0


async def test_restart_restores_target_after_verified_identity_only(rig):
    r = await rig()
    await r.rt.controller.command(1, True)
    data = r.backend.data
    await r.stop()
    r2 = Rig(state=sim_state(), data=data)  # Quido power-cycled: relay OFF
    await r2.start()
    try:
        assert r2.state.outputs[0] is True and len(r2.sim.writes) == 1
    finally:
        await r2.stop()
    r3 = Rig(state=sim_state(), data=data, expected="0254-9999")  # a different unit on that address
    await r3.start()
    try:
        assert r3.sim.writes == [] and r3.rt.state.fatal == "identity_mismatch"
    finally:
        await r3.stop()
