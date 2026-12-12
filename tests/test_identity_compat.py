"""Identity compatibility: manufacturing type (0xFA) and the F3 text product are different numbers.

Source (public manual, F3 "device number" text / FA "type"): https://cdn.papouch.com/data/user-content/spolecne/quido/quido-spinel_cz.pdf
Observed sanitized identity: model Quido ETH 30/3, text v0230.04.53, f66 97, t1, F3(01) bytes 1e 03 01,
FA type decimal 451. The observation establishes this identity only, not a general mapping.
All unit/factory numbers here are fictional. Loopback simulator only.
"""

from custom_components.quido_spinel.runtime import probe_device
from tests.tcp_simulator import QuidoSim, SimState

FICTIONAL_UNIT = 7777


def eth_30_3_state(**kw):
    return SimState(
        product=451,
        item=FICTIONAL_UNIT,
        inputs=[False] * 30,
        outputs=[False] * 3,
        counters=[0] * 30,
        counter_modes=[3] * 30,
        thermometers=1,
        string="Quido ETH 30/3; v0230.04.53; f66 97; t1",
        **kw,
    )


async def test_manufacturing_type_451_with_f3_text_core_230_is_accepted():
    sim = await QuidoSim(eth_30_3_state()).start()
    try:
        ident = await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()
    assert (ident.product, ident.item) == (451, FICTIONAL_UNIT)
    assert (ident.inputs, ident.outputs, ident.thermometers) == (30, 3, 1)
    assert ident.fingerprint == f"0451-{FICTIONAL_UNIT}"
    assert ident.model == "Quido ETH"


# ------------------------------------------------------------------ runtime cycles
import pytest  # noqa: E402

from custom_components.quido_spinel.runtime import UnsupportedDevice  # noqa: E402
from tests.test_runtime import Rig, sim_state  # noqa: E402

FP_451 = f"0451-{FICTIONAL_UNIT}"


async def test_runtime_same_unit_is_ready_and_publishes_the_manufacturing_fingerprint():
    r = Rig(state=eth_30_3_state(), expected=FP_451, inputs={}, outputs={})
    await r.start()
    try:
        st = r.rt.state
        assert st.ready and st.fatal is None and st.identity.fingerprint == FP_451
        assert (st.identity.inputs, st.identity.outputs, st.identity.thermometers) == (30, 3, 1)
        assert r.sim.writes == []
    finally:
        await r.stop()


async def test_runtime_different_unit_number_is_quarantined_without_writes():
    r = Rig(state=eth_30_3_state(), expected=f"0451-{FICTIONAL_UNIT + 1}")
    await r.start()
    try:
        assert r.rt.state.fatal == "identity_mismatch" and not r.rt.state.ready and r.sim.writes == []
    finally:
        await r.stop()


async def test_runtime_different_manufacturing_type_same_unit_is_quarantined():
    r = Rig(state=eth_30_3_state(), expected=f"0230-{FICTIONAL_UNIT}")  # the text core is NOT the identity
    await r.start()
    try:
        assert r.rt.state.fatal == "identity_mismatch"
    finally:
        await r.stop()


async def test_runtime_unit_changed_on_reconnect_is_quarantined():
    r = Rig(state=eth_30_3_state(), expected=FP_451)
    await r.start()
    try:
        assert r.rt.state.ready
        r.state.item = FICTIONAL_UNIT + 5  # another unit now answers on the address
        for w in list(r.sim.writers):
            w.close()
        await r.wait(lambda: r.rt.state.fatal == "identity_mismatch")
        assert r.sim.writes == []
    finally:
        await r.stop()


async def test_runtime_unit_changed_during_a_cycle_is_quarantined():
    r = Rig(state=eth_30_3_state(), expected=FP_451, poll=0.05)
    await r.start()
    try:
        assert r.rt.state.ready
        r.state.item = FICTIONAL_UNIT + 5
        await r.wait(lambda: r.rt.state.fatal == "identity_mismatch")
    finally:
        await r.stop()


@pytest.mark.parametrize(
    "text",
    [
        "Quido ETH 30/3; v0230.04.53",  # too few fields
        "garbage",
        "Quido ETH; v0230.04.53; f66 97; t1",  # no counts in the model
        "Quido ETH 30/3; 0230.04.53; f66 97; t1",  # no version
        "Quido ETH 30/3; v0230.04.53; 66 97; t1",  # no formats
    ],
)
async def test_malformed_f3_text_is_not_accepted_on_manufacturing_alone(text):
    st = eth_30_3_state()
    st.string = text
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice):
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


@pytest.mark.parametrize("text", ["Widget ETH 30/3; v0230.04.53; f66 97; t1", "Acme 30/3; v0230.04.53; f66 97; t1"])
async def test_non_quido_model_is_rejected(text):
    st = eth_30_3_state()
    st.string = text
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice):
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


@pytest.mark.parametrize("text", ["Quido ETH 8/3; v0230.04.53; f66 97; t1", "Quido ETH 30/4; v0230.04.53; f66 97; t1"])
async def test_text_counts_must_match_the_getio_counts(text):
    st = eth_30_3_state()
    st.string = text
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice):
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


async def test_changed_counts_for_the_same_unit_are_capabilities_changed_not_remapped():
    r = Rig(state=eth_30_3_state(), expected=FP_451, expected_counts=(30, 3, 0))
    await r.start()
    try:
        assert r.rt.state.fatal == "capabilities_changed" and r.sim.writes == []
    finally:
        await r.stop()


async def test_legacy_equal_product_numbers_and_getio_still_work():
    st = sim_state(n_in=4, n_out=4, therm=1)  # legacy: product numbers equal (254); text t1 agrees with getio 1
    sim = await QuidoSim(st).start()
    try:
        ident = await probe_device("127.0.0.1", sim.port)
        assert ident.fingerprint == "0254-4242" and (ident.inputs, ident.outputs) == (4, 4)
    finally:
        await sim.stop()


async def test_negative_fallback_non_whitelisted_model_without_getio_is_unsupported():
    st = eth_30_3_state()
    sim = await QuidoSim(st).start()
    st.unsupported = {0xF3}
    try:
        with pytest.raises(UnsupportedDevice):
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


# ------------------------------------------------------------ continuation: fail-closed F3 text
# Owner-approved: with no usable F3 text (refused, silent/timeout, malformed) nothing proves Quido, so the
# unit is rejected even though FA and the counts look plausible. The two F3 forms are controlled independently.


@pytest.mark.parametrize("mode", ["ack2", "silent"])
async def test_text_refused_or_silent_with_valid_fa_and_counts_is_rejected_with_the_text_reason(mode):
    st = eth_30_3_state()
    st.f3_text_mode = mode
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
        assert str(err.value) == "identity_text_unavailable"
    finally:
        await sim.stop()


@pytest.mark.parametrize("text", ["garbage", "Quido ETH 30/3; v0230.04.53", "Quido ETH; v0230.04.53; f66 97; t1"])
async def test_malformed_text_is_rejected_with_the_text_reason(text):
    st = eth_30_3_state()
    st.string = text
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
        assert str(err.value) == "identity_text_unavailable"
    finally:
        await sim.stop()


async def test_legacy_whitelisted_text_with_getio_refused_is_still_accepted():
    st = sim_state(n_in=4, n_out=4)
    st.f3_getio_mode = "ack2"
    sim = await QuidoSim(st).start()
    try:
        ident = await probe_device("127.0.0.1", sim.port, timeout=0.3)
        assert (ident.inputs, ident.outputs) == (4, 4) and ident.model == "Quido ETH"
    finally:
        await sim.stop()


async def test_getio_refused_with_a_valid_but_not_whitelisted_text_stays_unsupported():
    # (owner extension: 30/3 is now an exact whitelisted literal; 30/4 still is not)
    st = eth_30_3_state()
    st.outputs, st.string = [False] * 4, "Quido ETH 30/4; v0230.04.53; f66 97; t1"
    st.f3_getio_mode = "ack2"
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
        assert str(err.value) == "unsupported_device"
    finally:
        await sim.stop()


async def test_spoofed_fa_with_a_non_quido_text_never_becomes_ready():
    st = eth_30_3_state()
    st.string = "Widget ETH 30/3; v0230.04.53; f66 97; t1"
    r = Rig(state=st, expected=FP_451)
    await r.start()
    try:
        assert r.rt.state.fatal == "unsupported_device" and not r.rt.state.ready and r.sim.writes == []
    finally:
        await r.stop()


async def test_runtime_with_the_text_refused_is_never_ready_and_never_writes():
    st = eth_30_3_state()
    st.f3_text_mode = "ack2"
    r = Rig(state=st, expected=FP_451)
    await r.start()
    try:
        assert not r.rt.state.ready and r.rt.state.fatal is not None and r.sim.writes == []
    finally:
        await r.stop()


# ------------------------------------------------------------------------------------------------
# HYPOTHETICAL shape from a privacy-safe owner UI observation (NOT a network capture, NOT verified):
# gateway UI "Firmware Version 6.6/17"; core text exactly the literal below. What this device answers to
# 0xFA (type/unit) and to 0xF3 getio is UNKNOWN. The FA type (452) and unit number (9001) used here are
# FICTIONAL and merely "a plausible manufacturing type different from the text core 237"; the getio counts
# 100/3/1 are SIMULATED to match the text. Nothing here says this device needs the legacy fallback.
# By the manual (EN p.36, changelog p.4: version = [hw].[sw]; 4.50 added machine-readable I/O counts) text
# v0237.03.36 would be firmware 3.36, i.e. older than 4.50 -- but that is NOT evidence about this unit's replies.
# ------------------------------------------------------------------------------------------------
UI_TEXT_100_3 = "Quido ETH 100/3; v0237.03.36; f66 97; t1"
HYPOTHETICAL_FA_TYPE = 452
HYPOTHETICAL_FA_UNIT = 9001


def _literal_parse(text: str):
    """Independent literal parser: plain str splitting, no regex, nothing imported from production."""
    model_part, version_part, formats_part, therm_part = [p.strip() for p in text.split(";")]
    model, _, counts = model_part.rpartition(" ")
    n_in, _, n_out = counts.partition("/")
    assert version_part.startswith("v") and formats_part.startswith("f") and therm_part.startswith("t")
    core, hw, sw = version_part[1:].split(".")
    return model, int(n_in), int(n_out), int(core), int(hw), int(sw), formats_part[1:].split(" "), int(therm_part[1:])


def test_ui_observed_text_is_parsed_identically_by_an_independent_literal_parser_and_production():
    assert _literal_parse(UI_TEXT_100_3) == ("Quido ETH", 100, 3, 237, 3, 36, ["66", "97"], 1)
    from custom_components.quido_spinel.protocol import messages as m

    p = m._parse_identity(UI_TEXT_100_3.encode("ascii"))
    assert (p.model, p.inputs, p.outputs, p.product, p.hw_version, p.sw_version, list(p.formats), p.thermometers) == (
        "Quido ETH", 100, 3, 237, 3, 36, ["66", "97"], 1,
    )


def hypothetical_100_3_state(**kw):
    return SimState(
        product=HYPOTHETICAL_FA_TYPE,
        item=HYPOTHETICAL_FA_UNIT,
        inputs=[False] * 100,
        outputs=[False] * 3,
        counters=[0] * 100,
        counter_modes=[3] * 100,
        thermometers=1,
        string=UI_TEXT_100_3,
        **kw,
    )


async def test_hypothetical_100_3_with_simulated_matching_getio_is_accepted_without_product_equality():
    assert HYPOTHETICAL_FA_TYPE != 237
    sim = await QuidoSim(hypothetical_100_3_state()).start()
    try:
        ident = await probe_device("127.0.0.1", sim.port, timeout=0.5)
    finally:
        await sim.stop()
    assert ident.fingerprint == f"0452-{HYPOTHETICAL_FA_UNIT}"
    assert (ident.inputs, ident.outputs, ident.thermometers) == (100, 3, 1)
    assert (ident.hw_version, ident.sw_version) == (3, 36) and ident.model == "Quido ETH"


@pytest.mark.parametrize("counts", [(99, 3), (100, 2)])
async def test_hypothetical_100_3_text_with_mismatching_simulated_counts_is_rejected(counts):
    st = hypothetical_100_3_state()
    st.inputs, st.outputs = [False] * counts[0], [False] * counts[1]
    st.counters, st.counter_modes = [0] * counts[0], [3] * counts[0]
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.5)
        assert str(err.value) == "unsupported_device"
    finally:
        await sim.stop()


# ----- the REAL getio-unsupported fallback, tested separately and without widening the whitelist


def test_the_legacy_whitelist_is_the_eleven_eth_literals_only():
    from custom_components.quido_spinel.runtime import LEGACY_WHITELIST

    # ETH-only decision 2026-12-02 (USB 4/4 removed); the exhaustive literal check lives in tests/test_eth_only.py
    assert len(LEGACY_WHITELIST) == 11 and "Quido USB 4/4" not in LEGACY_WHITELIST


@pytest.mark.parametrize("getio_mode", ["silent", "ack1", "ack3", "ack4"])  # ack2 is the (now whitelisted) clean fallback
async def test_getio_unsupported_with_a_valid_non_whitelisted_100_3_text_is_not_accepted(getio_mode):
    st = hypothetical_100_3_state()
    st.f3_getio_mode = getio_mode
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice):
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


async def test_getio_unsupported_fallback_still_accepts_the_whitelisted_eth_string():
    for text, n in (("Quido ETH 4/4; v0254.02.07; f66 97; t1", 4),):  # USB 4/4 removed (ETH-only, 2026-12-02)
        st = sim_state(n_in=n, n_out=n)
        st.string = text
        st.f3_getio_mode = "ack2"
        sim = await QuidoSim(st).start()
        try:
            ident = await probe_device("127.0.0.1", sim.port, timeout=0.3)
            assert (ident.inputs, ident.outputs) == (4, 4)
        finally:
            await sim.stop()


# ------------------------------------------------------------------------------------------------
# HYPOTHETICAL shapes from two further privacy-safe owner UI observations (NOT network captures, unverified):
# core strings exactly the two literals below. What these devices answer to 0xFA and 0xF3 getio is UNKNOWN.
# FA type 453 / units 9101, 9102 are FICTIONAL and differ from the text core 264; getio 2/32/1 is SIMULATED.
# Nothing here claims these devices need (or do not need) the legacy fallback. No whitelist entry is added.
# ------------------------------------------------------------------------------------------------
UI_TEXT_2_32_A = "Quido ETH 2/32; v0264.03.35; f66 97; t1"  # [hw].[sw] = 3.35
UI_TEXT_2_32_B = "Quido ETH 2/32; v0264.04.46; f66 97; t1"  # [hw].[sw] = 4.46
HYP_2_32 = {
    UI_TEXT_2_32_A: (453, 9101, 3, 35),
    UI_TEXT_2_32_B: (453, 9102, 4, 46),
}


def hypothetical_2_32_state(text, **kw):
    fa_type, unit, _, _ = HYP_2_32[text]
    return SimState(
        product=fa_type,
        item=unit,
        inputs=[False] * 2,
        outputs=[False] * 32,
        counters=[0] * 2,
        counter_modes=[3] * 2,
        thermometers=1,
        string=text,
        **kw,
    )


@pytest.mark.parametrize("text", [UI_TEXT_2_32_A, UI_TEXT_2_32_B])
def test_2_32_ui_text_is_parsed_identically_by_an_independent_literal_parser_and_production(text):
    _, _, hw, sw = HYP_2_32[text]
    expected = ("Quido ETH", 2, 32, 264, hw, sw, ["66", "97"], 1)
    assert _literal_parse(text) == expected
    from custom_components.quido_spinel.protocol import messages as m

    p = m._parse_identity(text.encode("ascii"))
    assert (p.model, p.inputs, p.outputs, p.product, p.hw_version, p.sw_version, list(p.formats), p.thermometers) == expected


@pytest.mark.parametrize("text", [UI_TEXT_2_32_A, UI_TEXT_2_32_B])
async def test_hypothetical_2_32_with_simulated_matching_getio_is_accepted_without_product_equality(text):
    fa_type, unit, hw, sw = HYP_2_32[text]
    assert fa_type != 264
    sim = await QuidoSim(hypothetical_2_32_state(text)).start()
    try:
        ident = await probe_device("127.0.0.1", sim.port, timeout=0.5)
    finally:
        await sim.stop()
    assert ident.fingerprint == f"{fa_type:04d}-{unit}"
    assert (ident.inputs, ident.outputs, ident.thermometers) == (2, 32, 1)
    assert (ident.hw_version, ident.sw_version) == (hw, sw)


@pytest.mark.parametrize("text", [UI_TEXT_2_32_A, UI_TEXT_2_32_B])
@pytest.mark.parametrize("counts", [(1, 32), (3, 32), (2, 31), (2, 33), (32, 2)])
async def test_2_32_text_with_near_miss_simulated_counts_is_rejected(text, counts):
    st = hypothetical_2_32_state(text)
    st.inputs, st.outputs = [False] * counts[0], [False] * counts[1]
    st.counters, st.counter_modes = [0] * counts[0], [3] * counts[0]
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.5)
        assert str(err.value) == "unsupported_device"
    finally:
        await sim.stop()


@pytest.mark.parametrize("text", [UI_TEXT_2_32_A, UI_TEXT_2_32_B])
async def test_2_32_identity_binding_same_unit_ready_other_unit_or_type_quarantined_without_writes(text):
    fa_type, unit, _, _ = HYP_2_32[text]
    for expected, fatal in (
        (f"{fa_type:04d}-{unit}", None),
        (f"{fa_type:04d}-{unit + 1}", "identity_mismatch"),  # another unit of the same type
        (f"0264-{unit}", "identity_mismatch"),  # the text core is not the identity
    ):
        r = Rig(state=hypothetical_2_32_state(text), expected=expected, inputs={}, outputs={})
        await r.start()
        try:
            assert r.rt.state.fatal == fatal and r.rt.state.ready == (fatal is None) and r.sim.writes == []
        finally:
            await r.stop()


async def test_2_32_firmware_text_change_for_the_same_unit_keeps_the_manufacturing_binding():
    # same FA unit answering with the other firmware text (e.g. after an update) is still the same device
    st = hypothetical_2_32_state(UI_TEXT_2_32_A)
    st.string = UI_TEXT_2_32_B
    r = Rig(state=st, expected="0453-9101", inputs={}, outputs={})
    await r.start()
    try:
        assert r.rt.state.ready and r.rt.state.fatal is None
    finally:
        await r.stop()


async def test_2_32_unit_swapped_on_reconnect_is_quarantined():
    r = Rig(state=hypothetical_2_32_state(UI_TEXT_2_32_B), expected="0453-9102", inputs={}, outputs={})
    await r.start()
    try:
        assert r.rt.state.ready
        r.state.item = 9103
        for w in list(r.sim.writers):
            w.close()
        await r.wait(lambda: r.rt.state.fatal == "identity_mismatch")
        assert r.sim.writes == []
    finally:
        await r.stop()


@pytest.mark.parametrize("text", [UI_TEXT_2_32_A, UI_TEXT_2_32_B])
@pytest.mark.parametrize("getio_mode", ["silent", "ack1", "ack3", "ack4"])  # ack2 is the (now whitelisted) clean fallback
async def test_2_32_with_getio_timeout_or_other_ack_is_not_accepted(text, getio_mode):
    st = hypothetical_2_32_state(text)
    st.f3_getio_mode = getio_mode
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice):
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


# ------------------------------------------------------------------------------------------------
# Independent QA findings (Codex): (1) only a clean ACK 02 on getio proves "unsupported"; other ACKs fail closed.
# (2) every full cycle must re-verify the F3 counts/text, not only FA/uptime.
# ------------------------------------------------------------------------------------------------
LEGACY_TEXT_4_4 = "Quido ETH 4/4; v0254.02.07; f66 97; t1"


def legacy_state(getio_mode):
    st = sim_state(n_in=4, n_out=4)
    st.string = LEGACY_TEXT_4_4
    st.f3_getio_mode = getio_mode
    return st


@pytest.mark.parametrize("ack", [1, 3, 4])
async def test_probe_getio_error_other_than_ack2_is_not_the_legacy_fallback(ack):
    sim = await QuidoSim(legacy_state(f"ack{ack}")).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
        assert str(err.value) == "unsupported_device"
    finally:
        await sim.stop()


@pytest.mark.parametrize("ack", [1, 3, 4])
async def test_runtime_getio_error_other_than_ack2_never_becomes_ready(ack):
    r = Rig(state=legacy_state(f"ack{ack}"), expected="0254-4242", inputs={}, outputs={})
    await r.start()
    try:
        assert not r.rt.state.ready and r.rt.state.fatal == "unsupported_device" and r.sim.writes == []
    finally:
        await r.stop()


async def test_explicit_ack2_getio_fallback_stays_ready_over_repeated_cycles():
    r = Rig(state=legacy_state("ack2"), expected="0254-4242", inputs={}, outputs={}, poll=60)
    await r.start()
    try:
        assert r.rt.state.ready
        for _ in range(3):
            await r.rt._cycle()
        assert r.rt.state.ready and r.rt.state.fatal is None
    finally:
        await r.stop()


def _grow_inputs(r, n):
    r.state.inputs = [False] * n
    r.state.counters = [0] * n
    r.state.counter_modes = [3] * n


async def test_every_cycle_detects_changed_input_count_when_getio_and_text_agree():
    r = Rig(state=sim_state(8, 8), poll=60, expected_counts=(8, 8, 0), inputs={}, outputs={})
    await r.start()
    try:
        assert r.rt.state.ready
        _grow_inputs(r, 9)
        r.state.string = "Quido ETH 9/8; v0254.02.07; f66 97; t0"
        await r.rt._cycle()
        assert r.rt.state.fatal == "capabilities_changed" and not r.rt.state.ready and r.sim.writes == []
    finally:
        await r.stop()


async def test_every_cycle_detects_changed_output_and_thermometer_counts():
    for outs, therm, text in ((9, 0, "Quido ETH 8/9; v0254.02.07; f66 97; t0"), (8, 1, "Quido ETH 8/8; v0254.02.07; f66 97; t1")):
        r = Rig(state=sim_state(8, 8), poll=60, inputs={}, outputs={})
        await r.start()
        try:
            r.state.outputs = [False] * outs
            r.state.thermometers = therm
            r.state.string = text
            await r.rt._cycle()
            assert r.rt.state.fatal == "capabilities_changed" and r.sim.writes == []
        finally:
            await r.stop()


@pytest.mark.parametrize("which", ["text_only", "getio_only"])
async def test_every_cycle_quarantines_mismatching_f3_counts_and_text(which):
    r = Rig(state=sim_state(8, 8), poll=60, inputs={}, outputs={})
    await r.start()
    try:
        assert r.rt.state.ready
        if which == "text_only":
            r.state.string = "Quido ETH 9/8; v0254.02.07; f66 97; t0"
        else:
            _grow_inputs(r, 9)
        await r.rt._cycle()
        assert r.rt.state.fatal == "unsupported_device" and not r.rt.state.ready and r.sim.writes == []
    finally:
        await r.stop()


async def test_cycle_fa_binding_is_still_checked_and_wins_over_f3():
    r = Rig(state=sim_state(8, 8), poll=60, inputs={}, outputs={})
    await r.start()
    try:
        r.state.item = 9999
        await r.rt._cycle()
        assert r.rt.state.fatal == "identity_mismatch" and r.sim.writes == []
    finally:
        await r.stop()


async def test_a_transient_f3_timeout_in_a_cycle_is_a_communication_error_not_a_quarantine():
    r = Rig(state=sim_state(8, 8), poll=60, inputs={}, outputs={})
    await r.start()
    try:
        r.state.f3_text_mode = "silent"
        await r.rt._cycle()
        assert r.rt.state.fatal is None and r.rt.state.ready
        r.state.f3_text_mode = "ok"
        await r.rt._cycle()
        assert r.rt.state.fatal is None and r.rt.state.ready
    finally:
        await r.stop()


# ------------------------------------------------------------------------------------------------
# Independent QA fix01: a successfully read CHANGED FA must never be discarded because a later F3 request in the
# same cycle times out. It quarantines immediately, before any further request or action; with an unchanged FA the
# timeout stays a transient communication error.
# ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("silent_form", ["f3_getio_mode", "f3_text_mode"])
async def test_changed_fa_followed_by_an_f3_timeout_quarantines_immediately_before_any_later_request(silent_form):
    r = Rig(state=sim_state(8, 8), poll=60, inputs={}, outputs={})
    await r.start()
    try:
        assert r.rt.state.ready and r.rt.link.identity_ok
        r.state.item = 9999  # another unit now answers
        setattr(r.state, silent_form, "silent")
        mark = len(r.sim.requests)
        await r.rt._cycle()
        assert r.rt.state.fatal == "identity_mismatch" and not r.rt.state.ready
        assert r.rt.link.identity_ok is False and not r.rt.link.online
        later = [inst for inst, _, _ in r.sim.requests[mark:]]
        assert later[:1] == [0xFA] and not (set(later) - {0xFA}), later  # nothing at all after the FA read
        assert r.sim.writes == [] and r.sim.notif_writes == [] and r.sim.counter_writes == []
    finally:
        await r.stop()


@pytest.mark.parametrize("silent_form", ["f3_getio_mode", "f3_text_mode"])
async def test_unchanged_fa_with_an_f3_timeout_stays_a_transient_error_and_keeps_the_binding(silent_form):
    r = Rig(state=sim_state(8, 8), poll=60, inputs={}, outputs={})
    await r.start()
    try:
        setattr(r.state, silent_form, "silent")
        await r.rt._cycle()
        assert r.rt.state.fatal is None and r.rt.state.ready and r.rt.link.identity_ok
        assert r.sim.writes == []
    finally:
        await r.stop()
