"""PublishFilter: deterministic timeline tests (FakeClock, no Home Assistant)."""

import pytest

from custom_components.quido_spinel.binary_filter import PublishFilter, validate_delay_ms
from tests.fake_clock import FakeClock


class Rig:
    def __init__(self, delay=1000, mode="fixed"):
        self.clock = FakeClock()
        self.params = (delay, mode)
        self.fired = 0
        self.f = PublishFilter(self.clock, lambda: self.params, self._cb)

    def _cb(self):
        self.fired += 1

    def at(self, ms, level):
        self.clock.advance(ms)
        self.f.observe(level)


def started(delay=1000, mode="fixed", level=False):
    r = Rig(delay, mode)
    r.f.observe(level)
    return r


def test_zero_delay_is_immediate_and_starts_no_timer():
    r = started(0)
    r.f.observe(True)
    assert r.f.published is True and r.clock.pending() == 0


def test_first_level_is_published_at_once_even_with_a_delay():
    r = Rig(5000)
    r.f.observe(True)
    assert r.f.published is True and r.clock.pending() == 0


def test_fixed_window_boundaries():
    r = started(1000)
    r.f.observe(True)
    r.clock.advance(999)
    assert r.f.published is False
    r.clock.advance(1)
    assert r.f.published is True and r.fired == 1


def test_fixed_window_keeps_the_original_end_and_publishes_the_latest_level():
    r = started(1000)
    r.f.observe(True)          # t=0 starts
    r.at(300, False)           # back
    r.at(300, True)            # on again, end stays at 1000
    r.clock.advance(399)
    assert r.f.published is False
    r.clock.advance(1)
    assert r.f.published is True and r.fired == 1


def test_fixed_window_on_off_on_publishes_last_on_only_after_interval_and_no_intermediate_off():
    r = started(1000, level=True)  # published on
    r.f.observe(False)
    r.at(200, True)
    r.clock.advance(800)
    assert r.f.published is True and r.fired == 0  # the window ended with the same level: no state change, no edge


def test_fixed_window_ends_on_a_different_level_than_it_started():
    r = started(1000)
    r.f.observe(True)
    r.at(500, False)
    r.clock.advance(500)
    assert r.f.published is False and r.fired == 0  # candidate returned to the published level


def test_restart_mode_moves_the_end_on_every_real_change():
    r = started(1000, "restart")
    r.f.observe(True)
    r.at(900, False)
    r.at(900, True)
    r.clock.advance(999)
    assert r.f.published is False
    r.clock.advance(1)
    assert r.f.published is True


def test_restart_mode_repeated_same_level_does_not_restart():
    r = started(1000, "restart")
    r.f.observe(True)
    r.at(600, True)  # no real change of the input
    r.clock.advance(400)
    assert r.f.published is True


def test_restart_mode_return_to_published_level_then_bounce_follows_every_change():
    r = started(1000, "restart")
    r.f.observe(True)
    r.at(500, False)  # back to the published level: still a change, restarts
    r.clock.advance(999)
    assert r.f.published is False and r.clock.pending() == 1
    r.at(0, True)     # a new change restarts again
    r.clock.advance(999)
    assert r.f.published is False
    r.clock.advance(1)
    assert r.f.published is True and r.fired == 1


def test_running_cycle_keeps_its_parameters_when_the_config_changes():
    r = started(1000, "fixed")
    r.f.observe(True)
    r.params = (50, "restart")
    r.at(300, False)
    r.at(300, True)
    r.clock.advance(399)
    assert r.f.published is False  # the old fixed 1000 ms end, not restart / 50 ms
    r.clock.advance(1)
    assert r.f.published is True
    r.f.observe(False)             # the next cycle uses the new values
    r.clock.advance(50)
    assert r.f.published is False


def test_outage_clears_published_cancels_the_timer_and_publishes_fresh_level_at_once():
    r = started(1000)
    r.f.observe(True)
    r.f.observe(None)
    assert r.f.published is None and r.clock.pending() == 0
    r.clock.advance(5000)
    assert r.f.published is None and r.fired == 0  # nothing from before the outage is replayed
    r.f.observe(True)
    assert r.f.published is True and r.clock.pending() == 0


def test_stale_callback_after_cancel_or_restart_never_publishes():
    r = started(1000)
    r.f.observe(True)
    fn = r.clock._q[0][3]
    r.f.observe(None)
    r.f.observe(False)  # fresh, published False
    r.f.observe(True)   # new cycle
    fn()                # the old callback fires late
    assert r.f.published is False and r.fired == 0


def test_close_cancels_everything():
    r = started(1000)
    r.f.observe(True)
    r.f.close()
    r.clock.advance(5000)
    assert r.f.published is None and r.fired == 0 and not r.f.running


@pytest.mark.parametrize("v", [0, 50, 10000, 250.0])
def test_valid_delays(v):
    assert validate_delay_ms(v) == int(v)


@pytest.mark.parametrize("v", [-50, 10050, 25, 49, 50.5, True, "50", None, float("nan")])
def test_invalid_delays(v):
    with pytest.raises(ValueError):
        validate_delay_ms(v)


def test_freeze_cancels_the_timer_for_good_and_ignores_later_levels():
    r = started(1000)
    r.f.observe(True)
    r.f.freeze()
    assert r.clock.pending() == 0
    r.f.observe(None)
    r.f.observe(True)
    r.clock.advance(5000)
    assert r.f.published is False and r.fired == 0  # the shown snapshot stays, nothing new is published
