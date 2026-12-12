"""Decoding of the sanitized synthetic 0x33 payloads (see tests/fixtures/observed_pulse_vectors.py for provenance)."""

from custom_components.quido_spinel.protocol.messages import PulseState, read_pulse_state
from tests.fixtures import observed_pulse_vectors as v


def _decode(data):
    return read_pulse_state(v.OUTPUT).parse(data)


def test_active_pulse_reports_remaining_ticks():
    assert _decode(v.PULSE_3S_AT_1P026S) == {3: PulseState(on=True, remaining_ticks=4)}  # 4 x 0.5 s = 2.0 s left


def test_finished_pulse_reports_idle_and_zero():
    assert _decode(v.PULSE_3S_AT_3P3S) == {3: PulseState(on=False, remaining_ticks=0)}
