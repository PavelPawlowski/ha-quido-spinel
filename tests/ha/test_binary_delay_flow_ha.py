"""Options flow of the binary delay (real HA flow manager + loopback simulator)."""

from tests.ha.test_entities import load


async def _to_binary(hass, entry):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "1"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "binary", "invert": False})
    assert r["step_id"] == "input_binary"
    return r


def _f(form, name):
    k = next(k for k in form["data_schema"].schema if k == name)
    return k.default(), form["data_schema"].schema[k]


async def test_form_offers_delay_0_to_10000_step_50_default_0_and_mode_default_fixed(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    r = await _to_binary(hass, entry)
    d, sel = _f(r, "binary_delay_ms")
    assert d == 0 and (sel.config["min"], sel.config["max"], sel.config["step"]) == (0, 10000, 50)
    assert _f(r, "binary_delay_mode")[0] == "fixed"


async def test_saved_values_are_stored_and_invalid_ones_are_refused_with_a_field_error(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    r = await _to_binary(hass, entry)
    bad = await hass.config_entries.options.async_configure(
        r["flow_id"], {"device_class": "door", "binary_delay_ms": 125, "binary_delay_mode": "restart"}
    )
    assert bad["type"].value == "form" and bad["errors"] == {"binary_delay_ms": "invalid_binary_delay_ms"}
    ok = await hass.config_entries.options.async_configure(
        r["flow_id"], {"device_class": "door", "binary_delay_ms": 250.0, "binary_delay_mode": "restart"}
    )
    assert ok["type"].value == "create_entry"
    stored = entry.options["inputs"]["1"]
    assert stored["binary_delay_ms"] == 250 and stored["binary_delay_mode"] == "restart" and stored["device_class"] == "door"


async def test_defaults_are_not_written_and_a_return_to_zero_removes_the_keys(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary", "binary_delay_ms": 300, "binary_delay_mode": "restart"}}})
    r = await _to_binary(hass, entry)
    assert _f(r, "binary_delay_ms")[0] == 300 and _f(r, "binary_delay_mode")[0] == "restart"
    ok = await hass.config_entries.options.async_configure(
        r["flow_id"], {"device_class": "none", "binary_delay_ms": 0, "binary_delay_mode": "fixed"}
    )
    assert ok["data"]["inputs"]["1"] == {"profile": "binary", "invert": False, "device_class": None}
