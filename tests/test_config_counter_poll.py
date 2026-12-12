import pytest

from custom_components.quido_spinel import config as cfg
from custom_components.quido_spinel.const import DEFAULT_POLL


def test_general_default_is_unchanged_and_the_counter_default_is_five_seconds():
    assert DEFAULT_POLL == 30
    assert cfg.parse_counter_poll({}) == 5


@pytest.mark.parametrize("v", [1, 5, 60])
def test_counter_interval_accepts_whole_seconds_one_to_sixty(v):
    assert cfg.validate_counter_poll_interval(v) == v and cfg.parse_counter_poll({"counter_poll_interval": v}) == v


@pytest.mark.parametrize("v", [0, 61, -1, 2.5, True, "5", None])
def test_counter_interval_rejects_everything_else_and_stored_garbage_falls_back_to_the_default(v):
    with pytest.raises(ValueError):
        cfg.validate_counter_poll_interval(v)
    assert cfg.parse_counter_poll({"counter_poll_interval": v}) == 5
