"""Rolling-rate overflow/recovery state in the existing redacted HA diagnostics (per counter channel, no entities)."""

import json

import pytest

from custom_components.quido_spinel import runtime as rtmod
from custom_components.quido_spinel.diagnostics import async_get_config_entry_diagnostics
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_counter_edge_ha import FP
from tests.tcp_simulator import QuidoSim

OPTS = {"inputs": {"3": {"profile": "counter", "unit_kind": "energy", "coefficient": 2000.0, "max_rate_hz": 1000, "generation": 1}}}


class FakeTime:
    now = 50_000.0

    def mono(self):
        return self.now

    def wall(self):
        return 1_800_000_000.0 + self.now


@pytest.fixture
def clock(monkeypatch):
    ft = FakeTime()
    real_init = rtmod.DeviceRuntime.__init__

    def init(self, *args, **kwargs):
        kwargs.setdefault("wall", ft.wall)
        kwargs.setdefault("mono", ft.mono)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(rtmod.DeviceRuntime, "__init__", init)
    return ft


def rate_diag(diag, ch="3"):
    return (diag["counters"].get(ch) or {}).get("rate")


async def test_overflow_failed_read_and_recovery_are_visible_in_redacted_diagnostics(hass, clock):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        window = rt.cfg.inputs[3].counter.rate_window_s
        d0 = await async_get_config_entry_diagnostics(hass, entry)
        assert rate_diag(d0) == {"window_s": window, "phase": "warmup", "overflows": 0, "recovering": False}

        cap = 2 * -(-window // rt.cfg.counter_poll_interval) + 2
        for _ in range(int(cap) + 1):  # one increase-read more than the bound, one read per second
            clock.now += 1.0
            st.uptime += 1
            st.counters[2] += 1
            await rt._read_counters()
        d1 = await async_get_config_entry_diagnostics(hass, entry)
        assert rate_diag(d1) == {"window_s": window, "phase": "recovering", "overflows": 1, "recovering": True}
        assert rt.state.counters[3].rate_pps is None
        total = rt.state.counters[3].total_pulses

        sim.drop_next = rtmod.READ_RETRIES + 1  # a failed read keeps the lock (a hole never releases it)
        clock.now += 1.0
        st.uptime += 1
        await rt._read_counters()
        d2 = await async_get_config_entry_diagnostics(hass, entry)
        assert rate_diag(d2)["recovering"] is True and rate_diag(d2)["overflows"] == 1

        for _ in range(int(window // 5) + 2):  # a clean window after the new baseline releases it
            clock.now += 5.0
            st.uptime += 5
            await rt._read_counters()
        d3 = await async_get_config_entry_diagnostics(hass, entry)
        assert rate_diag(d3) == {"window_s": window, "phase": "ok", "overflows": 1, "recovering": False}
        assert rt.state.counters[3].total_pulses == total  # energy untouched by the estimator state

        text = json.dumps([d0, d1, d2, d3])  # JSON serialisable and redacted
        for secret in ("127.0.0.1", str(sim.port) + '"', FP):
            assert secret not in text, secret
        assert sim.writes == [] and sim.counter_writes == []
    finally:
        await sim.stop()


OPTS2 = {
    "inputs": {
        "3": {**OPTS["inputs"]["3"], "rate_window_s": 60},
        "4": {**OPTS["inputs"]["3"], "rate_window_s": 120},
    }
}


def phases(diag):
    return {ch: (diag["counters"][ch]["rate"]["phase"], diag["counters"][ch]["rate"]["overflows"]) for ch in ("3", "4")}


async def test_child_disable_enable_refreshes_the_live_view_per_channel_without_touching_the_other(hass, clock):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS2)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        for _ in range(13):  # 65 s of reads, one count in the first: channel 3 covered, channel 4 still warming up
            clock.now += 5.0
            if _ == 0:
                st.counters[2] += 1
            await rt._read_counters()
        d = await async_get_config_entry_diagnostics(hass, entry)
        assert phases(d) == {"3": ("ok", 0), "4": ("warmup", 0)}
        total, unit_total = rt.state.counters[3].total_pulses, rt.state.counters[3].unit_total
        pps4 = rt.state.counters[4].rate_pps

        rt.set_input_enabled(3, False)  # what the device-registry lifecycle handler calls
        d = await async_get_config_entry_diagnostics(hass, entry)
        assert phases(d) == {"3": ("none", 0), "4": ("warmup", 0)}
        assert rt.state.counters[3].rate_pps is None and rt.state.counters[4].rate_pps == pps4
        assert (rt.state.counters[3].total_pulses, rt.state.counters[3].unit_total) == (total, unit_total)
        assert d["counters"]["3"]["rate"] == {"window_s": 60, "phase": "none", "overflows": 0, "recovering": False}

        rt.set_input_enabled(3, True)
        d = await async_get_config_entry_diagnostics(hass, entry)
        assert phases(d)["3"] == ("none", 0)  # a fresh baseline is needed
        clock.now += 5.0
        await rt._read_counters()
        d = await async_get_config_entry_diagnostics(hass, entry)
        assert phases(d)["3"] == ("warmup", 0)
        json.dumps(d, allow_nan=False)
        assert sim.writes == [] and sim.counter_writes == []
    finally:
        await sim.stop()


async def test_disable_keeps_the_overflow_lock_visible_and_reload_clears_it_keeping_totals(hass, clock):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS2)
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        for _ in range(28):
            clock.now += 0.5
            st.counters[2] += 1
            await rt._read_counters()
        assert phases(await async_get_config_entry_diagnostics(hass, entry))["3"] == ("recovering", 1)
        rt.set_input_enabled(3, False)
        d = await async_get_config_entry_diagnostics(hass, entry)
        assert d["counters"]["3"]["rate"] == {"window_s": 60, "phase": "recovering", "overflows": 1, "recovering": True}
        total = rt.state.counters[3].total_pulses
        assert await hass.config_entries.async_reload(entry.entry_id)  # restart clears the estimator, not the ledger
        await hass.async_block_till_done(wait_background_tasks=True)
        rt2 = entry.runtime_data.runtime
        d = await async_get_config_entry_diagnostics(hass, entry)
        assert phases(d)["3"] == ("warmup", 0) and rt2.state.counters[3].total_pulses == total
        assert sim.counter_writes == []
    finally:
        await sim.stop()


async def _two_channel_entry(hass, sim):
    opts = {"inputs": {str(ch): {**OPTS["inputs"]["3"], "rate_window_s": 60} for ch in (3, 4)}}
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), opts)
    assert await setup_entry(hass, entry)
    return entry


async def _registry_disable_enable(hass, entry, rt, ch):
    from homeassistant.helpers import device_registry as dr

    from tests.ha.harness import wait_for
    from tests.ha.test_entities import child

    device, registry = child(hass, entry, "input", ch), dr.async_get(hass)
    registry.async_update_child_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await wait_for(lambda: ch in rt._disabled_inputs)
    boots = rt.stats.bootstraps
    registry.async_update_child_device(device.id, disabled_by=None)  # the re-enable triggers a rebootstrap
    await wait_for(lambda: rt.stats.bootstraps > boots and rt.state.ready, timeout=5)


async def _read(rt, clock, st, dt, count=False):
    clock.now += dt
    if count:
        st.counters[2] += 1
        st.counters[3] += 1
    await rt._read_counters()


async def test_rebootstrap_after_registry_reenable_keeps_every_overflow_lock_until_a_clean_window(hass, clock):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = await _two_channel_entry(hass, sim)
        rt = entry.runtime_data.runtime
        for _ in range(27):
            await _read(rt, clock, st, 0.5, True)
        assert all(rt.state.counters[ch].rate_info[3] for ch in (3, 4))
        await _registry_disable_enable(hass, entry, rt, 3)
        await _read(rt, clock, st, 5.0, True)  # a pulse after the rebootstrap baseline
        d = await async_get_config_entry_diagnostics(hass, entry)
        for ch in (3, 4):  # the lock of the re-enabled AND of the unrelated channel survive
            assert rt.state.counters[ch].rate_pps is None, ch
            assert d["counters"][str(ch)]["rate"] == {"window_s": 60, "phase": "recovering", "overflows": 1, "recovering": True}
        total = rt.state.counters[3].total_pulses

        for _ in range(5):
            await _read(rt, clock, st, 5.0)
        sim.drop_next = rtmod.READ_RETRIES + 1  # repeated failure: still locked, a new clean window is needed
        await _read(rt, clock, st, 5.0)
        for _ in range(12):  # the first read after the failure is the baseline; 55 s later: not clean yet
            await _read(rt, clock, st, 5.0)
        assert all(rt.state.counters[ch].rate_pps is None and rt.state.counters[ch].rate_info[3] for ch in (3, 4))
        await _read(rt, clock, st, 5.0)  # a complete clean W (60 s) after that baseline: released
        d = await async_get_config_entry_diagnostics(hass, entry)
        for ch in (3, 4):
            assert d["counters"][str(ch)]["rate"] == {"window_s": 60, "phase": "ok", "overflows": 1, "recovering": False}
            assert rt.state.counters[ch].rate_pps == 0.0
        assert rt.state.counters[3].total_pulses == total
        assert sim.counter_writes == [] and sim.writes == []
    finally:
        await sim.stop()


async def test_rebootstrap_without_overflow_is_unaffected_and_shows_the_rate_after_a_pulse(hass, clock):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = await _two_channel_entry(hass, sim)
        rt = entry.runtime_data.runtime
        for _ in range(3):
            await _read(rt, clock, st, 5.0)
        await _registry_disable_enable(hass, entry, rt, 3)
        await _read(rt, clock, st, 5.0, True)
        for ch in (3, 4):
            assert rt.state.counters[ch].rate_pps == pytest.approx(1 / 5), ch
            assert rt.state.counters[ch].rate_info[2:] == (0, False)
    finally:
        await sim.stop()


@pytest.mark.parametrize("failures", [1, 2])
async def test_failed_counter_mode_read_during_rebootstrap_never_drops_the_overflow_locks(hass, clock, failures):
    from custom_components.quido_spinel.protocol import messages as msg
    from tests.ha.harness import wait_for

    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        entry = await _two_channel_entry(hass, sim)
        rt = entry.runtime_data.runtime
        for _ in range(27):
            await _read(rt, clock, st, 0.5, True)
        assert all(rt.state.counters[ch].rate_info[3] for ch in (3, 4))
        total = rt.state.counters[3].total_pulses

        original, left = rt._read, {"n": failures}

        async def flaky(req, priority=7):
            if req.inst == msg.INST_COUNTER_MODE_READ and left["n"] > 0:
                left["n"] -= 1
                raise rtmod.RequestTimeout("injected counter mode read failure")
            return await original(req, priority)

        rt._read = flaky
        await _registry_disable_enable(hass, entry, rt, 3)  # first rebootstrap hits the failed mode read
        for _ in range(failures - 1):  # repeated failed bootstraps
            boots = rt.stats.bootstraps
            rt._trigger_rebootstrap()
            await wait_for(lambda: rt.stats.bootstraps > boots and rt.state.ready, timeout=5)
        assert left["n"] == 0 and not rt._trackers  # no estimator at all while the mode read failed: nothing published
        boots = rt.stats.bootstraps
        rt._trigger_rebootstrap()  # the successful one
        await wait_for(lambda: rt.stats.bootstraps > boots and rt.state.ready and {3, 4} <= set(rt._trackers), timeout=5)

        await _read(rt, clock, st, 5.0, True)  # a pulse right after the fresh baseline
        d = await async_get_config_entry_diagnostics(hass, entry)
        for ch in (3, 4):
            assert rt.state.counters[ch].rate_pps is None, ch
            assert d["counters"][str(ch)]["rate"] == {"window_s": 60, "phase": "recovering", "overflows": 1, "recovering": True}
        for _ in range(10):  # 55 s after the baseline: not yet clean
            await _read(rt, clock, st, 5.0)
        assert all(rt.state.counters[ch].rate_pps is None and rt.state.counters[ch].rate_info[3] for ch in (3, 4))
        await _read(rt, clock, st, 5.0)  # exactly one clean W after the baseline
        d = await async_get_config_entry_diagnostics(hass, entry)
        for ch in (3, 4):
            assert d["counters"][str(ch)]["rate"] == {"window_s": 60, "phase": "ok", "overflows": 1, "recovering": False}
            assert rt.state.counters[ch].rate_pps == pytest.approx(1 / 60)
        assert rt.state.counters[3].total_pulses == total + 1
        assert sim.writes == [] and sim.counter_writes == []
    finally:
        await sim.stop()
