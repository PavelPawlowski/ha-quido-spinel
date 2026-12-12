"""Import scenarios: replacement semantics, validation, areas, omitted channels, staleness, failures, hardware safety (real HA 2026.12 + loopback simulator)."""

import pytest
import yaml
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel import channel_import as chimp
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.test_entities import child, eid, load
from tests.keyed import keyed
from tests.tcp_simulator import QuidoSim


async def open_import(hass, entry, text):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "import_yaml"})
    return await hass.config_entries.options.async_configure(r["flow_id"], {"yaml_text": text})


async def confirm(hass, r, **extra):
    return await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True, **extra})


def doc(inputs=None, outputs=None, version=1):
    """Flat per-channel rows (see inp/out) -> the keyed, nested YAML document."""
    return yaml.safe_dump(keyed(inputs, outputs, version), sort_keys=False)


def inp(ch, profile="binary", name="", area="", **kw):
    return {"channel": ch, "name": name, "area": area, "profile": profile, **kw}


def out(ch, otype="switch", name="", area="", **kw):
    return {"channel": ch, "name": name, "area": area, "type": otype, **kw}


class Reloads:
    """Counts real unloads of the entry (one standard reload = one unload)."""

    def __init__(self, hass, monkeypatch):
        import custom_components.quido_spinel as comp

        self.n = 0
        orig = comp.async_unload_entry

        async def counted(h, e):
            self.n += 1
            return await orig(h, e)

        monkeypatch.setattr(comp, "async_unload_entry", counted)


async def test_preview_writes_nothing_and_needs_the_confirmation(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    before = dict(entry.options)
    r = await open_import(hass, entry, doc([inp(1, "gestures", "Switch")]))
    assert r["step_id"] == "import_preview" and "Input 1" in r["description_placeholders"]["preview"]
    assert entry.options == before and child(hass, entry, "input", 1).name_by_user is None
    bad = await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": False})
    assert bad["type"].value == "form" and bad["errors"] == {"confirm": "confirm_required"} and entry.options == before


async def test_a_listed_channel_is_replaced_completely_and_nothing_else_moves(hass, sim, monkeypatch):
    old = {"profile": "gestures", "invert": True, "max_clicks": 7, "hold_ms": 900, "gap_ms": 300, "gesture_format": "home_assistant"}
    other = {"profile": "counter", "counter_generation": 5, "unit_kind": "energy", "coefficient": 3.0}
    entry = await load(hass, sim, {"inputs": {"1": old, "2": other}, "outputs": {"3": {"type": "light", "mode_epoch": 4}}})
    reloads = Reloads(hass, monkeypatch)
    r = await open_import(hass, entry, doc([inp(1, "binary")]))
    r = await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert r["reason"] == "import_done" and reloads.n == 1
    assert entry.options["inputs"]["1"] == {"profile": "binary", "invert": False, "device_class": None}  # no earlier gesture value survives
    assert entry.options["inputs"]["2"] == other
    assert entry.options["outputs"] == {"3": {"type": "light", "mode_epoch": 4}}
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    "text",
    [
        "format_version: 1\ninputs: [",
        "inputs: []",
        "format_version: 2",
        "format_version: 1\nformat_version: 1",
        "format_version: !!python/object/apply:os.system ['true']",
        "format_version: &a 1\ninputs: *a",
        "format_version: 1\nextra: 1",
        "---\nformat_version: 1\n---\nformat_version: 1",
        "",
        "- 1\n- 2",
    ],
)
async def test_unsafe_or_invalid_documents_are_refused_before_anything_changes(hass, sim, text):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    before = dict(entry.options)
    r = await open_import(hass, entry, text)
    assert r["type"].value == "form" and r["step_id"] == "import_yaml"
    assert r["errors"] in ({"base": "import_invalid"}, {"base": "import_one_source"})
    assert entry.options == before


async def test_duplicate_channel_and_bad_field_are_reported_with_paths_and_nothing_is_written(hass, sim):
    entry = await load(hass, sim)
    before = dict(entry.options)
    # a channel listed twice is a duplicate YAML key now: refused by the loader, with its line
    dup = "format_version: 1\ninputs:\n  channel_001: {name: '', area: '', profile: binary, binary: {}}\n  channel_001: {name: '', area: '', profile: binary, binary: {}}\n"
    r = await open_import(hass, entry, dup)
    assert r["errors"] == {"base": "import_invalid"} and 'Duplicate key "channel_001"' in r["description_placeholders"]["problems"]
    assert entry.options == before
    r = await open_import(hass, entry, doc([inp(1, "gestures", hold_ms=255), inp(2, "binary", hold_ms=250)]))
    problems = r["description_placeholders"]["problems"]
    assert r["errors"] == {"base": "import_invalid"}
    assert "inputs.channel_001.gestures.hold_ms" in problems and "inputs.channel_002.binary.hold_ms" in problems
    assert entry.options == before


async def test_missing_and_ambiguous_areas_block_and_an_empty_area_removes(hass, sim, monkeypatch):
    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen")
    entry = await load(hass, sim)
    devs = dr.async_get(hass)
    devs.async_update_child_device(child(hass, entry, "input", 1).id, area_id=kitchen.id, name_by_user="Old")
    r = await open_import(hass, entry, doc([inp(1, area="Garage")]))
    assert r["errors"] == {"base": "import_blocked"} and "Garage" in r["description_placeholders"]["problems"]
    assert child(hass, entry, "input", 1).area_id == kitchen.id
    assert len(list(areas.async_list_areas())) == 1  # never created
    r = await open_import(hass, entry, doc([inp(1, area="", name="")]))
    reloads = Reloads(hass, monkeypatch)
    r = await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert r["reason"] == "import_done" and reloads.n == 1  # approved 0.1.8-FIX01: a real name/area change also reloads once
    assert child(hass, entry, "input", 1).area_id is None and child(hass, entry, "input", 1).name_by_user is None


async def test_entity_registry_own_names_and_areas_are_left_alone(hass, sim):
    areas = ar.async_get(hass)
    hall = areas.async_create("Hall")
    areas.async_create("Kitchen")
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    reg = er.async_get(hass)
    entity = eid(hass, "binary_sensor", "input", 1, "binary")
    reg.async_update_entity(entity, name="Own entity name", area_id=hall.id)
    r = await open_import(hass, entry, doc([inp(1, name="Dev", area="Kitchen", device_class="door")]))
    await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    e = reg.async_get(eid(hass, "binary_sensor", "input", 1, "binary"))
    assert e.name == "Own entity name" and e.area_id == hall.id
    assert e.entity_id == entity  # no entity_id is written or renamed by the import


async def test_channels_beyond_the_model_are_omitted_and_named_in_the_preview(hass, sim):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, device_class="door"), inp(9), inp(40, "counter")], [out(2, "light"), out(12)]))
    text = r["description_placeholders"]["preview"]
    assert "OMITTED" in text and "inputs 9, 40" in text and "outputs 12" in text
    r = await confirm(hass, r)
    assert r["reason"] == "import_done"
    assert set(entry.options["inputs"]) == {"1"} and set(entry.options["outputs"]) == {"2"}


async def test_a_file_whose_every_channel_is_beyond_the_model_changes_nothing(hass, sim):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(30)]))
    assert r["type"].value == "abort" and r["reason"] == "import_no_change" and "OMITTED" in r["description_placeholders"]["preview"]


async def test_the_same_import_twice_is_a_no_op_without_a_second_reload(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    reloads = Reloads(hass, monkeypatch)
    text = doc([inp(1, device_class="door", name="Door")], [out(1, "button", pulse_s=2.0)])
    r = await confirm(hass, await open_import(hass, entry, text))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert r["reason"] == "import_done" and reloads.n == 1
    r = await open_import(hass, entry, text)
    assert r["type"].value == "abort" and r["reason"] == "import_no_change" and reloads.n == 1


async def test_empty_relevant_import_does_not_reload(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    reloads = Reloads(hass, monkeypatch)
    r = await open_import(hass, entry, doc())
    assert r["reason"] == "import_no_change" and reloads.n == 0


async def test_stale_preview_is_never_confirmed_silently(hass, sim, monkeypatch):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    r = await open_import(hass, entry, doc([inp(1, "gestures")]))
    hass.config_entries.async_update_entry(entry, options={**entry.options, "poll_interval": 60})  # someone else changed options
    await hass.async_block_till_done(wait_background_tasks=True)
    r2 = await confirm(hass, r)
    assert r2["type"].value == "form" and r2["step_id"] == "import_preview" and r2["errors"] == {"base": "import_stale"}
    assert entry.options["inputs"]["1"]["profile"] == "binary"
    r3 = await confirm(hass, r2)  # the new preview confirmed again applies
    assert r3["reason"] == "import_done" and entry.options["inputs"]["1"]["profile"] == "gestures" and entry.options["poll_interval"] == 60


async def test_area_deleted_between_preview_and_confirm_is_stale(hass, sim):
    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen")
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, area="Kitchen")]))
    areas.async_delete(kitchen.id)
    r2 = await confirm(hass, r)
    assert r2["type"].value == "form" and r2["errors"] == {"base": "import_blocked"} or r2["errors"] == {"base": "import_stale"}
    assert child(hass, entry, "input", 1).area_id is None


async def test_registry_failure_changes_nothing_and_says_so(hass, sim, monkeypatch):
    areas = ar.async_get(hass)
    areas.async_create("Kitchen")
    entry = await load(hass, sim)
    before = dict(entry.options)
    r = await open_import(hass, entry, doc([inp(1, "gestures", name="A", area="Kitchen"), inp(2, name="B")]))
    reg = dr.async_get(hass)
    orig = reg.async_update_child_device
    calls = []

    def flaky(device_id, **kw):
        calls.append(device_id)
        if len(calls) == 2:
            raise RuntimeError("registry broke")
        return orig(device_id, **kw)

    monkeypatch.setattr(reg, "async_update_child_device", flaky)
    r = await confirm(hass, r)
    monkeypatch.setattr(reg, "async_update_child_device", orig)
    assert r["reason"] == "import_failed" and r["description_placeholders"]["stage"] == "registry"
    assert entry.options == before
    assert child(hass, entry, "input", 1).name_by_user is None and child(hass, entry, "input", 1).area_id is None  # rolled back


async def test_options_failure_rolls_the_registry_back(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    before = dict(entry.options)
    r = await open_import(hass, entry, doc([inp(1, "gestures", name="A")]))

    def broken(*a, **k):
        raise RuntimeError("cannot save")

    monkeypatch.setattr(hass.config_entries, "async_update_entry", broken)
    r = await confirm(hass, r)
    monkeypatch.undo()
    assert r["reason"] == "import_failed" and r["description_placeholders"]["stage"] == "options"
    assert entry.options == before and child(hass, entry, "input", 1).name_by_user is None


async def test_reload_failure_is_reported_as_saved_but_not_running(hass, sim, monkeypatch):
    import custom_components.quido_spinel as comp

    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "gestures")]))
    monkeypatch.setattr(comp, "FIRST_CONNECT_TIMEOUT", 0.3)
    await sim.stop()  # the Quido is gone: the reload cannot start the entry
    r = await confirm(hass, r)
    assert r["reason"] == "import_saved_reload_failed"
    assert entry.options["inputs"]["1"]["profile"] == "gestures"  # saved
    assert entry.state is not ConfigEntryState.LOADED


async def test_reload_exception_is_reported(hass, sim, monkeypatch):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "gestures")]))

    async def boom(entry_id):
        raise RuntimeError("reload crashed")

    monkeypatch.setattr(hass.config_entries, "async_reload", boom)
    r = await confirm(hass, r)
    assert r["reason"] == "import_saved_reload_failed" and entry.options["inputs"]["1"]["profile"] == "gestures"


async def test_import_never_writes_outputs_or_notifications_to_the_quido(hass, sim):
    entry = await load(hass, sim, {"notification_management": "preserve"})
    sim.writes.clear()
    text = doc([inp(1, "gestures"), inp(2, "counter")], [out(1, "button"), out(2, "light"), out(3, "switch", authority="device")])
    r = await open_import(hass, entry, text)
    r = await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert r["reason"] == "import_done"
    assert sim.writes == [] and sim.state.outputs == [False] * 8
    assert entry.options["notification_management"] == "preserve"


async def test_managed_counter_edge_needs_its_own_confirmation_and_is_listed(hass, sim):
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "counter", counter_management="managed", counter_edge="rising")]))
    assert r["step_id"] == "import_preview" and "hardware write possible" in r["description_placeholders"]["preview"]
    assert "confirm_hardware" in {str(k) for k in r["data_schema"].schema}
    no = await confirm(hass, r)
    assert no["errors"] == {"confirm_hardware": "confirm_required"} and "counter_management" not in entry.options.get("inputs", {}).get("1", {})
    ok = await confirm(hass, r, confirm_hardware=True)
    assert ok["reason"] == "import_done" and entry.options["inputs"]["1"]["counter_management"] == "managed"


async def test_unchanged_managed_edge_needs_no_extra_confirmation(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising", "counter_generation": 2}}})
    r = await open_import(hass, entry, doc([inp(1, "counter", counter_management="managed", counter_edge="rising", unit_kind="energy", coefficient=2)]))
    assert "confirm_hardware" not in {str(k) for k in r["data_schema"].schema}
    assert entry.options["inputs"]["1"]["counter_generation"] == 2
    await confirm(hass, r)
    assert entry.options["inputs"]["1"]["counter_generation"] == 2  # same profile keeps the ledger generation


async def test_profile_change_away_from_counter_drops_the_generation_but_not_the_ledger(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "counter", "counter_generation": 3}}})
    stored = entry.runtime_data.storage.doc.meters.copy()
    r = await open_import(hass, entry, doc([inp(1, "binary")]))
    assert "stored counter totals are kept" in r["description_placeholders"]["preview"]
    await confirm(hass, r)
    assert "counter_generation" not in entry.options["inputs"]["1"]
    assert entry.runtime_data.storage.doc.meters.keys() >= stored.keys()


async def test_output_type_change_uses_the_controller_epoch_and_sends_no_command(hass, sim):
    entry = await load(hass, sim, {"outputs": {"1": {"type": "switch"}}})
    sim.writes.clear()
    r = await open_import(hass, entry, doc(outputs=[out(1, "button", pulse_s=1.0)]))
    text = r["description_placeholders"]["preview"]
    assert "entity domain switch → button" in text
    await confirm(hass, r)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["outputs"]["1"]["type"] == "button" and entry.options["outputs"]["1"]["mode_epoch"] == 2
    assert sim.writes == []
    assert eid(hass, "button", "output", 1, "control") is not None and eid(hass, "switch", "output", 1, "control") is None


async def test_reload_reapply_of_a_diverged_requested_output_is_warned_from_real_data(hass, sim):
    entry = await load(hass, sim)
    ctrl = entry.runtime_data.runtime.controller
    await ctrl.command(1, True)
    sim.state.outputs[0] = False  # the hardware drifted
    await ctrl._refresh_readback()
    r = await open_import(hass, entry, doc([inp(1, "gestures")]))
    assert "re-applies it" in r["description_placeholders"]["preview"]


async def test_notification_opt_in_is_named_in_the_preview(hass, sim):
    entry = await load(hass, sim, {"notification_management": "automatic"})
    r = await open_import(hass, entry, doc([inp(1, "gestures")]))
    assert "notification settings" in r["description_placeholders"]["preview"]


async def test_over_one_hundred_channels_round_trip():
    state = make_state(n_in=120, n_out=8)
    simulator = await QuidoSim(state).start()
    from tests.ha.harness import make_hass

    import tempfile

    with tempfile.TemporaryDirectory() as d:
        hass = await make_hass(d)
        try:
            entry = await load(hass, simulator, {}, counts=(120, 8, 0))
            exported = chimp.export_text(hass, entry)
            assert len(yaml.safe_load(exported)["inputs"]) == 120
            edited = yaml.safe_load(exported)
            for k, row in edited["inputs"].items():
                ch = int(k.removeprefix("channel_"))
                row["name"] = f"In {ch}"
                if ch % 2:
                    del row["binary"]
                    row.update({"profile": "gestures", "gestures": {}})
            r = await open_import(hass, entry, yaml.safe_dump(edited, sort_keys=False))
            assert r["step_id"] == "import_preview"
            r = await confirm(hass, r)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert r["reason"] == "import_done"
            again = yaml.safe_load(chimp.export_text(hass, entry))
            assert list(edited["inputs"]) == list(again["inputs"]) and len(again["inputs"]) == 120
            for k, sent in edited["inputs"].items():
                got = again["inputs"][k]
                sec = sent["profile"]
                assert {x: v for x, v in sent.items() if x != sec} == {x: v for x, v in got.items() if x != sec}
                assert sent[sec].items() <= got[sec].items()  # every sent value is exported back unchanged (defaults are filled in)
            assert again["outputs"] == edited["outputs"]
        finally:
            await hass.async_stop(force=True)
            await simulator.stop()


async def test_export_contains_no_secrets_ids_or_live_values(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "counter", "counter_generation": 9}}, "outputs": {"1": {"type": "switch", "mode_epoch": 6}}})
    text = chimp.export_text(hass, entry)
    for forbidden in ("127.0.0.1", str(sim.port), "entity_id", "generation", "mode_epoch", "0254-4242", "host", "binary_sensor.", "poll_interval", "notification"):
        assert forbidden not in text, forbidden
    data = yaml.safe_load(text)
    assert set(data) == {"format_version", "inputs", "outputs"}


async def test_round_trip_export_import_is_identity(hass, sim):
    entry = await load(
        hass,
        sim,
        {
            "inputs": {
                "1": {"profile": "gestures", "invert": True, "max_clicks": 3, "hold_ms": 90, "gap_ms": 80},
                "2": {"profile": "counter", "unit_kind": "volume", "coefficient": 2.5, "sensors": ["total", "rate"], "counter_generation": 2},
                "3": {"profile": "binary", "device_class": "door", "binary_delay_ms": 100, "binary_delay_mode": "restart"},
            },
            "outputs": {"1": {"type": "button", "pulse_s": 3.5, "pulse_mode": "restart"}, "2": {"type": "valve", "authority": "device"}},
        },
    )
    text = chimp.export_text(hass, entry)
    r = await open_import(hass, entry, text)
    assert r["type"].value == "abort" and r["reason"] == "import_no_change"  # includes retained legacy gesture values 90/80


async def test_upload_through_a_real_http_upload_and_the_flow(hass, sim):
    """Real ``/api/file_upload`` endpoint (loopback HTTP server inside the test process), real token auth, then the flow."""
    import socket

    import aiohttp
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from homeassistant.setup import async_setup_component

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    from homeassistant import auth as ha_auth

    hass.auth = await ha_auth.auth_manager_from_config(hass, [], [])
    assert await async_setup_component(hass, "http", {"http": {"server_host": "127.0.0.1", "server_port": port}})
    assert await async_setup_component(hass, "file_upload", {})
    await hass.async_start()
    user = await hass.auth.async_create_user("tester", group_ids=[GROUP_ID_ADMIN])
    token = await hass.auth.async_create_refresh_token(user, "http://127.0.0.1")
    access = hass.auth.async_create_access_token(token)
    entry = await load(hass, sim)
    body = aiohttp.FormData()
    body.add_field("file", doc([inp(1, "gestures", "Uploaded")]).encode(), filename="channels.yaml", content_type="text/yaml")
    async with aiohttp.ClientSession() as session:
        async with session.post(f"http://127.0.0.1:{port}/api/file_upload", data=body, headers={"Authorization": f"Bearer {access}"}) as resp:
            assert resp.status == 200
            file_id = (await resp.json())["file_id"]
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "import_yaml"})
    assert "file" in {str(k) for k in r["data_schema"].schema}
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"file": file_id})
    assert r["step_id"] == "import_preview"
    r = await confirm(hass, r)
    assert r["reason"] == "import_done" and child(hass, entry, "input", 1).name_by_user == "Uploaded"


async def test_an_oversized_upload_is_refused(hass, sim, monkeypatch):
    from custom_components.quido_spinel import yaml_io

    monkeypatch.setattr(yaml_io, "MAX_BYTES", 50)
    entry = await load(hass, sim)
    r = await open_import(hass, entry, doc([inp(1, "gestures", "x" * 100)]))
    assert r["errors"] == {"base": "import_invalid"} and "50" in r["description_placeholders"]["problems"]


async def test_both_or_neither_source_is_refused(hass, sim):
    entry = await load(hass, sim)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "import_yaml"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {})
    assert r["errors"] == {"base": "import_one_source"}


async def test_output_transition_failure_stops_before_options_and_registry(hass, sim, monkeypatch):
    from custom_components.quido_spinel.controller import CommandRejected

    entry = await load(hass, sim, {"outputs": {"1": {"type": "switch"}}})
    before = dict(entry.options)
    r = await open_import(hass, entry, doc([inp(1, name="Named")], [out(1, "button", name="Pulse")]))
    ctrl = entry.runtime_data.runtime.controller

    async def refuse(requests):
        raise CommandRejected("store")

    monkeypatch.setattr(ctrl, "apply_transitions", refuse)
    r = await confirm(hass, r)
    assert r["reason"] == "import_failed" and r["description_placeholders"]["stage"] == "outputs"
    assert entry.options == before and child(hass, entry, "input", 1).name_by_user is None and child(hass, entry, "output", 1).name_by_user is None


async def test_old_array_shape_and_bad_channel_keys_are_refused_with_paths_and_no_side_effects(hass, sim, monkeypatch):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    before = dict(entry.options)
    reloads = Reloads(hass, monkeypatch)
    old = yaml.safe_dump({"format_version": 1, "inputs": [{"channel": 1, "name": "", "area": "", "profile": "binary"}]}, sort_keys=False)
    r = await open_import(hass, entry, old)
    assert r["errors"] == {"base": "import_invalid"} and "inputs: wrong type" in r["description_placeholders"]["problems"]
    for bad in ("channel_1", "channel_256", "1"):
        text = yaml.safe_dump({"format_version": 1, "inputs": {bad: {"name": "", "area": "", "profile": "binary", "binary": {}}}}, sort_keys=False)
        r = await open_import(hass, entry, text)
        assert r["errors"] == {"base": "import_invalid"} and f"inputs.{bad}" in r["description_placeholders"]["problems"] and "channel_001" in r["description_placeholders"]["problems"]
    text = yaml.safe_dump({"format_version": 1, "outputs": {"channel_128": {"name": "", "area": "", "type": "switch", "switch": {}}}}, sort_keys=False)
    r = await open_import(hass, entry, text)
    assert r["errors"] == {"base": "import_invalid"} and "outputs.channel_128" in r["description_placeholders"]["problems"]
    assert entry.options == before and reloads.n == 0 and sim.writes == []


async def test_profile_section_mismatch_is_refused_in_the_flow_and_valid_keyed_file_with_skipped_channels_previews(hass, sim):
    entry = await load(hass, sim)
    before = dict(entry.options)
    mismatch = yaml.safe_dump({"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "gestures": {}}}}, sort_keys=False)
    r = await open_import(hass, entry, mismatch)
    problems = r["description_placeholders"]["problems"]
    assert r["errors"] == {"base": "import_invalid"} and "inputs.channel_001.binary" in problems and "inputs.channel_001.gestures" in problems
    assert entry.options == before
    r = await open_import(hass, entry, doc([inp(1, "gestures"), inp(200, "binary", invert=True)], [out(1, "button", pulse_s=2.0), out(120)]))
    assert r["step_id"] == "import_preview"
    preview = r["description_placeholders"]["preview"]
    assert "OMITTED" in preview and "200" in preview and "120" in preview  # beyond the model: named, not an error
    assert entry.options == before
