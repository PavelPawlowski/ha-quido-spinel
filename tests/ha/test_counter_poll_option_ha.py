"""counter_poll_interval option: options UI, setup wiring, diagnostics (real HA core + loopback simulator)."""

import pytest
from homeassistant.data_entry_flow import InvalidData

from custom_components.quido_spinel.diagnostics import async_get_config_entry_diagnostics
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import FP


async def general(hass, entry):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "general"})


async def test_setup_wires_both_intervals_and_the_general_default_stays_thirty(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {})
    assert await setup_entry(hass, entry)
    cfg = entry.runtime_data.runtime.cfg
    assert (cfg.poll_interval, cfg.counter_poll_interval) == (30, 5)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["poll_interval"] == 30 and diag["counter_poll_interval"] == 5


async def test_options_form_offers_the_counter_interval_validates_it_and_stores_it(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"poll_interval": 20, "counter_poll_interval": 7})
    assert await setup_entry(hass, entry)
    assert entry.runtime_data.runtime.cfg.counter_poll_interval == 7
    r = await general(hass, entry)
    keys = {str(k): k for k in r["data_schema"].schema}
    assert keys["counter_poll_interval"].default() == 7 and keys["poll_interval"].default() == 20
    with pytest.raises(InvalidData):  # the number selector itself refuses 61 before the handler runs
        await hass.config_entries.options.async_configure(
            r["flow_id"], {"poll_interval": 20, "counter_poll_interval": 61, "notification_management": "preserve"}
        )
    ok = await hass.config_entries.options.async_configure(
        r["flow_id"], {"poll_interval": 20, "counter_poll_interval": 3, "notification_management": "preserve"}
    )
    assert ok["type"].value == "create_entry" and ok["data"]["counter_poll_interval"] == 3 and ok["data"]["poll_interval"] == 20


async def test_diagnostics_keep_received_notifications_separate_from_the_configuration_state(hass, sim):
    sim.error_replies[0x11] = (5, b"")
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {})
    assert await setup_entry(hass, entry)
    await sim.notify_single(2, True)
    from tests.ha.harness import wait_for

    await wait_for(lambda: entry.runtime_data.runtime.stats.notifications == 1)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["notifications"]["error"] == "read_failed" and diag["notifications"]["live_received"] == 1
    assert diag["stats"]["counter_saves"] >= 0 and "counter_save_skips" in diag["stats"]
