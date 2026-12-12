"""Real options-flow scenarios producing the translated import/replacement texts (loopback simulators only).

Each scenario returns the visible text of one flow result. ``tests/fixtures/text_golden.json`` holds the output of the
pre-translation implementation (edac30e) for every scenario and language; the translated implementation must match it exactly.
"""

from __future__ import annotations

from homeassistant.helpers import area_registry as ar

from custom_components.quido_spinel import channel_import as chimp
from tests.ha.harness import make_entry, setup_entry
from tests.ha.replacement_env import OLD_FP, preview, start_sim
from tests.ha.test_entities import load
from tests.ha.test_yaml_import_scenarios_ha import doc, inp, open_import

LID = "e" * 32


async def _replace_preview(hass, old_dims, new_dims, options=None) -> str:
    old = await start_sim(n_in=old_dims[0], n_out=old_dims[1])
    new = await start_sim(item=7, n_in=new_dims[0], n_out=new_dims[1])
    try:
        entry = make_entry(OLD_FP, "127.0.0.1", old.port, (old_dims[0], old_dims[1], 0), options, logical_id=LID)
        assert await setup_entry(hass, entry)
        r = await preview(hass, entry, "127.0.0.1", new.port)
        assert r["step_id"] == "replace_preview", r
        # the port differs per run: neutralise it so the recorded text is stable
        return r["description_placeholders"]["preview"].replace(str(new.port), "<port>")
    finally:
        await new.stop()
        await old.stop()


async def repl_same_managed(hass, sim):
    opts = {"notification_management": "automatic", "inputs": {"1": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising", "counter_generation": 2}}}
    return await _replace_preview(hass, (8, 8), (8, 8), opts)


async def repl_bigger(hass, sim):
    return await _replace_preview(hass, (4, 4), (8, 8))


async def repl_smaller(hass, sim):
    return await _replace_preview(hass, (8, 8), (4, 4), {"inputs": {"7": {"profile": "counter"}}})


async def imp_invalid_duplicate(hass, sim):
    entry = await load(hass, sim)
    dup = "format_version: 1\ninputs:\n  channel_001: {name: '', area: '', profile: binary, binary: {}}\n  channel_001: {name: '', area: '', profile: binary, binary: {}}\n"
    r = await open_import(hass, entry, dup)
    assert r["errors"] == {"base": "import_invalid"}
    return r["description_placeholders"]["problems"]


async def imp_invalid_braces_in_path(hass, sim):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, 'format_version: 1\ninputs:\n  "{x}": {}\n  "{0}": {}\n  channel_001: {"{path}": 1}\n')
    assert r["errors"] == {"base": "import_invalid"}
    return r["description_placeholders"]["problems"]


async def imp_invalid_many(hass, sim):
    entry = await load(hass, sim)
    text = "format_version: 1\ninputs:\n" + "".join(f"  bad{i}: {{}}\n" for i in range(30))
    r = await open_import(hass, entry, text)
    assert r["errors"] == {"base": "import_invalid"}
    return r["description_placeholders"]["problems"]


async def imp_blocked_area(hass, sim):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, area="Garage")]))
    assert r["errors"] == {"base": "import_blocked"}
    return r["description_placeholders"]["problems"]


async def imp_preview_changes(hass, sim):
    ar.async_get(hass).async_create("Kitchen")
    entry = await load(hass, sim, {"notification_management": "automatic", "inputs": {"1": {"profile": "gestures"}}, "outputs": {"2": {"type": "switch"}}})
    r = await open_import(
        hass, entry, doc([inp(1, "counter", name="Meter", area="Kitchen", counter_management="managed", counter_edge="rising"), inp(3, "binary", name="Door")], [{"channel": 2, "name": "", "area": "", "type": "light"}])
    )
    assert r["step_id"] == "import_preview", r
    return r["description_placeholders"]["preview"]


async def imp_preview_omitted(hass, sim):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, name="Only"), inp(8, name="Eight")]))
    assert r["step_id"] == "import_preview", r
    return r["description_placeholders"]["preview"]


async def imp_no_change(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    r = await open_import(hass, entry, chimp.export_text(hass, entry))
    assert r["type"].value == "abort" and r["reason"] == "import_no_change", r
    return r["description_placeholders"]["preview"]


SCENARIOS = {
    f.__name__: f
    for f in (
        repl_same_managed, repl_bigger, repl_smaller, imp_invalid_duplicate, imp_invalid_braces_in_path, imp_invalid_many,
        imp_blocked_area, imp_preview_changes, imp_preview_omitted, imp_no_change,
    )
}
