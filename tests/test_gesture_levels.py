"""Shared N: one setting controls click counts 1..N AND progressive hold levels 1..N (T, 2T, ..., N*T)."""

import pytest

from custom_components.quido_spinel.gestures import GestureConfig, GestureEngine
from tests.fake_clock import FakeClock


def rig(n, t=250, gap=100):
    clock, events = FakeClock(), []
    eng = GestureEngine(GestureConfig(max_clicks=n, hold_ms=t, gap_ms=gap), clock, events.append)
    eng.snapshot(pressed=False)
    return clock, events, eng


def holds(events):
    return [e.level for e in events if e.kind == "hold"]


@pytest.mark.parametrize("n", [1, 2, 4, 7, 10])
def test_hold_levels_are_exactly_1_to_n_once_each_at_multiples_of_t(n):
    clock, events, eng = rig(n)
    eng.edge(True)
    for k in range(1, n + 1):
        clock.advance(250 if k == 1 else 250)
        assert holds(events) == list(range(1, k + 1))  # level k exactly at k*T
    clock.advance(20_000)
    assert holds(events) == list(range(1, n + 1))  # never an N+1 level, no repeat
    eng.edge(False)
    rel = events[-1]
    assert (rel.kind, rel.level) == ("release", n)
    assert not [e for e in events if e.kind == "click"]


def test_n1_blocks_level_2_and_still_clicks_on_a_short_press():
    clock, events, eng = rig(1)
    eng.edge(True)
    clock.advance(10_000)
    assert holds(events) == [1]
    eng.edge(False)
    clock.advance(1000)
    clock2, ev2, e2 = rig(1)
    e2.edge(True)
    clock2.advance(100)
    e2.edge(False)
    assert [e.kind for e in ev2] == ["press", "release", "click"] and ev2[-1].count == 1


@pytest.mark.parametrize("n", [1, 4, 10])
def test_release_catch_up_is_bounded_by_n(n):
    clock, events, eng = rig(n)
    eng.edge(True)
    clock._now += 60.0  # scheduler lagged for a minute, no timer ran
    eng.edge(False)
    assert holds(events) == list(range(1, n + 1))
    assert events[-1].level == n


@pytest.mark.parametrize("n", [1, 4, 10])
def test_the_exact_boundary_n_times_t_emits_the_last_level_once(n):
    clock, events, eng = rig(n)
    eng.edge(True)
    clock.advance(n * 250)
    eng.edge(False)  # release exactly at N*T: highest level reached, queued callback must not double it
    clock.advance(5000)
    assert holds(events) == list(range(1, n + 1))
    assert events[-1].kind == "release" and events[-1].level == n


def test_reducing_n_while_a_gesture_is_running_cancels_and_waits_for_a_known_release():
    clock, events, eng = rig(10)
    eng.edge(True)
    clock.advance(600)
    seen = len(events)
    eng.reconfigure(GestureConfig(max_clicks=2, hold_ms=250, gap_ms=100))
    clock.advance(20_000)
    assert len(events) == seen  # no late hold 3..10, no replay
    eng.edge(True)  # still unarmed
    assert len(events) == seen
    eng.edge(False)
    eng.edge(True)
    assert events[-1].kind == "press"
    clock.advance(5000)
    assert holds(events)[-2:] == [1, 2]


def test_reducing_n_with_a_pending_short_series_cancels_the_click():
    clock, events, eng = rig(10)
    eng.edge(True)
    clock.advance(50)
    eng.edge(False)
    eng.reconfigure(GestureConfig(max_clicks=3, hold_ms=250, gap_ms=100))
    clock.advance(1000)
    assert not [e for e in events if e.kind == "click"]
