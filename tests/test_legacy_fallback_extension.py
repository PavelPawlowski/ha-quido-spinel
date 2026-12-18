"""Owner-approved legacy getio fallback extension: EXACT model literals, validated FA + valid Quido F3 text,
CLEAN ACK 0x02 on getio only.

ALL fixture values here (FA types, unit numbers, firmware cores) are FICTIONAL synthetic loopback data, except the
literal F3 strings the owner reported from a UI (100/3 v0237.03.36, 2/32 v0264.03.35 / v0264.04.46), which are used
only as TEXT input. This proves parsing/validation only: it is NO proof that any physical Quido answers the way the
simulator does, and no hardware support is claimed. Expected I/O values and advertised thermometer counts are
hard-coded below, independent of the production parser.

Evidence classes (see docs/en/support.md): catalog/manual model tables (official Papouch pages) are MODEL evidence;
what a historic firmware answers to 0xF3 / getio is UNKNOWN and is not inferred from them.
"""

import pytest

from custom_components.quido_spinel.runtime import LEGACY_WHITELIST, UnsupportedDevice, probe_device
from tests.tcp_simulator import QuidoSim, SimState
from custom_components.quido_spinel.controller import OutputConfig
from tests.test_runtime import Rig

# (exact literal model, inputs, outputs) -- hard-coded from the owner's list, NOT derived from production
OWNER_ETH = [
    ("Quido ETH 3/0", 3, 0),
    ("Quido ETH 10/1", 10, 1),
    ("Quido ETH 4/4", 4, 4),
    ("Quido ETH 8/8", 8, 8),
    ("Quido ETH 30/3", 30, 3),
    ("Quido ETH 60/3", 60, 3),
    ("Quido ETH 100/3", 100, 3),
    ("Quido ETH 0/2", 0, 2),
    ("Quido ETH 2/2", 2, 2),
    ("Quido ETH 2/16", 2, 16),
    ("Quido ETH 2/32", 2, 32),
]
FICTIONAL_TYPE = 457
FICTIONAL_UNIT = 6001


def state(n_in, n_out, text, getio="ack2"):
    return SimState(
        product=FICTIONAL_TYPE,
        item=FICTIONAL_UNIT,
        inputs=[False] * n_in,
        outputs=[False] * n_out,
        counters=[0] * n_in,
        counter_modes=[3] * n_in,
        string=text,
        f3_getio_mode=getio,
    )


async def probe(st):
    sim = await QuidoSim(st).start()
    try:
        return await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


async def probe_error(st):
    sim = await QuidoSim(st).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
        return str(err.value)
    finally:
        await sim.stop()


def test_whitelist_is_exactly_the_eleven_owner_literals():
    assert LEGACY_WHITELIST == frozenset(name for name, _, _ in OWNER_ETH)
    assert len(LEGACY_WHITELIST) == 11


@pytest.mark.parametrize("name,n_in,n_out", OWNER_ETH)
@pytest.mark.parametrize("tfield,expected_t", [("; t1", 1), ("; t0", 0), ("", 0)])  # advertised t1 / t0 / no t-field
async def test_exact_literal_with_clean_ack2_getio_is_accepted_with_counts_from_the_text(name, n_in, n_out, tfield, expected_t):
    ident = await probe(state(n_in, n_out, f"{name}; v0254.02.07; f66 97{tfield}"))
    assert (ident.inputs, ident.outputs, ident.thermometers) == (n_in, n_out, expected_t)
    assert ident.fingerprint == f"{FICTIONAL_TYPE:04d}-{FICTIONAL_UNIT}"  # FA identity, never the text


@pytest.mark.parametrize(
    "text,n_in,n_out,t,core,hw,sw",
    [
        ("Quido ETH 100/3; v0237.03.36; f66 97; t1", 100, 3, 1, 237, 3, 36),
        ("Quido ETH 2/32; v0264.03.35; f66 97; t1", 2, 32, 1, 264, 3, 35),
        ("Quido ETH 2/32; v0264.04.46; f66 97; t1", 2, 32, 1, 264, 4, 46),
    ],
)
async def test_the_three_owner_reported_ui_strings_are_accepted_by_the_fallback_with_exact_parsing(text, n_in, n_out, t, core, hw, sw):
    ident = await probe(state(n_in, n_out, text))
    assert (ident.inputs, ident.outputs, ident.thermometers, ident.hw_version, ident.sw_version) == (n_in, n_out, t, hw, sw)
    assert ident.fingerprint != f"{core:04d}-{FICTIONAL_UNIT}"


async def test_30_3_with_fa_451_and_text_core_230_is_accepted_by_the_fallback():
    st = state(30, 3, "Quido ETH 30/3; v0230.04.53; f66 97; t1")
    st.product = 451
    ident = await probe(st)
    assert (ident.inputs, ident.outputs, ident.thermometers) == (30, 3, 1)
    assert ident.fingerprint == f"0451-{FICTIONAL_UNIT}"


async def test_usb_4_4_is_no_longer_accepted_eth_only():
    assert await probe_error(state(4, 4, "Quido USB 4/4; v0253.04.48; f66 97; t1")) == "unsupported_model"


@pytest.mark.parametrize(
    "text,n_in,n_out",
    [
        ("Quido ETH 3/1; v0254.02.07; f66 97; t1", 3, 1),  # near miss of 3/0
        ("Quido ETH 10/2; v0254.02.07; f66 97; t1", 10, 2),
        ("Quido ETH 2/3; v0254.02.07; f66 97; t1", 2, 3),
        ("Quido ETH 4/8; v0254.02.07; f66 97; t1", 4, 8),
        ("Quido ETH 8/4; v0254.02.07; f66 97; t1", 8, 4),
        ("Quido ETH 100/32; v0254.02.07; f66 97; t1", 100, 32),
        ("Quido ETH 16/2; v0254.02.07; f66 97; t1", 16, 2),  # reversed 2/16
        ("Quido ETH 5/5; v0254.02.07; f66 97; t1", 5, 5),  # unrelated combination
        ("Quido ETH 03/0; v0254.02.07; f66 97; t1", 3, 0),  # not the exact literal (leading zero)
        ("Quido  ETH 3/0; v0254.02.07; f66 97; t1", 3, 0),  # double space
        ("quido ETH 3/0; v0254.02.07; f66 97; t1", 3, 0),  # case
        ("Quido USB 8/8; v0254.02.07; f66 97; t1", 8, 8),  # USB is only 4/4
        ("Quido WIFI 4/4; v0254.02.07; f66 97; t1", 4, 4),
        ("Widget ETH 4/4; v0254.02.07; f66 97; t1", 4, 4),
    ],
)
async def test_near_miss_and_unrelated_texts_are_not_in_the_fallback(text, n_in, n_out):
    # exact "Quido ETH" family with a non-listed combination -> unsupported_device; any other family -> unsupported_model
    expected = "unsupported_device" if text.startswith("Quido ETH ") else "unsupported_model"
    assert await probe_error(state(n_in, n_out, text)) == expected


@pytest.mark.parametrize("text", ["garbage", "Quido ETH 4/4", "Quido ETH 4/4; v0254.02.07", "Quido ETH; v0254.02.07; f66 97; t1", ""])
async def test_malformed_text_is_rejected_even_with_clean_ack2_getio(text):
    assert await probe_error(state(4, 4, text)) == "identity_text_unavailable"


@pytest.mark.parametrize("getio", ["silent", "ack1", "ack3", "ack4"])
@pytest.mark.parametrize("name,n_in,n_out", [OWNER_ETH[0], OWNER_ETH[4], OWNER_ETH[7]])
async def test_getio_timeout_or_other_ack_never_enables_the_fallback(name, n_in, n_out, getio):
    err = await probe_error(state(n_in, n_out, f"{name}; v0254.02.07; f66 97; t1", getio=getio))
    assert err in {"unsupported_device", "identification failed: RequestTimeout"}


async def test_text_refused_or_silent_with_ack2_getio_is_rejected():
    for mode in ("ack2", "silent"):
        st = state(4, 4, "Quido ETH 4/4; v0254.02.07; f66 97; t1")
        st.f3_text_mode = mode
        assert await probe_error(st) == "identity_text_unavailable"


# ------------------------------------------------------------------ runtime: stable identity, reconnect binding
@pytest.mark.parametrize("name,n_in,n_out", OWNER_ETH)
async def test_runtime_ready_stable_fingerprint_and_reconnect_binding_for_every_literal(name, n_in, n_out):
    fp = f"{FICTIONAL_TYPE:04d}-{FICTIONAL_UNIT}"
    r = Rig(state=state(n_in, n_out, f"{name}; v0254.02.07; f66 97; t1"), expected=fp, inputs={}, outputs={}, poll=60)
    r.outputs = {1: OutputConfig(type="switch")} if n_out else {}  # Rig's default would configure output 1 even on 3/0
    await r.start()
    try:
        st = r.rt.state
        assert st.ready and st.fatal is None and st.identity.fingerprint == fp
        assert (st.identity.inputs, st.identity.outputs) == (n_in, n_out)
        await r.rt._cycle()
        assert r.rt.state.ready and r.rt.state.identity.fingerprint == fp
        r.state.item = FICTIONAL_UNIT + 1  # another unit appears on reconnect / next cycle
        await r.rt._cycle()
        assert r.rt.state.fatal == "identity_mismatch" and r.sim.writes == []
    finally:
        await r.stop()


# ------------------------------------------------------------------ thermometer field strictness (independent QA)
# A field that starts with "t" is a thermometer field and must be exactly "t" + ASCII digits; anything else fails
# closed. Absent t and unknown future extension fields (not starting with "t") keep their existing meaning
# (no thermometer information => 0). Fictional fixture values; loopback only.
BASE = "Quido ETH 3/0; v0230.04.53; f66 97"


@pytest.mark.parametrize("field", ["tfoo", "t-1", "t1junk", "t", "t+1", "t1.5", "t 1", "t1 2", "t٣"])
@pytest.mark.parametrize("getio", ["ack2", "ok"])
async def test_malformed_thermometer_like_field_fails_closed(field, getio):
    err = await probe_error(state(3, 0, f"{BASE}; {field}", getio=getio))
    assert err == "identity_text_unavailable"


async def test_malformed_thermometer_field_after_an_unknown_extension_field_fails_closed():
    assert await probe_error(state(3, 0, f"{BASE}; x7; tfoo")) == "identity_text_unavailable"


async def test_two_thermometer_fields_are_rejected_as_ambiguous():
    assert await probe_error(state(3, 0, f"{BASE}; t1; t2")) == "identity_text_unavailable"


@pytest.mark.parametrize(
    "tail,expected_t",
    [("", 0), ("; t0", 0), ("; t1", 1), ("; t12", 12), ("; x7", 0), ("; x7; t1", 1), ("; e2; sn", 0)],
)
async def test_absent_t_and_unknown_future_extension_fields_keep_their_meaning(tail, expected_t):
    ident = await probe(state(3, 0, f"{BASE}{tail}"))
    assert (ident.inputs, ident.outputs, ident.thermometers) == (3, 0, expected_t)


# ------------------------------------------------------------------ thermometer count bounds and text/getio agreement
# getio carries the thermometer count in ONE byte, so a text "t" above 255 can never be a valid count. No device
# specific maximum is implied: 255 is only the representable ceiling. Fictional fixtures, loopback only.


@pytest.mark.parametrize("digits", ["256", "999", "1000", "1000000", "0256", "9" * 5000])
@pytest.mark.parametrize("getio", ["ack2", "ok"])
async def test_unreasonable_thermometer_count_in_the_text_is_rejected_safely(digits, getio):
    assert await probe_error(state(3, 0, f"{BASE}; t{digits}", getio=getio)) == "identity_text_unavailable"


@pytest.mark.parametrize("value", [0, 1, 12, 255])
async def test_representable_thermometer_counts_are_still_accepted_on_the_fallback(value):
    ident = await probe(state(3, 0, f"{BASE}; t{value}"))
    assert ident.thermometers == value


def getio_state(n_in, n_out, text, getio_therm):
    st = state(n_in, n_out, text, getio="ok")
    st.thermometers = getio_therm
    return st


@pytest.mark.parametrize("text_t,getio_t", [(1, 0), (0, 1), (2, 1), (1, 2), (255, 0)])
async def test_present_text_t_that_disagrees_with_getio_is_rejected(text_t, getio_t):
    assert await probe_error(getio_state(3, 1, f"Quido ETH 3/1; v0230.04.53; f66 97; t{text_t}", getio_t)) == "unsupported_device"


@pytest.mark.parametrize("value", [0, 1, 7])
async def test_matching_text_t_and_getio_are_accepted(value):
    ident = await probe(getio_state(30, 3, f"Quido ETH 30/3; v0230.04.53; f66 97; t{value}", value))
    assert ident.thermometers == value


@pytest.mark.parametrize("getio_t", [0, 1, 5])
async def test_absent_text_t_is_permitted_and_getio_supplies_the_count(getio_t):
    ident = await probe(getio_state(30, 3, "Quido ETH 30/3; v0230.04.53; f66 97", getio_t))
    assert ident.thermometers == getio_t


async def test_a_text_getio_thermometer_disagreement_in_a_later_cycle_quarantines():
    st = getio_state(8, 8, "Quido ETH 8/8; v0254.02.07; f66 97; t1", 1)
    r = Rig(state=st, expected=f"{FICTIONAL_TYPE:04d}-{FICTIONAL_UNIT}", inputs={}, outputs={}, poll=60)
    await r.start()
    try:
        assert r.rt.state.ready
        r.state.string = "Quido ETH 8/8; v0254.02.07; f66 97; t0"  # text now disagrees with getio's 1
        await r.rt._cycle()
        assert r.rt.state.fatal == "unsupported_device" and not r.rt.state.ready and r.sim.writes == []
    finally:
        await r.stop()


# ------------------------------------------------------------------ leading zeros: no narrowing of the digit grammar
# The former grammar was "t" + any number of ASCII digits. Arbitrary zero padding stays valid; only the SIGNIFICANT
# digits (after stripping leading zeros) are bounded (<= 255, so at most 3 significant digits), and nothing huge is
# ever converted. Fictional fixtures, loopback only.


@pytest.mark.parametrize(
    "digits,value",
    [("0001", 1), ("00001", 1), ("01", 1), ("001", 1), ("0255", 255), ("000255", 255), ("0" * 900 + "1", 1), ("0" * 900, 0), ("0000", 0)]  # 900 zeros: the largest padding that still fits one frame (MAX_FRAME_BYTES 1024),
)
@pytest.mark.parametrize("getio", ["ack2", "ok"])
async def test_zero_padded_thermometer_counts_keep_their_numeric_value(digits, value, getio):
    st = state(3, 0, f"{BASE}; t{digits}", getio=getio)
    st.thermometers = value  # the getio byte (ignored by the fallback, compared on the getio path)
    ident = await probe(st)
    assert ident.thermometers == value


@pytest.mark.parametrize("digits", ["0256", "00256", "0" * 900 + "256", "0" * 900 + "1000", "1" + "0" * 800, "0" * 100 + "9" * 800])
@pytest.mark.parametrize("getio", ["ack2", "ok"])
async def test_zero_padded_or_huge_values_above_255_are_still_rejected(digits, getio):
    assert await probe_error(state(3, 0, f"{BASE}; t{digits}", getio=getio)) == "identity_text_unavailable"


async def test_zero_padded_value_is_compared_numerically_with_getio():
    st = state(3, 0, f"{BASE}; t0001", getio="ok")
    st.thermometers = 2  # numerically 1 != 2
    assert await probe_error(st) == "unsupported_device"


@pytest.mark.parametrize("padding", [5000])
async def test_text_beyond_the_frame_bound_never_arrives_and_is_rejected(padding):
    # payload framing is bounded (MAX_FRAME_BYTES 1024 / 16-bit length): such a text is not a valid response at all
    assert await probe_error(state(3, 0, f"{BASE}; t" + "0" * padding + "1", getio="ack2")) == "identity_text_unavailable"


# ------------------------------------------------------------------ the proper split of the thermometer-change quarantine
# (characterization of existing behaviour; the older independent test that expects capabilities_changed changes only
# getio's byte and leaves the text at t0, which is an INCONSISTENT pair and therefore a different reason.)
@pytest.mark.parametrize(
    "new_text_t,new_getio_t,reason",
    [(1, 1, "capabilities_changed"), (0, 1, "unsupported_device"), (1, 0, "unsupported_device")],
)
async def test_thermometer_change_quarantine_reason_depends_on_text_getio_consistency(new_text_t, new_getio_t, reason):
    from tests.test_runtime import sim_state

    r = Rig(state=sim_state(8, 8, therm=0), expected="0254-4242", expected_counts=(8, 8, 0), inputs={}, outputs={}, poll=60)
    await r.start()
    try:
        assert r.rt.state.ready
        r.state.string = f"Quido ETH 8/8; v0254.02.07; f66 97; t{new_text_t}"
        r.state.thermometers = new_getio_t
        await r.rt._cycle()
        assert r.rt.state.fatal == reason and not r.rt.state.ready and r.sim.writes == []
    finally:
        await r.stop()
