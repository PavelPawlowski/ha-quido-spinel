"""Raw input state: main binary inputs expose ``inverted`` (bool) and ``raw_state`` (bool before inversion, None when the
input is unavailable/unknown); the diagnostic "Raw state" entity of button/counter inputs shows the real raw level.
Real in-process Home Assistant + loopback simulator only."""

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import wait_for
from tests.ha.test_entities import FP, eid, load


def _main(hass, ch=1):
    return hass.states.get(eid(hass, "binary_sensor", "input", ch, "binary"))


@pytest.mark.parametrize("invert", [False, True])
async def test_main_binary_input_exposes_inverted_and_raw_before_negation(hass, sim, invert):
    await load(hass, sim, {"inputs": {"1": {"profile": "binary", "invert": invert}}})
    st = _main(hass)
    assert st.attributes["inverted"] is invert
    assert st.attributes["raw_state"] is False and st.state == ("on" if invert else "off")
    await sim.notify_single(1, True)
    await wait_for(lambda: _main(hass).attributes.get("raw_state") is True)
    st = _main(hass)
    assert st.attributes["inverted"] is invert and st.state == ("off" if invert else "on")  # the main state still respects invert


async def test_raw_state_is_none_when_unavailable_and_fresh_again_after_reconnect(hass, sim):
    await load(hass, sim, {"inputs": {"1": {"profile": "binary", "invert": True}}})
    assert _main(hass).attributes["raw_state"] is False
    await sim.drop_connection()
    await wait_for(lambda: _main(hass).state == "unavailable")
    assert _main(hass).attributes.get("raw_state") is None  # never the last value presented as fresh
    sim.state.inputs[0] = True  # changes while the link is down
    await wait_for(lambda: _main(hass).state != "unavailable", timeout=20)
    await wait_for(lambda: _main(hass).attributes.get("raw_state") is True)
    assert _main(hass).state == "off"  # raw True, inverted


async def test_raw_state_is_none_when_the_snapshot_is_not_ready(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary", "invert": True}}})
    rt = entry.runtime_data.runtime
    rt._ready = False
    rt._publish()
    await hass.async_block_till_done()
    assert _main(hass).state == "unavailable" and _main(hass).attributes.get("raw_state") is None


async def test_raw_state_is_none_when_the_data_is_missing_while_the_entity_is_available(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    ent = next(e for e in hass.data["binary_sensor"].entities if e.unique_id == f"{FP}_input_1_binary")
    from unittest.mock import patch

    class _S:
        inputs = None
        ready = True
        fatal = False
        connected = True
        groups = entry.runtime_data.runtime.state.groups

    with patch.object(type(entry.runtime_data.runtime), "state", property(lambda self: _S)):
        assert ent.is_on is None and ent.extra_state_attributes["raw_state"] is None


@pytest.mark.parametrize("invert", [False, True])
@pytest.mark.parametrize("profile", ["gestures", "counter"])
async def test_diagnostic_raw_entity_shows_the_real_raw_level_in_both_invert_modes(hass, sim, profile, invert):
    opts = {"inputs": {"2": {"profile": profile, "invert": invert, **({"unit_kind": "energy", "coefficient": 1000.0} if profile == "counter" else {})}}}
    entry = await load(hass, sim, opts)
    reg = er.async_get(hass)
    e = eid(hass, "binary_sensor", "input", 2, "raw")
    ent = reg.async_get(e)
    assert ent.disabled_by is er.RegistryEntryDisabler.INTEGRATION and ent.entity_category is er.EntityCategory.DIAGNOSTIC
    reg.async_update_entity(e, disabled_by=None)  # the user enables it
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(e).state == "off"  # wire low is "off" whatever the invert option says
    await sim.notify_single(2, True)
    await wait_for(lambda: hass.states.get(e).state == "on")  # wire high is "on" whatever the invert option says
    assert "raw_state" not in hass.states.get(e).attributes and "inverted" not in hass.states.get(e).attributes


async def test_switching_profiles_keeps_one_entity_per_role_and_the_user_enabled_state(hass, sim):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures", "invert": True}}})
    reg = er.async_get(hass)
    raw_e = eid(hass, "binary_sensor", "input", 2, "raw")
    reg.async_update_entity(raw_e, disabled_by=None)
    for profile in ("binary", "gestures", "counter", "binary"):
        extra = {"unit_kind": "energy", "coefficient": 1000.0} if profile == "counter" else {}
        hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": profile, "invert": True, **extra}}})
        await hass.async_block_till_done()
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        mine = [e for e in reg.entities.values() if e.platform == DOMAIN and e.unique_id.startswith(f"{FP}_input_2_") and e.domain == "binary_sensor"]
        assert len({e.unique_id for e in mine}) == len(mine) and len({e.entity_id for e in mine}) == len(mine)
        roles = {e.unique_id.rsplit("_", 1)[1] for e in mine}
        assert roles <= {"binary", "raw"}
        if profile != "binary":
            raw = reg.async_get(raw_e)
            assert raw is not None and raw.disabled_by is None and raw.entity_category is er.EntityCategory.DIAGNOSTIC
