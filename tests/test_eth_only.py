"""Owner decision 2026-12-02: the integration supports ONLY Quido ETH (Spinel over TCP).

The family gate lives in identity validation (probe AND runtime re-identification); the generic F3 parser stays generic.
All FA types/units are FICTIONAL synthetic loopback data; no physical support is claimed. RS/USB/WIFI texts below are
synthetic wrong-family inputs, not claimed real models.
"""

import json
from pathlib import Path

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.runtime import LEGACY_WHITELIST, UnsupportedDevice, probe_device
from tests.tcp_simulator import QuidoSim, SimState
from tests.test_runtime import Rig

FP_TYPE, FP_UNIT = 458, 6101
USB = "Quido USB 4/4; v0253.04.48; f66 97; t1"  # the manual's example string


def st(n_in, n_out, text, getio="ok", therm=1, ftype=FP_TYPE):
    return SimState(
        product=ftype,
        item=FP_UNIT,
        inputs=[False] * n_in,
        outputs=[False] * n_out,
        counters=[0] * n_in,
        counter_modes=[3] * n_in,
        thermometers=therm,
        string=text,
        f3_getio_mode=getio,
    )


async def probe(state):
    sim = await QuidoSim(state).start()
    try:
        return await probe_device("127.0.0.1", sim.port, timeout=0.3)
    finally:
        await sim.stop()


async def probe_error(state):
    sim = await QuidoSim(state).start()
    try:
        with pytest.raises(UnsupportedDevice) as err:
            await probe_device("127.0.0.1", sim.port, timeout=0.3)
        assert sim.writes == [] and sim.notif_writes == [] and sim.counter_writes == []
        return str(err.value)
    finally:
        await sim.stop()


# ---- E1 (RED): the USB 4/4 legacy fallback is gone
async def test_E1_usb_4_4_with_clean_ack2_getio_is_rejected():
    assert await probe_error(st(4, 4, USB, getio="ack2")) == "unsupported_model"


def test_E1_whitelist_is_exactly_the_eleven_eth_literals():
    assert LEGACY_WHITELIST == frozenset(
        f"Quido ETH {x}" for x in ("3/0", "10/1", "4/4", "8/8", "30/3", "60/3", "100/3", "0/2", "2/2", "2/16", "2/32")
    )


# ---- E2 (RED): other families with consistent getio
@pytest.mark.parametrize(
    "text,n_in,n_out",
    [
        (USB, 4, 4),
        ("Quido RS 2/2; v0240.04.50; f66 97; t0", 2, 2),
        ("Quido RS485 4/4; v0240.04.50; f66 97; t0", 4, 4),
        ("Quido WIFI 4/4; v0240.04.50; f66 97; t0", 4, 4),
        ("Widget ETH 4/4; v0240.04.50; f66 97; t0", 4, 4),
    ],
)
async def test_E2_other_family_with_consistent_getio_is_rejected_with_the_eth_only_error(text, n_in, n_out):
    assert await probe_error(st(n_in, n_out, text, therm=int(text.endswith("t1")))) == "unsupported_model"


# ---- E3 (RED): near miss
async def test_E3_ethx_near_miss_is_rejected():
    assert await probe_error(st(30, 3, "Quido ETHX 30/3; v0230.04.53; f66 97; t1")) == "unsupported_model"


# ---- E4: wrong case (RED for lowercase), double space, QUIDO ETH (characterization: already rejected by the prefix check)
@pytest.mark.parametrize("text", ["Quido eth 30/3; v0230.04.53; f66 97; t1", "Quido  ETH 30/3; v0230.04.53; f66 97; t1"])
async def test_E4_wrong_case_or_spacing_is_rejected(text):
    assert await probe_error(st(30, 3, text)) == "unsupported_model"


async def test_E4_characterization_all_caps_QUIDO_ETH_was_already_rejected():
    assert await probe_error(st(30, 3, "QUIDO ETH 30/3; v0230.04.53; f66 97; t1")) in {"unsupported_model", "unsupported_device"}


# ---- E5: runtime re-identification (bootstrap and cycle)
async def test_E5_bootstrap_of_an_existing_entry_whose_device_now_reports_another_family_is_quarantined():
    r = Rig(state=st(4, 4, USB), expected=f"{FP_TYPE:04d}-{FP_UNIT}", inputs={}, outputs={})
    await r.start()
    try:
        assert not r.rt.state.ready and r.rt.state.fatal == "unsupported_device" and r.sim.writes == []
    finally:
        await r.stop()


async def test_E5_a_later_cycle_that_reports_another_family_quarantines_without_writes():
    r = Rig(state=st(8, 8, "Quido ETH 8/8; v0254.02.07; f66 97; t1"), expected=f"{FP_TYPE:04d}-{FP_UNIT}", inputs={}, outputs={}, poll=60)
    await r.start()
    try:
        assert r.rt.state.ready
        r.state.string = "Quido USB 8/8; v0254.02.07; f66 97; t1"
        await r.rt._cycle()
        assert r.rt.state.fatal == "unsupported_device" and not r.rt.state.ready
        assert r.sim.writes == [] and r.sim.notif_writes == [] and r.sim.counter_writes == []
    finally:
        await r.stop()


# ---- GREEN: ETH identities stay accepted
@pytest.mark.parametrize("n", ["3/0", "10/1", "4/4", "8/8", "30/3", "60/3", "100/3", "0/2", "2/2", "2/16", "2/32"])
async def test_every_eth_literal_is_accepted_by_the_ack2_fallback(n):
    i, o = (int(x) for x in n.split("/"))
    ident = await probe(st(i, o, f"Quido ETH {n}; v0254.02.07; f66 97; t1", getio="ack2"))
    assert (ident.inputs, ident.outputs) == (i, o)


@pytest.mark.parametrize(
    "text,n_in,n_out,ftype",
    [
        ("Quido ETH 30/3; v0230.04.53; f66 97; t1", 30, 3, 451),  # the DEV identity shape: FA 451, core 230
        ("Quido ETH 100/3; v0237.03.36; f66 97; t1", 100, 3, FP_TYPE),
        ("Quido ETH 2/32; v0264.03.35; f66 97; t1", 2, 32, FP_TYPE),
        ("Quido ETH 2/32; v0264.04.46; f66 97; t1", 2, 32, FP_TYPE),
    ],
)
async def test_eth_identities_with_consistent_getio_are_accepted(text, n_in, n_out, ftype):
    ident = await probe(st(n_in, n_out, text, ftype=ftype))
    assert (ident.inputs, ident.outputs, ident.thermometers) == (n_in, n_out, 1)
    assert ident.fingerprint == f"{ftype:04d}-{FP_UNIT}"


def test_the_generic_parser_still_parses_the_manual_usb_vector():
    p = m._parse_identity(USB.encode())
    assert (p.model, p.inputs, p.outputs, p.product) == ("Quido USB", 4, 4, 253)


# ---- docs / metadata wording: no USB/RS support claims
ROOT = Path(__file__).resolve().parents[1]
CLAIM_FILES = ["README.md", "README.cs.md", "docs/en/support.md", "docs/technical/architecture.md", "hacs.json", "custom_components/quido_spinel/manifest.json"] + [
    f"custom_components/quido_spinel/translations/{x}.json" for x in ("en", "cs")
]


def test_no_usb_or_rs_support_claims_in_user_facing_files():
    import re

    bad = re.compile(r"USB|RS ?-?232|RS ?-?485|\bRS\b|WIFI|Wi-Fi", re.I)
    for rel in CLAIM_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        # the only permitted mentions are explicit "unsupported / not supported / nepodporuje" statements
        for line in text.splitlines():
            if bad.search(line):
                assert re.search(r"only|not supported|unsupported|nepodporuj|pouze|jen|není podporov", line, re.I), (rel, line[:160])


def test_display_names_state_quido_eth_spinel_tcp_only():
    for rel in ("hacs.json", "custom_components/quido_spinel/manifest.json"):
        data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert data["name"] == "Quido ETH (Spinel TCP)"
    manifest = json.loads((ROOT / "custom_components/quido_spinel/manifest.json").read_text())
    assert manifest["domain"] == "quido_spinel" and manifest["version"] == "0.1.13-beta.1"


@pytest.mark.parametrize("lang,needle", [("en", "Quido ETH"), ("cs", "Quido ETH")])
def test_unsupported_model_error_is_translated_and_states_eth_only(lang, needle):
    tr = json.loads((ROOT / f"custom_components/quido_spinel/translations/{lang}.json").read_text(encoding="utf-8"))
    text = tr["config"]["error"]["unsupported_model"]
    assert needle in text and "Spinel" in text and ("TCP" in text)
    assert needle in tr["issues"]["unsupported_device"]["description"]
