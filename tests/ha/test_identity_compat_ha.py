"""Observed identity shape (Quido ETH 30/3, FA type 451, text core 230; fictional unit number) in real HA registries."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry
from tests.tcp_simulator import QuidoSim
from tests.test_identity_compat import FICTIONAL_UNIT, eth_30_3_state

FP = f"0451-{FICTIONAL_UNIT}"


async def test_registry_and_entity_ids_derive_from_manufacturing_type_and_unit(hass):
    sim = await QuidoSim(eth_30_3_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (30, 3, 1))
        assert await setup_entry(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        reg = dr.async_get(hass)
        parent = reg.async_get_device_by_identifier((DOMAIN, FP), entry.entry_id)
        assert parent is not None
        for kind, n in (("input", 30), ("output", 3)):
            for i in range(1, n + 1):
                child = reg.async_get_child_device_by_identifier((DOMAIN, f"{FP}:{kind}:{i}"), entry.entry_id)
                assert child is not None and child.parent_device_id == parent.id
        uids = {e.unique_id for e in er.async_get(hass).entities.values() if e.platform == DOMAIN}
        assert uids and all(u.startswith(f"{FP}_") for u in uids)
        assert not any("0230" in u for u in uids)  # the F3 text core never becomes an identifier
        assert sim.writes == []
    finally:
        await sim.stop()


async def test_other_unit_on_the_address_does_not_load_nor_touch_registry_ids(hass):
    state = eth_30_3_state()
    state.item = FICTIONAL_UNIT + 1
    sim = await QuidoSim(state).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (30, 3, 1))
        assert not await setup_entry(hass, entry)
        assert entry.state is ConfigEntryState.SETUP_ERROR
        reg = dr.async_get(hass)
        assert reg.async_get_device_by_identifier((DOMAIN, f"0451-{FICTIONAL_UNIT + 1}"), entry.entry_id) is None
        assert sim.writes == []
    finally:
        await sim.stop()


# ---------------------------------------------------------------- fail-closed UI errors (user + reconfigure flow)
import json  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from homeassistant import config_entries  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402


@pytest.mark.parametrize("mode", ["ack2", "silent"])
async def test_user_flow_without_a_usable_f3_text_shows_the_dedicated_error_and_never_writes(hass, mode):
    state = eth_30_3_state()
    state.f3_text_mode = mode
    sim = await QuidoSim(state).start()
    try:
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
        assert r["errors"] == {"base": "identity_text_unavailable"}
        assert sim.writes == []
    finally:
        await sim.stop()


async def test_user_flow_non_quido_model_shows_the_eth_only_error(hass):
    state = eth_30_3_state()
    state.string = "Widget ETH 30/3; v0230.04.53; f66 97; t1"
    sim = await QuidoSim(state).start()
    try:
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["errors"] == {"base": "unsupported_model"}  # ETH-only decision 2026-12-02
    finally:
        await sim.stop()


async def test_user_flow_accepts_fa_451_with_text_230_and_creates_the_manufacturing_identity(hass):
    sim = await QuidoSim(eth_30_3_state()).start()
    try:
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["step_id"] == "confirm"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
        assert r["type"] is FlowResultType.CREATE_ENTRY and r["data"]["fingerprint"] == FP
        assert r["data"]["counts"] == [30, 3, 1]
        await hass.async_block_till_done(wait_background_tasks=True)
    finally:
        await sim.stop()


def test_dedicated_error_is_translated_in_english_and_czech_and_invites_reports_without_identifiers():
    root = Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "translations"
    for lang, needles in (("en", ("older", "report")), ("cs", ("starší", "nahlaste"))):
        text = json.loads((root / f"{lang}.json").read_text(encoding="utf-8"))["config"]["error"]["identity_text_unavailable"]
        assert all(n in text for n in needles)
        assert "0xF3" in text
