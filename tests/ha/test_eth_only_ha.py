"""Quido ETH only: the config flows (user and reconfigure) show the dedicated ETH-only error; fictional loopback data."""

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry
from tests.tcp_simulator import QuidoSim
from tests.test_eth_only import FP_TYPE, FP_UNIT, st

TEXTS = ["Quido USB 4/4; v0253.04.48; f66 97; t1", "Quido RS 4/4; v0240.04.50; f66 97; t1", "Quido ETHX 4/4; v0240.04.50; f66 97; t1"]


@pytest.mark.parametrize("text", TEXTS)
@pytest.mark.parametrize("getio", ["ok", "ack2"])
async def test_user_flow_shows_the_eth_only_error_and_never_writes(hass, text, getio):
    sim = await QuidoSim(st(4, 4, text, getio=getio)).start()
    try:
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "unsupported_model"}
        assert sim.writes == []
    finally:
        await sim.stop()


async def test_reconfigure_flow_shows_the_eth_only_error(hass):
    good = await QuidoSim(st(4, 4, "Quido ETH 4/4; v0254.02.07; f66 97; t1")).start()
    bad = await QuidoSim(st(4, 4, TEXTS[0])).start()
    try:
        entry = make_entry(f"{FP_TYPE:04d}-{FP_UNIT}", "127.0.0.1", good.port, (4, 4, 1))
        assert await setup_entry(hass, entry)
        r = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
        )
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": bad.port})
        assert r["errors"] == {"base": "unsupported_model"} and entry.data["port"] == good.port
        assert bad.writes == []
    finally:
        await good.stop()
        await bad.stop()
