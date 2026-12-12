"""Per-output ``pulse_mode`` option parsing (wait is the safe default for anything missing or unknown)."""

import pytest

from custom_components.quido_spinel import config as cfgmod


@pytest.mark.parametrize("raw,expected", [
    ({"type": "button"}, "wait"),
    ({"type": "button", "pulse_mode": "wait"}, "wait"),
    ({"type": "button", "pulse_mode": "restart"}, "restart"),
    ({"type": "button", "pulse_mode": "Restart"}, "wait"),
    ({"type": "button", "pulse_mode": True}, "wait"),
    ({"type": "button", "pulse_mode": None}, "wait"),
    ({"type": "button", "pulse_mode": ["restart"]}, "wait"),
    (None, "wait"),
])
def test_parse_output_pulse_mode(raw, expected):
    assert cfgmod.parse_output(raw).pulse_mode == expected
