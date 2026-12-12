"""Per-input binary delay option parsing: defaults, existing entries, strict values (pure)."""

import pytest

from custom_components.quido_spinel import config as cfg


def test_existing_entry_without_options_is_immediate_fixed_and_nothing_is_written():
    old = {"profile": "binary", "invert": True}
    snap = dict(old)
    c = cfg.parse_input(old)
    assert (c.binary_delay_ms, c.binary_delay_mode) == (0, "fixed") and old == snap


@pytest.mark.parametrize("v", [0, 50, 9950, 10000, 250.0])
def test_valid(v):
    assert cfg.parse_input({"binary_delay_ms": v}).binary_delay_ms == int(v)


@pytest.mark.parametrize("v", [-50, 10050, 25, 50.5, True, "50", None, float("nan")])
def test_garbage_falls_back_to_zero(v):
    assert cfg.parse_input({"binary_delay_ms": v}).binary_delay_ms == 0


@pytest.mark.parametrize("m,exp", [("fixed", "fixed"), ("restart", "restart"), ("x", "fixed"), (None, "fixed"), (1, "fixed")])
def test_mode(m, exp):
    assert cfg.parse_input({"binary_delay_mode": m}).binary_delay_mode == exp
