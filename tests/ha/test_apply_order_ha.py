"""Apply order: the wording is loaded BEFORE the irreversible apply step; a load failure surfaces and applies nothing (loopback only)."""

import pytest

from custom_components.quido_spinel import channel_import as chimp
from custom_components.quido_spinel import replacement as repl
from custom_components.quido_spinel import texts as texts_mod
from custom_components.quido_spinel.replacement import _OWNER_KEY
from tests.ha.harness import make_entry, setup_entry
from tests.ha.replacement_env import NEW_FP, OLD_FP, no_hw_writes, registry_snapshot, start_sim
from tests.ha.test_entities import load
from tests.ha.test_yaml_import_scenarios_ha import doc, inp, open_import

LID = "e" * 32


class Boom(RuntimeError):
    pass


async def to_replace_preview(hass, old, new):
    entry = make_entry(OLD_FP, "127.0.0.1", old.port, (8, 8, 0), None, logical_id=LID)
    assert await setup_entry(hass, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "replace_device"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": new.port})
    assert r["step_id"] == "replace_preview"
    return entry, r


async def test_replacement_texts_are_loaded_before_apply_and_a_load_failure_applies_nothing(hass, monkeypatch):
    old, new = await start_sim(), await start_sim(item=7)
    try:
        entry, r = await to_replace_preview(hass, old, new)
        before_data, before_options, snap = dict(entry.data), dict(entry.options), registry_snapshot(hass, entry)
        order, applied = [], []
        real_get, real_apply = texts_mod.async_get_translations, repl.apply

        async def spy_get(*a, **k):
            order.append("texts")
            return await real_get(*a, **k)

        async def spy_apply(*a, **k):
            order.append("apply")
            applied.append(1)
            return await real_apply(*a, **k)

        monkeypatch.setattr(texts_mod, "async_get_translations", spy_get)
        monkeypatch.setattr(repl, "apply", spy_apply)

        # (1) order, observed on a flow whose confirmation is refused after the texts were needed -> use a failing load for (2) below
        async def boom(*a, **k):
            order.append("texts-failed")
            raise Boom("translation loader down")

        monkeypatch.setattr(texts_mod, "async_get_translations", boom)
        writes = (len(old.writes), len(old.notif_writes), len(old.counter_writes))
        with pytest.raises(Boom):  # surfaced truthfully, not swallowed
            await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
        assert applied == [] and order == ["texts-failed"]  # (2) repl.apply was never called
        assert dict(entry.data) == before_data and dict(entry.options) == before_options and entry.unique_id == OLD_FP
        assert registry_snapshot(hass, entry) == snap
        assert no_hw_writes(new) and (len(old.writes), len(old.notif_writes), len(old.counter_writes)) == writes
        assert NEW_FP not in hass.data.get(_OWNER_KEY, {})  # no pending claim of the target
        flow = hass.config_entries.options._progress[r["flow_id"]]
        assert flow._lease is None or not flow._lease.paused  # the probe never paused the live runtime
        hass.config_entries.options.async_abort(r["flow_id"])  # abandoning the flow releases the lease
        assert flow._lease is None or not flow._lease.paused
        assert entry.runtime_data.runtime.connected

        # (1) with a working loader the order is texts -> apply
        monkeypatch.setattr(texts_mod, "async_get_translations", spy_get)
        r2 = await hass.config_entries.options.async_init(entry.entry_id)
        r2 = await hass.config_entries.options.async_configure(r2["flow_id"], {"next_step_id": "replace_device"})
        r2 = await hass.config_entries.options.async_configure(r2["flow_id"], {"host": "127.0.0.1", "port": new.port})
        order.clear()
        await hass.config_entries.options.async_configure(r2["flow_id"], {"confirm": True})
        assert applied == [1] and order.index("apply") > max(i for i, x in enumerate(order) if x == "texts")
    finally:
        await new.stop()
        await old.stop()


async def test_import_texts_are_loaded_before_apply_import_and_a_load_failure_applies_nothing(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "binary", name="Door")]))
    assert r["step_id"] == "import_preview"
    before_options = dict(entry.options)
    writes = (len(sim.writes), len(sim.notif_writes), len(sim.counter_writes))
    applied = []

    async def fake_apply(*a, **k):
        applied.append(1)
        return chimp.ApplyResult("done")

    async def boom(*a, **k):
        raise Boom("translation loader down")

    monkeypatch.setattr(chimp, "apply_import", fake_apply)
    monkeypatch.setattr(texts_mod, "async_get_translations", boom)
    with pytest.raises(Boom):
        await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})
    assert applied == [] and dict(entry.options) == before_options
    assert (len(sim.writes), len(sim.notif_writes), len(sim.counter_writes)) == writes
    assert hass.config_entries.options._progress.get(r["flow_id"]) is not None  # the flow stays and can be retried or abandoned
    hass.config_entries.options.async_abort(r["flow_id"])
