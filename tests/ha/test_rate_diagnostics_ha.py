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
