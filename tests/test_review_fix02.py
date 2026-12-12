"""Review fix 02: the ORIGINAL F4 probes (independent, unmodified in substance) plus the unversioned-gap contract.

The two ``test_failed_profile_boundary_*`` tests are the independent QA reproductions copied without semantic
change (imports adapted only). They use the default counter generation 0 = "no continuity evidence".
"""

import pytest

from custom_components.quido_spinel.metering import MeterLedger
from custom_components.quido_spinel.runtime import CounterConfig, InputConfig
from tests.test_runtime_counter_edge import Rig, cfg, seeded, state
from tests.ha.sample_clock import sample_clock  # noqa: F401  (tests-only deterministic sampling wall clock)


@pytest.mark.asyncio
async def test_failed_profile_boundary_does_not_integrate_away_interval():  # original QA probe
    r = Rig(state=state(mode=3, counter=900), inputs={}, data=seeded())
    r.backend.fail_if = lambda d: (d.get("meters", {}).get("3") or {}).get("baseline_required") is True
    await r.start()
    await r.rt.stop()
    saved = r.backend.data
    await r.sim.stop()
    r2 = Rig(state=state(mode=3, counter=950), inputs=cfg(), data=saved)
    await r2.start()
    try:
        v = r2.rt.state.counters[3]
        assert v.total_pulses == 900 and v.raw == 950
    finally:
        await r2.stop()


@pytest.mark.asyncio
async def test_failed_profile_boundary_at_plausible_rate():  # original QA probe, 5000/s so the stale delta is plausible
    r = Rig(state=state(mode=3, counter=900), inputs={}, data=seeded())
    r.backend.fail_if = lambda d: (d.get("meters", {}).get("3") or {}).get("baseline_required") is True
    await r.start()
    await r.rt.stop()
    saved = r.backend.data
    await r.sim.stop()
    r2 = Rig(state=state(mode=3, counter=950), inputs={3: InputConfig(profile="counter", counter=CounterConfig(max_rate_hz=5000))}, data=saved)
    await r2.start()
    try:
        v = r2.rt.state.counters[3]
        assert v.total_pulses == 900 and v.raw == 950
    finally:
        await r2.stop()


async def test_an_unversioned_reconstruction_keeps_every_total_and_takes_a_gap_baseline(sample_clock):
    r = Rig(state=state(mode=3, counter=950), inputs={3: InputConfig(profile="counter", counter=CounterConfig(max_rate_hz=5000))}, data=seeded())
    await r.start()
    try:
        v = r.rt.state.counters[3]
        assert (v.total_pulses, v.raw, v.reason, v.quality) == (900, 950, "profile", "gap")
        assert v.last_increment is None and v.rate_pps is None
        r.sim.state.counters[2] = 980
        await r.rt.poll_now()
        assert r.rt.state.counters[3].total_pulses == 930  # counting resumes from the fresh baseline
        assert r.sim.counter_writes == [] and r.sim.writes == []  # no hardware action
    finally:
        await r.stop()


async def test_a_positive_matching_generation_is_ordinary_continuity_including_the_offline_delta():
    data = seeded(profile_generation=1)
    r = Rig(state=state(mode=3, counter=950), inputs={3: InputConfig(profile="counter", counter=CounterConfig(max_rate_hz=5000, generation=1))}, data=data)
    await r.start()
    try:
        v = r.rt.state.counters[3]
        assert (v.total_pulses, v.reason, v.quality) == (950, "ok", "ok")  # offline pulses are legitimate, not rebaselined
    finally:
        await r.stop()


async def test_a_positive_generation_that_differs_from_the_ledger_is_a_gap_baseline():
    data = seeded(profile_generation=2)
    r = Rig(state=state(mode=3, counter=950), inputs={3: InputConfig(profile="counter", counter=CounterConfig(max_rate_hz=5000, generation=3))}, data=data)
    await r.start()
    try:
        v = r.rt.state.counters[3]
        assert (v.total_pulses, v.raw, v.reason) == (900, 950, "profile")
    finally:
        await r.stop()
