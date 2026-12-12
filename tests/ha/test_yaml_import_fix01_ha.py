"""FIX01: truthful registry-failure report, bounded Store failures of output transitions, one reload for every real change."""

import copy

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from tests.ha.test_entities import child
from tests.ha.test_yaml_import_scenarios_ha import Reloads, confirm, doc, inp, open_import, out
from tests.ha.test_entities import load

# ------------------------------------------------------------------ 1. registry undo failures are reported as they really are


async def test_failed_registry_undo_reports_the_channel_that_stayed_changed(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    reg = dr.async_get(hass)
    original = reg.async_update_child_device
    calls = 0

    def fail_after_first(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError("injected registry failure")  # the second rename AND every undo fail
        return original(*args, **kwargs)

    r = await open_import(hass, entry, doc([inp(1, name="Changed"), inp(2, name="Second")]))
    monkeypatch.setattr(reg, "async_update_child_device", fail_after_first)
    result = await confirm(hass, r)
    monkeypatch.setattr(reg, "async_update_child_device", original)
    assert child(hass, entry, "input", 1).name_by_user == "Changed"  # the real registry kept it
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["stage"] == "registry"
    assert p["registry"] == "1" and p["registry_channels"] == "input 1" and p["registry_unknown"] == "-"


async def test_a_clean_undo_reports_zero_left(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    reg = dr.async_get(hass)
    original = reg.async_update_child_device
    calls = 0

    def fail_second_only(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected")
        return original(*args, **kwargs)

    r = await open_import(hass, entry, doc([inp(1, name="A"), inp(2, name="B")]))
    monkeypatch.setattr(reg, "async_update_child_device", fail_second_only)
    result = await confirm(hass, r)
    p = result["description_placeholders"]
    assert child(hass, entry, "input", 1).name_by_user is None
    assert p["registry"] == "0" and p["registry_channels"] == "-" and p["registry_unknown"] == "-"


async def test_options_failure_with_a_failing_undo_reports_the_left_over_channels(hass, sim, monkeypatch):
    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen")
    entry = await load(hass, sim)
    reg = dr.async_get(hass)
    original = reg.async_update_child_device
    r = await open_import(hass, entry, doc([inp(1, "gestures", name="A", area="Kitchen")], [out(2, name="Pump")]))
    state = {"fail": False}

    def undo_fails(*args, **kwargs):
        if state["fail"]:
            raise RuntimeError("undo failed")
        return original(*args, **kwargs)

    def options_break(*a, **k):
        state["fail"] = True  # from now on every registry write (the undo) fails
        raise RuntimeError("cannot save options")

    monkeypatch.setattr(reg, "async_update_child_device", undo_fails)
    monkeypatch.setattr(hass.config_entries, "async_update_entry", options_break)
    result = await confirm(hass, r)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["stage"] == "options"
    assert p["registry"] == "2" and set(p["registry_channels"].split(", ")) == {"input 1", "output 2"}
    assert child(hass, entry, "input", 1).name_by_user == "A" and child(hass, entry, "input", 1).area_id == kitchen.id


async def test_an_unreadable_registry_state_is_reported_as_unknown_not_as_zero(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    reg = dr.async_get(hass)
    original = reg.async_update_child_device
    r = await open_import(hass, entry, doc([inp(1, name="A"), inp(2, name="B")]))
    n = 0

    def flaky(*args, **kwargs):
        nonlocal n
        n += 1
        if n >= 2:
            raise RuntimeError("down")
        return original(*args, **kwargs)

    real_async_get = reg.async_get

    def unreadable(device_id):
        if n >= 2:
            raise RuntimeError("registry unreadable")
        return real_async_get(device_id)

    monkeypatch.setattr(reg, "async_update_child_device", flaky)
    monkeypatch.setattr(reg, "async_get", unreadable)
    result = await confirm(hass, r)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["registry_unknown"] != "-" and "input 1" in p["registry_unknown"]


# ------------------------------------------------------------------ 2. output transitions: one Store write, bounded failures


def _fail_saves(monkeypatch, storage, which):
    backend = storage._backend
    original = backend.async_save
    state = {"n": 0}

    async def flaky(data):
        state["n"] += 1
        if which(state["n"]):
            raise OSError("injected backend failure")
        await original(data)

    monkeypatch.setattr(backend, "async_save", flaky)
    return state, original


def _snap(storage):
    return copy.deepcopy(storage.doc.outputs), dict(storage.doc.transitions)


OUTS = {"outputs": {"1": {"type": "switch"}, "2": {"type": "switch"}}}


async def test_all_output_transitions_of_an_import_are_one_store_write(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    storage = entry.runtime_data.storage
    state, _ = _fail_saves(monkeypatch, storage, lambda n: False)
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    state["n"] = 0
    controller_saves = []
    orig_save = storage.save

    async def counting(mutate):
        controller_saves.append(1)
        return await orig_save(mutate)

    monkeypatch.setattr(storage, "save", counting)
    result = await confirm(hass, r)
    assert result["reason"] == "import_done"
    assert len(controller_saves) == 1  # tombstones of both outputs in ONE document save (before the reload creates a new storage)


async def test_failure_of_the_transition_write_changes_nothing_and_blocks_nothing(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    storage = entry.runtime_data.storage
    ctrl = entry.runtime_data.runtime.controller
    await ctrl.command(1, True)
    sim.writes.clear()
    before_options, before = copy.deepcopy(dict(entry.options)), _snap(storage)
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    _fail_saves(monkeypatch, storage, lambda n: True)
    result = await confirm(hass, r)
    assert result["reason"] == "import_failed" and result["description_placeholders"]["stage"] == "outputs"
    assert entry.options == before_options and _snap(storage) == before  # target of output 1 (ON) is still there, no marker
    assert result["description_placeholders"]["transitions"] == "-"
    monkeypatch.undo()
    await ctrl.command(1, False)  # not suspended, still operable
    assert sim.state.outputs[0] is False


async def test_options_failure_after_the_transition_write_rolls_the_outputs_back_without_hardware_writes(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    storage = entry.runtime_data.storage
    ctrl = entry.runtime_data.runtime.controller
    before_options = copy.deepcopy(dict(entry.options))
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "light", authority="device")]))
    sim.writes.clear()

    def broken(*a, **k):
        raise RuntimeError("cannot save options")

    monkeypatch.setattr(hass.config_entries, "async_update_entry", broken)
    result = await confirm(hass, r)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["stage"] == "options" and p["transitions"] == "-"
    assert entry.options == before_options
    assert storage.doc.transitions == {}  # the markers are gone again
    assert ctrl.cfg[2].authority == "ha" and storage.doc.outputs[2].authority == "ha"
    assert all(storage.doc.outputs[c].mode_epoch == 1 for c in (1, 2))
    await ctrl.command(1, True)  # operable at once, no reload needed
    assert sim.state.outputs[0] is True
    assert [w[0] for w in sim.writes] == [0x20]  # only the explicit command; the import/rollback sent nothing


async def test_failing_rollback_is_reported_with_the_channels_and_a_reload_repairs_them(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    storage = entry.runtime_data.storage
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    sim.writes.clear()
    state, original = _fail_saves(monkeypatch, storage, lambda n: n >= 2)  # 1st = transition write, every later write fails

    def broken(*a, **k):
        raise RuntimeError("cannot save options")

    monkeypatch.setattr(hass.config_entries, "async_update_entry", broken)
    result = await confirm(hass, r)
    monkeypatch.undo()
    p = result["description_placeholders"]
    assert result["reason"] == "import_failed" and p["stage"] == "options" and p["transitions"] == "1, 2"
    assert set(storage.doc.transitions) == {1, 2}
    monkeypatch.setattr(storage._backend, "async_save", original)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED and entry.runtime_data.storage.doc.transitions == {}
    assert sim.writes == []  # nothing was ever sent to the relays


async def test_a_store_write_that_fails_later_during_the_reload_sends_nothing(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    storage = entry.runtime_data.storage
    r = await open_import(hass, entry, doc(outputs=[out(1, "button"), out(2, "button")]))
    sim.writes.clear()
    _fail_saves(monkeypatch, storage, lambda n: n >= 2)  # the transition write works, the startup clean-up writes fail
    result = await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["reason"] == "import_done"
    assert entry.options["outputs"]["1"]["type"] == "button" and sim.writes == []


# ------------------------------------------------------------------ 3. one reload for every real change, none otherwise


@pytest.mark.parametrize(
    "inputs,outputs,expected",
    [
        ([("name",)], None, 1),
        ([("area",)], None, 1),
        ([("name",), ("area",)], None, 1),
        ([("opt",)], None, 1),
        ([("opt",), ("name",)], [("oname",)], 1),
        (None, [("oname",)], 1),
        ([("same",)], None, 0),
        ([("omitted",)], None, 0),
        ([], [], 0),
    ],
)
async def test_one_reload_for_any_real_change_and_none_for_no_ops(hass, sim, monkeypatch, inputs, outputs, expected):
    areas = ar.async_get(hass)
    areas.async_create("Kitchen")
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    reloads = Reloads(hass, monkeypatch)

    def build(kind, specs):
        rows = []
        for i, (what,) in enumerate(specs, start=1):
            mk = inp if kind == "in" else out
            if what == "name":
                rows.append(mk(1, name="N"))
            elif what == "area":
                rows.append(mk(1, area="Kitchen"))
            elif what == "opt":
                rows.append(mk(2, "gestures") if kind == "in" else mk(2, "light"))
            elif what == "oname":
                rows.append(mk(3, name="Pump"))
            elif what == "same":
                rows.append(mk(1))
            elif what == "omitted":
                rows.append(mk(99))
        if kind == "in" and specs == [("name",), ("area",)]:
            rows = [inp(1, name="N", area="Kitchen")]
        return rows

    text = doc(build("in", inputs) if inputs is not None else None, build("out", outputs) if outputs is not None else None)
    r = await open_import(hass, entry, text)
    if r["type"].value == "form":
        r = await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert reloads.n == expected
    assert entry.state is ConfigEntryState.LOADED
    assert r["reason"] == ("import_done" if expected else "import_no_change")
