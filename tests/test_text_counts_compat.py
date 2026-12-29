"""Opt-in "legacy firmware compatibility": channel counts from the F3 identification text (getio 0xF3 0x01 skipped).

Evidence shape (synthetic unit number; the text is the observed public-safe string of a Quido ETH 100/3 whose getio
request is never answered while FA and the F3 text are): FA product 244, F3 "Quido ETH 100/3; v0237.03.36; f66 97; t1".
Loopback simulator only. Strict mode (the default) is unchanged and tested here as well.
"""

import pytest

from custom_components.quido_spinel.runtime import UnsupportedDevice, probe_device
from tests.tcp_simulator import QuidoSim, SimState
from tests.test_runtime import Rig

PRODUCT, UNIT = 244, 31337
OBSERVED = "Quido ETH 100/3; v0237.03.36; f66 97; t1"
FP = f"{PRODUCT:04d}-{UNIT}"


def legacy(text=OBSERVED, n_in=100, n_out=3, therm=1, getio="silent", text_mode="ok", product=PRODUCT):
    return SimState(
        product=product,
        item=UNIT,
        inputs=[False] * n_in,
        outputs=[False] * n_out,
        counters=[0] * n_in,
        counter_modes=[3] * n_in,
        thermometers=therm,
        string=text,
        f3_getio_mode=getio,
        f3_text_mode=text_mode,
    )


def getio_requests(sim):
    return [r for r in sim.requests if r[0] == 0xF3 and r[2] == b"\x01"]


async def probe(state, **kw):
    sim = await QuidoSim(state).start()
    try:
        try:
            return await probe_device("127.0.0.1", sim.port, timeout=0.3, **kw), sim
        except Exception as err:
            err.sim = sim
            raise
    finally:
        await sim.stop()


# ------------------------------------------------------------------ probe, compat mode


async def test_compat_probe_reads_counts_from_text_and_never_sends_getio():
    ident, sim = await probe(legacy(), text_counts=True)
    assert (ident.inputs, ident.outputs, ident.thermometers) == (100, 3, 1)  # observed t1: not silently zero
    assert ident.fingerprint == FP and ident.model == "Quido ETH"
    assert getio_requests(sim) == [] and sim.writes == []


async def test_compat_probe_absent_t_field_keeps_the_existing_zero_policy():
    ident, _ = await probe(legacy(text="Quido ETH 100/3; v0237.03.36; f66 97", therm=0), text_counts=True)
    assert ident.thermometers == 0


@pytest.mark.parametrize(
    "state",
    [
        legacy(text_mode="silent"),
        legacy(text_mode="ack2"),
        legacy(text_mode="ack3"),
        legacy(text="garbage"),
        legacy(text="Quido ETH 100/3"),
        legacy(text="Quido ETH 100/3; v0237.03.36; f66 97; tx"),
        legacy(text="Quido USB 100/3; v0237.03.36; f66 97; t1"),
        legacy(text="Quido ETHX 100/3; v0237.03.36; f66 97; t1"),
        legacy(text="Quido ETH 5/5; v0237.03.36; f66 97; t1", n_in=5, n_out=5),  # not an approved model literal
        legacy(text="Quido ETH 100/03; v0237.03.36; f66 97; t1"),  # exact literal, not normalised numbers
        legacy(text="Quido ETH 0/0; v0237.03.36; f66 97; t1", n_in=0, n_out=0),
    ],
)
async def test_compat_probe_rejects_a_bad_f3_text_and_never_infers_from_anything_else(state):
    with pytest.raises(UnsupportedDevice) as exc:
        await probe(state, text_counts=True)
    assert getio_requests(exc.value.sim) == [] and exc.value.sim.writes == []


async def test_compat_probe_does_not_infer_counts_from_the_output_read():
    # F3 missing: the readable 100 inputs / 3 outputs of the device are NOT used as identity
    with pytest.raises(UnsupportedDevice):
        await probe(legacy(text_mode="silent"), text_counts=True)


async def test_compat_probe_ignores_a_working_getio_entirely():
    # even a device that answers getio is read from the text only in compat mode (getio is never sent)
    ident, sim = await probe(legacy(getio="ok"), text_counts=True)
    assert (ident.inputs, ident.outputs) == (100, 3) and getio_requests(sim) == []


async def test_compat_probe_manufacturing_type_is_not_compared_with_the_text_product():
    ident, _ = await probe(legacy(product=451), text_counts=True)  # text says v0237, FA says 451: different namespaces
    assert ident.fingerprint == f"0451-{UNIT}"


async def test_compat_probe_requires_a_valid_manufacturing_answer():
    state = legacy()
    state.unsupported = {0xFA}
    with pytest.raises(UnsupportedDevice):
        await probe(state, text_counts=True)


# ------------------------------------------------------------------ probe, strict mode (unchanged)


async def test_strict_probe_default_rejects_the_silent_getio_without_fallback():
    with pytest.raises(UnsupportedDevice) as exc:
        await probe(legacy())
    assert len(getio_requests(exc.value.sim)) >= 1  # getio is asked, the timeout is not turned into a text fallback


async def test_strict_probe_explicit_false_equals_default_and_rejects_getio_mismatch():
    with pytest.raises(UnsupportedDevice):
        await probe(legacy(getio="silent"), text_counts=False)
    state = legacy(getio="ok", therm=1)
    state.inputs, state.outputs = [False] * 99, [False] * 3  # getio says 99/3, the text says 100/3
    with pytest.raises(UnsupportedDevice):
        await probe(state, text_counts=False)


async def test_strict_probe_with_working_getio_sends_it():
    ident, sim = await probe(legacy(getio="ok"))
    assert (ident.inputs, ident.outputs, ident.thermometers) == (100, 3, 1) and len(getio_requests(sim)) == 1


# ------------------------------------------------------------------ runtime (bootstrap, cycles, reconnect)


async def test_runtime_compat_bootstrap_cycles_and_reconnect_never_send_getio():
    r = Rig(state=legacy(), expected=FP, inputs={}, outputs={}, text_counts=True)
    await r.start()
    try:
        st = r.rt.state
        assert st.ready and st.fatal is None
        assert (st.identity.inputs, st.identity.outputs, st.identity.thermometers) == (100, 3, 1)
        await r.wait(lambda: r.rt.stats.cycles >= 2)  # re-verification every cycle
        await r.sim.drop_connection()
        await r.wait(lambda: r.rt.stats.bootstraps >= 2 and r.rt.state.ready)  # lost and reconnected
        await r.wait(lambda: r.rt.stats.cycles >= 4)
        assert getio_requests(r.sim) == [] and r.sim.writes == []
    finally:
        await r.stop()


async def test_runtime_compat_still_enforces_the_manufacturing_binding_and_stored_counts():
    r = Rig(state=legacy(), expected=f"{PRODUCT:04d}-{UNIT + 1}", inputs={}, outputs={}, text_counts=True)
    await r.start()
    try:
        assert r.rt.state.fatal == "identity_mismatch" and not r.rt.state.ready and getio_requests(r.sim) == []
    finally:
        await r.stop()
    r = Rig(state=legacy(), expected=FP, inputs={}, outputs={}, text_counts=True, expected_counts=(100, 3, 0))
    await r.start()
    try:
        assert r.rt.state.fatal == "capabilities_changed" and getio_requests(r.sim) == []
    finally:
        await r.stop()


async def test_runtime_compat_cycle_detects_a_changed_text_and_quarantines():
    r = Rig(state=legacy(), expected=FP, inputs={}, outputs={}, text_counts=True, expected_counts=(100, 3, 1))
    await r.start()
    try:
        assert r.rt.state.ready
        r.sim.state.string = "Quido ETH 60/3; v0237.03.36; f66 97; t1"
        await r.wait(lambda: r.rt.state.fatal == "capabilities_changed")
        assert getio_requests(r.sim) == []
    finally:
        await r.stop()


async def test_runtime_compat_reads_the_real_io_with_the_text_counts():
    r = Rig(state=legacy(), expected=FP, inputs={}, outputs={}, text_counts=True)
    r.state.inputs[4] = True
    await r.start()
    try:
        assert r.rt.state.inputs is not None and len(r.rt.state.inputs) == 100 and r.rt.state.inputs[4] is True
        assert r.rt.state.outputs == (False, False, False)
    finally:
        await r.stop()


async def test_runtime_strict_default_with_silent_getio_is_not_ready():
    r = Rig(state=legacy(), expected=FP, inputs={}, outputs={})
    await r.start(wait=False)
    try:
        await r.wait(lambda: len(getio_requests(r.sim)) >= 2)  # asked again, never answered by a text fallback
        assert not r.rt.state.ready and r.rt.state.identity is None
    finally:
        await r.stop()


async def test_runtime_strict_with_working_getio_sends_it_each_cycle():
    r = Rig(state=legacy(getio="ok"), expected=FP, inputs={}, outputs={})
    await r.start()
    try:
        await r.wait(lambda: r.rt.stats.cycles >= 2)
        assert r.rt.state.ready and len(getio_requests(r.sim)) >= 2
    finally:
        await r.stop()


# ------------------------------------------------------------------ QA1: provenance travels with each successful read


async def test_identity_records_the_actual_source_of_its_counts():
    ident, _ = await probe(legacy(), text_counts=True)
    assert ident.source == "identification_text"
    ident, _ = await probe(legacy(getio="ack2"))  # strict, clean ACK 02: approved fallback to the text
    assert ident.source == "identification_text" and (ident.inputs, ident.outputs) == (100, 3)
    ident, _ = await probe(legacy(getio="ok"))
    assert ident.source == "getio"


async def test_runtime_source_follows_the_newest_read_and_is_unknown_before_any():
    r = Rig(state=legacy(getio="ack2"), expected=FP, inputs={}, outputs={})
    await r.start(wait=False)
    try:
        await r.wait(lambda: r.rt.state.ready)
        assert r.rt.counts_source == "identification_text"
        r.sim.state.f3_getio_mode = "ok"  # the same strict entry now gets a working getio: the newest read wins
        await r.wait(lambda: r.rt.counts_source == "getio")
    finally:
        await r.stop()
    r = Rig(state=legacy(), expected=FP, inputs={}, outputs={})
    await r.start(wait=False)
    try:
        assert r.rt.counts_source is None  # nothing verified yet (strict + silent getio never succeeds)
    finally:
        await r.stop()


# Supplementary observation (public-safe literal text only; synthetic unit number): oldest model, same silent getio.
OBSERVED_2_32 = "Quido ETH 2/32; v0264.03.35; f66 97; t1"


async def test_observed_2_32_text_is_accepted_without_getio_and_reads_the_real_io():
    state = legacy(text=OBSERVED_2_32, n_in=2, n_out=32)
    ident, sim = await probe(state, text_counts=True)
    assert (ident.inputs, ident.outputs, ident.thermometers) == (2, 32, 1) and ident.source == "identification_text"
    assert getio_requests(sim) == [] and sim.writes == []
    r = Rig(state=legacy(text=OBSERVED_2_32, n_in=2, n_out=32), expected=FP, inputs={}, outputs={}, text_counts=True)
    r.state.inputs[1] = True
    r.state.outputs[31] = True
    await r.start()
    try:
        assert r.rt.state.ready and r.rt.state.inputs == (False, True)
        assert len(r.rt.state.outputs) == 32 and r.rt.state.outputs[31] is True and r.rt.state.outputs[0] is False
        assert getio_requests(r.sim) == [] and r.sim.writes == []
    finally:
        await r.stop()
