"""Channel pickers append ' (Area)' of the exact child device when its area resolves; otherwise the label is unchanged."""

from unittest.mock import patch

from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from tests.ha.harness import make_entry, setup_entry
from tests.ha.conftest import make_state
from tests.ha.test_channel_labels_ha import labels
from tests.ha.test_entities import FP, child
from tests.tcp_simulator import QuidoSim


async def _setup(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (30, 3, 0), {})
    assert await setup_entry(hass, entry)
    return entry


async def test_input_and_output_labels_append_the_area_of_the_exact_child_device(hass):
    sim = await QuidoSim(make_state(30, 3)).start()
    try:
        entry = await _setup(hass, sim)
        reg = dr.async_get(hass)
        area = ar.async_get(hass).async_create("Chodba — Přízemí ěščř")
        reg.async_update_child_device(child(hass, entry, "input", 2).id, name_by_user="PIR", area_id=area.id)
        reg.async_update_child_device(child(hass, entry, "output", 3).id, name_by_user="Čerpadlo", area_id=area.id)
        inputs, _ = await labels(hass, entry, "input_pick")
        outputs, _ = await labels(hass, entry, "output_pick")
        assert inputs["2"] == "2 — PIR (Chodba — Přízemí ěščř)"
        assert outputs["3"] == "3 — Čerpadlo (Chodba — Přízemí ěščř)"
        # no parent-area inference, no neighbour bleed
        assert "(" not in inputs["3"] and "(" not in outputs["1"]
        assert list(inputs)[:3] == ["1", "2", "3"] and len(inputs) == 30 and set(outputs) == {"1", "2", "3"}
    finally:
        await sim.stop()


async def test_parent_area_is_not_inherited_by_child_labels(hass):
    sim = await QuidoSim(make_state(30, 3)).start()
    try:
        entry = await _setup(hass, sim)
        reg = dr.async_get(hass)
        area = ar.async_get(hass).async_create("Garáž")
        kids = {child(hass, entry, k, i).id for k, n in (("input", 30), ("output", 3)) for i in range(1, n + 1)}
        parents = [d for d in dr.async_entries_for_config_entry(reg, entry.entry_id) if d.id not in kids]
        assert parents
        for d in parents:
            reg.async_update_device(d.id, area_id=area.id)
        inputs, _ = await labels(hass, entry, "input_pick")
        assert all("(" not in v for v in inputs.values())
    finally:
        await sim.stop()


async def test_unassigned_and_deleted_area_leave_the_label_unchanged_and_changes_apply_on_next_opening(hass):
    sim = await QuidoSim(make_state(30, 3)).start()
    try:
        entry = await _setup(hass, sim)
        reg = dr.async_get(hass)
        areas = ar.async_get(hass)
        dev = child(hass, entry, "input", 4)
        reg.async_update_child_device(dev.id, name_by_user="PIR")
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["4"] == "4 — PIR"  # unassigned
        a1, a2 = areas.async_create("Kuchyň"), areas.async_create("Sklep")
        reg.async_update_child_device(dev.id, area_id=a1.id)
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["4"] == "4 — PIR (Kuchyň)"
        reg.async_update_child_device(dev.id, area_id=a2.id)  # reassignment
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["4"] == "4 — PIR (Sklep)"
        areas.async_update(a2.id, name="Půda")  # area rename
        reg.async_update_child_device(dev.id, name_by_user="PIR2")  # device rename
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["4"] == "4 — PIR2 (Půda)"
        areas.async_delete(a2.id)  # deleted area
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["4"] == "4 — PIR2"
        # stale: device still holds an area id that no longer resolves (HA validates on write, so simulate the lookup)
        a3 = areas.async_create("Dočasná")
        reg.async_update_child_device(dev.id, area_id=a3.id)
        with patch.object(type(areas), "async_get_area", return_value=None):
            inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["4"] == "4 — PIR2"
    finally:
        await sim.stop()


async def test_device_name_priority_is_kept_and_area_is_added_without_runtime(hass):
    sim = await QuidoSim(make_state(30, 3)).start()
    try:
        entry = await _setup(hass, sim)
        reg = dr.async_get(hass)
        area = ar.async_get(hass).async_create("Chodba")
        dev = child(hass, entry, "input", 5)
        reg.async_update_child_device(dev.id, area_id=area.id)
        base = dev.name_by_user or dev.name
        await hass.config_entries.async_unload(entry.entry_id)  # offline: registry alone
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["5"] == f"5 — {base} (Chodba)"
        reg.async_update_child_device(dev.id, name_by_user="Uživatel")
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["5"] == "5 — Uživatel (Chodba)"
    finally:
        await sim.stop()


async def test_missing_child_device_keeps_the_existing_fallback_without_area(hass):
    sim = await QuidoSim(make_state(30, 3)).start()
    try:
        entry = await _setup(hass, sim)
        reg = dr.async_get(hass)
        dev = child(hass, entry, "output", 2)
        reg.async_update_child_device(dev.id, area_id=ar.async_get(hass).async_create("Chodba").id)
        await hass.config_entries.async_unload(entry.entry_id)
        reg.async_remove_device(dev.id)
        outputs, _ = await labels(hass, entry, "output_pick")
        assert outputs["2"] == "2"
    finally:
        await sim.stop()
