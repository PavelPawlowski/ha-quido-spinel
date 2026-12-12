"""A18-A21: gesture recogniser on a fake monotonic clock."""

import pytest

from custom_components.quido_spinel.gestures import GestureConfig, GestureEngine, validate_gesture_config
from tests.fake_clock import FakeClock


class Rig:
    def __init__(self, n=4, t=250, gap=100):
        self.clock = FakeClock()
        self.events = []
        self.engine = GestureEngine(
            GestureConfig(max_clicks=n, hold_ms=t, gap_ms=gap),
            self.clock,
            lambda e: self.events.append(e),
        )
        self.engine.snapshot(pressed=False)  # arm by a known released state

    def kinds(self):
        return [(e.kind, e.count if e.kind == "click" else e.level) for e in self.events]

    def press(self):
        self.engine.edge(True)

    def release(self):
        self.engine.edge(False)

    def tap(self, hold=60, then=0):
        self.press()
        self.clock.advance(hold)
        self.release()
        if then:
            self.clock.advance(then)


def clicks(rig):
    return [e.count for e in rig.events if e.kind == "click"]


def test_single_click_waits_for_the_gap_then_emits_once():
    r = Rig()
    r.tap()
    assert clicks(r) == []
    r.clock.advance(99)
    assert clicks(r) == []
    r.clock.advance(1)
    assert clicks(r) == [1]
    assert [e.kind for e in r.events] == ["press", "release", "click"]


def test_n1_emits_click_immediately_on_release():
    r = Rig(n=1)
    r.tap()
    assert clicks(r) == [1]
    r.clock.advance(500)
    assert clicks(r) == [1]


def test_double_click_is_one_result_not_single_plus_double():
    r = Rig()
    r.tap(then=50)
    r.tap()
    r.clock.advance(100)
    assert clicks(r) == [2]
    assert [e.kind for e in r.events].count("press") == 2


def test_reaching_max_clicks_completes_immediately_and_n_plus_one_starts_new_series():
    r = Rig(n=3)
    for _ in range(3):
        r.tap(then=10)
    assert clicks(r) == [3]  # no waiting for the gap after the 3rd release
    r.tap(then=10)  # 4th press = new series
    assert clicks(r) == [3]
    r.clock.advance(100)
    assert clicks(r) == [3, 1]


def test_gap_boundary_press_exactly_at_gap_starts_a_new_series():
    r = Rig()
    r.tap()
    r.clock.advance(100)  # exactly gap: first series closes via its timer
    r.tap()
    r.clock.advance(100)
    assert clicks(r) == [1, 1]
    r2 = Rig()
    r2.tap()
    r2.clock.advance(90)  # before the boundary: continues the series
    r2.tap()
    r2.clock.advance(100)
    assert clicks(r2) == [2]


def test_gap_boundary_when_the_timer_has_not_run_yet_is_decided_by_timestamps():
    r = Rig()
    r.tap()
    r.clock._now += 0.100  # time passed without timers firing (scheduler lag)
    r.press()  # edge timestamp equals release+gap exactly
    assert clicks(r) == [1]  # the old series is closed first
    r.clock.advance(60)
    r.release()
    r.clock.advance(100)
    assert clicks(r) == [1, 1]


def test_release_exactly_at_T_is_long_and_just_below_is_short():
    r = Rig()
    r.press()
    r.clock.advance(250)
    r.release()
    r.clock.advance(1000)
    assert clicks(r) == []
    assert r.kinds()[-1] == ("release", 1)
    r2 = Rig()
    r2.press()
    r2.clock.advance(249)
    r2.release()
    r2.clock.advance(100)
    assert clicks(r2) == [1]


def test_default_n4_hold_levels_fire_once_each_at_multiples_of_T():  # default N=4 is unchanged
    r = Rig()
    r.press()
    for expected_ms, level in [(250, 1), (500, 2), (750, 3), (1000, 4)]:
        r.clock.advance(expected_ms - (r.clock.now() * 1000))
        holds = [e.level for e in r.events if e.kind == "hold"]
        assert holds == list(range(1, level + 1))
    r.clock.advance(10_000)
    assert [e.level for e in r.events if e.kind == "hold"] == [1, 2, 3, 4]
    r.release()
    rel = r.events[-1]
    assert (rel.kind, rel.level, rel.duration_ms) == ("release", 4, 11_000)
    assert clicks(r) == []


def test_levels_follow_T_and_the_shared_N_not_the_gap():
    # approved intentional change (0.1.1): the old oracle expected four levels for N=2; the shared N now bounds them
    r = Rig(n=2, t=100, gap=500)
    r.press()
    r.clock.advance(450)
    assert [e.level for e in r.events if e.kind == "hold"] == [1, 2]


def test_long_press_cancels_unfinished_short_series_without_click():
    r = Rig()
    r.tap(then=30)
    r.press()
    r.clock.advance(300)  # reaches T during the series
    r.clock.advance(5000)
    r.release()
    assert clicks(r) == []
    assert r.clock.pending() == 0


def test_late_scheduler_catches_up_levels_from_edge_timestamps_before_release():
    r = Rig()
    r.press()
    r.clock._now += 0.600  # 600 ms elapsed but no timer ran
    r.release()
    assert [e.level for e in r.events if e.kind == "hold"] == [1, 2]
    assert r.events[-1].level == 2 and clicks(r) == []
    r.clock.advance(5000)  # stale timers are no-ops
    assert [e.level for e in r.events if e.kind == "hold"] == [1, 2]


def test_no_hold_after_known_release_even_if_timer_callback_runs_late():
    r = Rig()
    r.press()
    r.clock.advance(100)
    r.release()
    r.clock.advance(10_000)
    assert [e.kind for e in r.events if e.kind == "hold"] == []


def test_duplicate_raw_values_are_not_edges():
    r = Rig()
    r.press()
    r.press()
    r.clock.advance(10)
    r.release()
    r.release()
    assert [e.kind for e in r.events].count("press") == 1
    assert [e.kind for e in r.events].count("release") == 1


def test_cold_pressed_snapshot_emits_nothing_and_waits_for_release():
    clock = FakeClock()
    events = []
    eng = GestureEngine(GestureConfig(), clock, events.append)
    eng.snapshot(pressed=True)
    clock.advance(5000)
    assert events == []
    eng.edge(False)  # release only arms
    assert events == []
    eng.edge(True)
    assert [e.kind for e in events] == ["press"]


def test_poll_snapshot_never_creates_gestures_but_cancels_disagreeing_state():
    r = Rig()
    r.engine.snapshot(pressed=True)  # missed press: no press event invented
    assert r.events == []
    r.engine.snapshot(pressed=False)  # still unarmed -> arms
    r.press()
    r.clock.advance(100)
    r.engine.snapshot(pressed=False)  # contradicts a pressed gesture: cancel, no release event
    r.clock.advance(5000)
    assert [e.kind for e in r.events] == ["press"]
    assert r.clock.pending() == 0


def test_agreeing_snapshot_does_not_disturb_a_running_gesture():
    r = Rig()
    r.press()
    r.engine.snapshot(pressed=True)
    r.clock.advance(300)
    assert [e.level for e in r.events if e.kind == "hold"] == [1]


@pytest.mark.parametrize("mid", ["pressed", "held", "waiting"])
def test_cancel_stops_everything_and_requires_a_new_known_release(mid):
    r = Rig()
    if mid == "waiting":
        r.tap()
    else:
        r.press()
        if mid == "held":
            r.clock.advance(300)
    seen = len(r.events)
    r.engine.cancel()
    r.clock.advance(10_000)
    assert len(r.events) == seen  # no late hold/click/release
    assert r.clock.pending() == 0
    r.press()  # unarmed: ignored until a known release
    assert len(r.events) == seen
    r.release()
    r.press()
    assert r.events[-1].kind == "press"


def test_channels_are_independent():
    clock = FakeClock()
    ev_a, ev_b = [], []
    a = GestureEngine(GestureConfig(gap_ms=100), clock, ev_a.append)
    b = GestureEngine(GestureConfig(gap_ms=100), clock, ev_b.append)
    a.snapshot(pressed=False)
    b.snapshot(pressed=False)
    a.edge(True)
    clock.advance(300)
    b.edge(True)
    clock.advance(10)
    b.edge(False)
    clock.advance(100)
    assert [e.kind for e in ev_b] == ["press", "release", "click"]
    assert [e.kind for e in ev_a] == ["press", "hold"]


@pytest.mark.parametrize(
    "n,t,gap",
    [(1, 50, 50), (10, 10000, 1000), (4, 250, 100)],
)
def test_valid_config_accepted(n, t, gap):
    assert validate_gesture_config(n, t, gap) == GestureConfig(n, t, gap)


@pytest.mark.parametrize(
    "n,t,gap",
    [
        (0, 250, 100), (11, 250, 100), (4.0, 250, 100), ("4", 250, 100), (True, 250, 100),
        (4, 40, 100), (4, 10010, 100), (4, 255, 100), (4, 250.5, 100), (4, "250", 100), (4, float("nan"), 100),
        (4, 250, 40), (4, 250, 1010), (4, 250, 55), (4, 250, 100.0), (4, 250, "100"), (4, 250, float("inf")),
        (4, 250, None), (None, 250, 100), (4, 250, -100),
    ],
)  # fmt: skip
def test_invalid_config_rejected_without_rounding(n, t, gap):
    with pytest.raises(ValueError):
        validate_gesture_config(n, t, gap)


def test_defaults():
    assert GestureConfig() == GestureConfig(max_clicks=4, hold_ms=250, gap_ms=200)


# ---- fix cycle 01: legitimate lateness inside valid continuity vs. discontinuity (characterization) ----


def test_late_timers_inside_valid_continuity_emit_each_level_once_in_order():
    r = Rig()
    r.press()
    r.clock._now += 5.0  # the loop stalled for 5 s but no release or mismatch was ever observed
    r.clock.advance(0)  # nothing due is lost: the timers fire now
    r.clock.advance(1)
    assert [e.level for e in r.events if e.kind == "hold"] == [1, 2, 3, 4]
    r.release()
    assert r.events[-1].level == 4 and clicks(r) == []


def test_a_known_release_before_the_late_callbacks_never_replays_missed_holds():
    r = Rig()
    r.press()
    r.clock.advance(100)
    r.release()  # known short release, series pending
    r.clock._now += 5.0  # late scheduler: the old hold timers are due but belong to a finished press
    r.clock.advance(1)
    assert [e.kind for e in r.events if e.kind == "hold"] == []


def test_a_contradicting_poll_during_a_stall_cancels_instead_of_catching_up():
    r = Rig()
    r.press()
    r.clock._now += 0.9  # stalled; levels 1-3 are "due" by timestamps
    r.engine.snapshot(pressed=False)  # the device says released: continuity is broken
    r.clock.advance(5000)
    r.release()  # the late real release edge must not resurrect anything
    assert [e.kind for e in r.events] == ["press"]


def test_discontinuity_cancel_then_late_release_edge_emits_nothing():
    r = Rig()
    r.press()
    r.clock._now += 0.9
    r.engine.cancel()  # disconnect / reconnect
    r.release()
    r.clock.advance(5000)
    assert [e.kind for e in r.events] == ["press"]


def test_fifty_ms_configuration_is_accepted_and_decided_by_timestamps_not_callback_order():
    r = Rig(n=3, t=50, gap=50)
    r.tap(hold=20)
    r.clock._now += 0.050  # a callback delay of exactly the gap
    r.press()
    assert clicks(r) == [1]  # decided by the edge timestamp: new series, old one closed first
