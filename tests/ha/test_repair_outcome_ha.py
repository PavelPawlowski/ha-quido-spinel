"""Repairs notification flow: success only after the CURRENT policy is verified (real HA core + loopback sim)."""

from homeassistant.helpers import issue_registry as ir

from custom_components.quido_spinel import repairs
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import bind_repair_flow, make_entry, setup_entry
from tests.ha.test_notification_ha import FP, GEST, sim_with


async def _flow(hass, iid, issue):
    flow = await repairs.async_create_fix_flow(hass, iid, issue.data)
    bind_repair_flow(flow, hass, iid)
    await flow.async_step_init()
    return flow


async def test_persisting_read_failure_keeps_the_form_and_the_issue_and_writes_nothing(hass):
    sim = await sim_with(notif_enabled=0).start()
    sim.error_replies[0x11] = (5, b"")
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"notification_management": "automatic", **GEST})
        assert await setup_entry(hass, entry)
        iid = f"notification_config_{entry.entry_id}"
        flow = await _flow(hass, iid, ir.async_get(hass).issues[(DOMAIN, iid)])
        result = await flow.async_step_confirm({})
        assert result["type"].value == "form"
        assert result["errors"] == {"base": "still_failing"}
        assert result["description_placeholders"]["error"] == "read_failed"
        assert (DOMAIN, iid) in ir.async_get(hass).issues
        assert not sim.notif_writes
    finally:
        await sim.stop()


async def test_verified_recovery_completes_the_flow_and_removes_the_issue(hass):
    sim = await sim_with(notif_enabled=0).start()
    sim.error_replies[0x11] = (5, b"")
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"notification_management": "automatic", **GEST})
        assert await setup_entry(hass, entry)
        iid = f"notification_config_{entry.entry_id}"
        flow = await _flow(hass, iid, ir.async_get(hass).issues[(DOMAIN, iid)])
        del sim.error_replies[0x11]
        result = await flow.async_step_confirm({})
        assert result["type"].value == "create_entry"
        assert entry.runtime_data.runtime.state.notif.error is None
        assert (DOMAIN, iid) not in ir.async_get(hass).issues
    finally:
        await sim.stop()
