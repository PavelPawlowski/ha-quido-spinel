"""Rate window option and estimator in real Home Assistant (options UI, save/restore per channel, reload restarts it)."""

import pytest
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_counter_edge_ha import BASE, FP, form, open_counter
from tests.tcp_simulator import QuidoSim
from tests.ha.conftest import make_state


async def test_options_form_default_is_sixty_validates_and_saves_per_channel(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": BASE, "4": {**BASE, "rate_window_s": 120}}})
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime.cfg.inputs
        assert (rt[3].counter.rate_window_s, rt[4].counter.rate_window_s) == (60, 120)  # missing -> 60, stored -> 120
        r = await open_counter(hass, entry, "3")
        keys = {str(k): k for k in r["data_schema"].schema}
        assert keys["rate_window_s"].default() == 60
        with pytest.raises(InvalidData):  # the number selector refuses it before the handler runs
            await hass.config_entries.options.async_configure(r["flow_id"], form(rate_window_s=5))
        done = await hass.config_entries.options.async_configure(r["flow_id"], form(rate_window_s=300))
        assert done["type"] is FlowResultType.CREATE_ENTRY
        assert done["data"]["inputs"]["3"]["rate_window_s"] == 300
        assert done["data"]["inputs"]["4"]["rate_window_s"] == 120  # the other channel is untouched
        await hass.async_block_till_done(wait_background_tasks=True)
        assert sim.counter_writes == [] and sim.writes == []  # no hardware write for a window change
        assert entry.runtime_data.runtime.cfg.inputs[3].counter.rate_window_s == 300  # reloaded with the new window
    finally:
        await sim.stop()


async def test_the_option_form_shows_the_stored_value_on_reopen(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"3": {**BASE, "rate_window_s": 240}}})
        assert await setup_entry(hass, entry)
        r = await open_counter(hass, entry, "3")
        keys = {str(k): k for k in r["data_schema"].schema}
        assert keys["rate_window_s"].default() == 240
    finally:
        await sim.stop()
