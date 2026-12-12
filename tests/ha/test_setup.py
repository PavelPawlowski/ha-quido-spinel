"""A10/A23 slice 14: real HA core, real registries, loopback simulator."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import add_entry, make_entry, setup_entry, wait_for
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"


async def loaded(hass, sim, options=None, counts=(8, 8, 0)):
    entry = make_entry(FP, "127.0.0.1", sim.port, counts, options)
    assert await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_parent_is_created_before_real_child_devices_with_one_session(hass, sim):
    entry = await loaded(hass, sim)
    reg = dr.async_get(hass)
    parent = reg.async_get_device_by_identifier((DOMAIN, FP), entry.entry_id)
    assert parent is not None and parent.manufacturer == "Papouch s.r.o."
    children = [reg.async_get_child_device_by_identifier((DOMAIN, f"{FP}:{k}:{i}"), entry.entry_id) for k, n in (("input", 8), ("output", 8)) for i in range(1, n + 1)]
    assert all(c is not None for c in children)
    assert all(c.parent_device_id == parent.id and c.config_entry_id == entry.entry_id for c in children)
    ids = {c.id for c in children}
    assert len(ids) == 16 and parent.id not in ids
    assert len([w for w in sim.writers]) == 1  # exactly one TCP session


async def test_one_writable_entity_per_output_and_binary_per_input(hass, sim):
    await loaded(hass, sim)
    ent = er.async_get(hass)
    switches = [e for e in ent.entities.values() if e.platform == DOMAIN and e.domain == "switch"]
    assert len(switches) == 8
    binaries = [e for e in ent.entities.values() if e.platform == DOMAIN and e.domain == "binary_sensor" and e.unique_id.endswith("_binary")]
    assert len(binaries) == 8
    for e in switches:
        assert e.device_id is not None


async def test_states_follow_notifications_and_commands_use_readback(hass, sim):
    await loaded(hass, sim, {"outputs": {"1": {"type": "switch"}}})
    ent = er.async_get(hass)
    sw = ent.async_get_entity_id("switch", DOMAIN, f"{FP}_output_1_control")
    bs = ent.async_get_entity_id("binary_sensor", DOMAIN, f"{FP}_input_3_binary")
    assert hass.states.get(sw).state == "off" and hass.states.get(bs).state == "off"
    await sim.notify_single(3, True)
    await wait_for(lambda: hass.states.get(bs).state == "on")
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw}, blocking=True)
    assert sim.state.outputs[0] is True
    await wait_for(lambda: hass.states.get(sw).state == "on")
    assert hass.states.get(sw).attributes["requested"] is True


async def test_unload_and_reload_never_switch_outputs_and_close_the_socket(hass, sim):
    entry = await loaded(hass, sim)
    sw = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{FP}_output_1_control")
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw}, blocking=True)
    writes = len(sim.writes)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    await wait_for(lambda: not sim.writers)
    assert sim.state.outputs[0] is True and len(sim.writes) == writes
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(sim.writes) == writes  # restart with target ON and Quido ON: no write
    assert len(sim.writers) == 1


async def test_cannot_connect_is_not_ready_with_retry(hass, monkeypatch):
    entry = make_entry(FP, "127.0.0.1", 9, (8, 8, 0))
    import custom_components.quido_spinel as comp

    monkeypatch.setattr(comp, "FIRST_CONNECT_TIMEOUT", 0.5)  # scoped: it used to leak into every later test
    await add_entry(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_other_unit_on_the_address_fails_setup_without_any_write_or_entities(hass):
    sim = await QuidoSim(make_state()).start()
    sim.state.item = 9999
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        await add_entry(hass, entry)
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert sim.writes == []
        assert not [e for e in er.async_get(hass).entities.values() if e.platform == DOMAIN]
    finally:
        await sim.stop()


async def test_two_devices_run_independently_with_one_session_each(hass):
    a = await QuidoSim(make_state()).start()
    b_state = make_state()
    b_state.item = 77
    b = await QuidoSim(b_state).start()
    try:
        e1 = make_entry(FP, "127.0.0.1", a.port, (8, 8, 0))
        e2 = make_entry("0254-77", "127.0.0.1", b.port, (8, 8, 0))
        assert await setup_entry(hass, e1) and await setup_entry(hass, e2)
        assert len(a.writers) == 1 and len(b.writers) == 1
        reg = dr.async_get(hass)
        assert (
            reg.async_get_child_device_by_identifier((DOMAIN, "0254-77:output:1"), e2.entry_id).id
            != reg.async_get_child_device_by_identifier((DOMAIN, f"{FP}:output:1"), e1.entry_id).id
        )
    finally:
        await a.stop()
        await b.stop()


async def test_ip_or_port_change_and_profile_change_keep_every_child_identity(hass, sim):
    entry = await loaded(hass, sim)
    reg = dr.async_get(hass)
    before = {
        (k, i): reg.async_get_child_device_by_identifier((DOMAIN, f"{FP}:{k}:{i}"), entry.entry_id).id
        for k, n in (("input", 8), ("output", 8))
        for i in range(1, n + 1)
    }
    sim2 = await QuidoSim(make_state()).start()  # same unit, new port: models an IP/port change
    try:
        hass.config_entries.async_update_entry(entry, data={**entry.data, "port": sim2.port})
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        after = {
            (k, i): reg.async_get_child_device_by_identifier((DOMAIN, f"{FP}:{k}:{i}"), entry.entry_id).id for (k, i) in before
        }
        assert after == before
        assert len(sim2.writers) == 1 and not sim.writers
    finally:
        await sim2.stop()


async def test_options_change_reloads_once_without_duplicate_tasks_or_sessions(hass, sim):
    entry = await loaded(hass, sim)
    old = entry.runtime_data.runtime
    hass.config_entries.async_update_entry(entry, options={"poll_interval": 60})
    await hass.async_block_till_done(wait_background_tasks=True)
    new = entry.runtime_data.runtime
    assert new is not old and new.cfg.poll_interval == 60
    assert old._tasks_alive() == 0 and new._tasks_alive() == 2  # supervisor + watchdog, nothing leaked
    assert len(sim.writers) == 1


async def test_a_100_input_32_output_model_uses_one_session_and_does_not_reread_names_per_poll(hass):
    st = make_state(n_in=100, n_out=32, therm=3)
    st.names_in = {i: f"In{i}".encode() for i in range(1, 101)}
    st.temp_tenths = {1: 200, 2: 210, 3: 220}
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry("0254-4242", "127.0.0.1", sim.port, (100, 32, 3))
        assert await setup_entry(hass, entry)
        reg = dr.async_get(hass)
        parents = dr.async_entries_for_config_entry(reg, entry.entry_id)
        kids = dr.async_child_entries_for_config_entry(reg, entry.entry_id)
        assert len(parents) == 1 and len(kids) == 100 + 32 + 3
        assert len(sim.writers) == 1
        name_reads = len([r for r in sim.requests if r[0] in (0x3B, 0x3A)])
        assert name_reads == 132
        await entry.runtime_data.runtime.poll_now()
        await entry.runtime_data.runtime.poll_now()
        assert len([r for r in sim.requests if r[0] in (0x3B, 0x3A)]) == name_reads
        assert reg.async_get_child_device_by_identifier((DOMAIN, "0254-4242:input:100"), entry.entry_id).name == "In100"
        assert entry.runtime_data.runtime._tasks_alive() == 2
        await sim.notify_single(100, True)
        await wait_for(lambda: entry.runtime_data.runtime.state.inputs[99] is True)
    finally:
        await sim.stop()


async def test_synthetic_30_input_3_output_model_gets_exactly_its_children_and_stable_channel_ids(hass):
    """SYNTHETIC 30/3 loopback fixture (not the actual DEV identity; no temperature count assumed)."""
    st = make_state(n_in=30, n_out=3)
    st.item = 3030  # synthetic serial
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry("0254-3030", "127.0.0.1", sim.port, (30, 3, 0))
        assert await setup_entry(hass, entry)
        reg = dr.async_get(hass)
        assert len(dr.async_child_entries_for_config_entry(reg, entry.entry_id)) == 33
        for i in (1, 24, 25, 30):
            assert reg.async_get_child_device_by_identifier((DOMAIN, f"0254-3030:input:{i}"), entry.entry_id)
        assert reg.async_get_child_device_by_identifier((DOMAIN, "0254-3030:input:31"), entry.entry_id) is None
        assert reg.async_get_child_device_by_identifier((DOMAIN, "0254-3030:output:3"), entry.entry_id)
        assert reg.async_get_child_device_by_identifier((DOMAIN, "0254-3030:output:4"), entry.entry_id) is None
        ent = er.async_get(hass)
        b30 = ent.async_get_entity_id("binary_sensor", DOMAIN, "0254-3030_input_30_binary")
        b25 = ent.async_get_entity_id("binary_sensor", DOMAIN, "0254-3030_input_25_binary")
        await sim.notify_single(30, True)
        await wait_for(lambda: hass.states.get(b30).state == "on")
        assert hass.states.get(b25).state == "off"
        st.inputs[24] = True  # input 25 via a full notification (4-byte bitmap)
        await sim.notify_all()
        await wait_for(lambda: hass.states.get(b25).state == "on")
        assert entry.runtime_data.runtime.state.inputs[29] is True and len(entry.runtime_data.runtime.state.inputs) == 30
        assert len(sim.writers) == 1 and sim.writes == []
    finally:
        await sim.stop()
