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
