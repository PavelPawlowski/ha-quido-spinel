"""YAML export/import of channel configuration through the real options flow (real HA 2026.12 core + loopback simulator)."""

import yaml
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.test_entities import FP, child, eid, load


async def _open(hass, entry, step):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": step})


def _exported_text(form):
    schema = form["data_schema"].schema
    key = next(k for k in schema if k == "yaml")
    return key.default()


async def test_export_edit_import_replaces_the_named_channel_and_nothing_else(hass, sim):
    areas = ar.async_get(hass)
    areas.async_create("Kitchen")
    entry = await load(
        hass, sim, {"inputs": {"1": {"profile": "binary", "device_class": "door"}, "2": {"profile": "binary"}}, "outputs": {"1": {"type": "switch"}}}
    )
    devs = dr.async_get(hass)
    devs.async_update_child_device(child(hass, entry, "input", 1).id, name_by_user="Front door")

    form = await _open(hass, entry, "export_yaml")
    assert form["step_id"] == "export_yaml"
    doc = yaml.safe_load(_exported_text(form))
    assert doc["format_version"] == 1
    assert len(doc["inputs"]) == 8 and len(doc["outputs"]) == 8
    assert list(doc["inputs"])[0] == "channel_001" and list(doc["outputs"])[-1] == "channel_008"
    assert doc["inputs"]["channel_001"]["name"] == "Front door" and doc["inputs"]["channel_001"]["binary"]["device_class"] == "door"

    edited = yaml.safe_dump(
        {
            "format_version": 1,
            "inputs": {"channel_002": {"name": "Meter", "area": "Kitchen", "profile": "counter", "counter": {"unit_kind": "energy", "coefficient": 1000.0}}},
        },
        sort_keys=False,
    )
    r = await _open(hass, entry, "import_yaml")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"yaml_text": edited})
    assert r["step_id"] == "import_preview"
    before_options = dict(entry.options)
    assert entry.options == before_options  # the preview writes nothing
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
    assert r["type"].value == "abort" and r["reason"] == "import_done"
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options["inputs"]["2"]["profile"] == "counter" and entry.options["inputs"]["2"]["unit_kind"] == "energy"
    assert entry.options["inputs"]["1"] == {"profile": "binary", "device_class": "door"}  # not named in the file: untouched
    assert entry.options["outputs"] == {"1": {"type": "switch"}}
    assert child(hass, entry, "input", 2).name_by_user == "Meter"
    assert child(hass, entry, "input", 2).area_id == areas.async_get_area_by_name("Kitchen").id
    assert child(hass, entry, "input", 1).name_by_user == "Front door"
    assert eid(hass, "sensor", "input", 2, "total") is not None
