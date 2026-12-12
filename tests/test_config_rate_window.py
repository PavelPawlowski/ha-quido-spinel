"""Per-input pulse-rate window / timeout option: default, migration of existing entries, strict validation."""

import pytest

from custom_components.quido_spinel import config as cfg
from custom_components.quido_spinel.metering import DEFAULT_RATE_WINDOW_S, RATE_WINDOW_RANGE


def test_default_is_sixty_seconds_and_the_documented_range_is_ten_to_3600():
    assert DEFAULT_RATE_WINDOW_S == 60 and RATE_WINDOW_RANGE == (10, 3600)


def test_an_existing_entry_without_the_option_gets_sixty_without_any_write():
    old = {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 50}
    snapshot = dict(old)
    assert cfg.parse_input(old).counter.rate_window_s == 60
    assert old == snapshot  # parsing never mutates stored options


@pytest.mark.parametrize("v", [10, 60, 120, 3600, 90.0])
def test_valid_windows_including_minutes_and_120(v):
    assert cfg.validate_rate_window(v) == int(v)
    assert cfg.parse_input({"profile": "counter", "rate_window_s": v}).counter.rate_window_s == int(v)


@pytest.mark.parametrize("v", [0, 9, 3601, -60, 60.5, True, "60", None, float("nan"), float("inf")])
def test_invalid_windows_are_rejected_and_stored_garbage_falls_back_to_sixty(v):
    with pytest.raises(ValueError):
        cfg.validate_rate_window(v)
    assert cfg.parse_input({"profile": "counter", "rate_window_s": v}).counter.rate_window_s == 60


def test_the_window_is_per_channel():
    ins = {"3": {"profile": "counter", "rate_window_s": 30}, "4": {"profile": "counter", "rate_window_s": 600}, "5": {"profile": "counter"}}
    _, inputs, _ = cfg.parse_options({"inputs": ins}, 8, 8)
    assert [inputs[c].counter.rate_window_s for c in (3, 4, 5)] == [30, 600, 60]
